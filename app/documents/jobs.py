import logging
import shutil
import sqlite3
from contextlib import closing
from hashlib import sha256
from io import BytesIO
from pathlib import Path
from typing import Literal
from uuid import uuid4

from pydantic import BaseModel
from pypdf import PdfReader
from pypdf.errors import PdfReadError

from app.config import DocumentId, Settings
from app.ingestion import PdfInputError, enrich_pdf, ingest_pdf
from app.ingestion.figures import FigureCache, GeminiFigureDescriber
from app.retrieval import build_index
from app.retrieval.embeddings import RetrievalEmbeddings

logger = logging.getLogger(__name__)


class ExtractionWarning(BaseModel):
    code: str
    page: int | None = None


class DocumentStatus(BaseModel):
    document_id: DocumentId
    filename: str
    status: Literal["processing", "ready", "failed"]
    warnings: list[ExtractionWarning] | None = None
    error: str | None = None


def validate_pdf(payload: bytes) -> None:
    if b"%PDF-" not in payload[:1024]:
        raise PdfInputError("Upload a valid PDF with readable pages.")
    try:
        pdf = PdfReader(BytesIO(payload))
        if pdf.is_encrypted:
            raise PdfInputError("Encrypted PDFs are unsupported.")
        if not pdf.pages:
            raise PdfInputError("Upload a PDF with at least one page.")
    except PdfInputError:
        raise
    except (PdfReadError, ValueError, RecursionError, TypeError, KeyError, IndexError):
        raise PdfInputError("Upload a valid PDF with readable pages.") from None


class DocumentStore:
    def __init__(self, settings: Settings):
        self.settings = settings
        self.root = settings.data_dir / "documents"

    def _connect(self) -> sqlite3.Connection:
        return sqlite3.connect(self.root / "uploads.sqlite3")

    def initialize(self) -> None:
        self.root.mkdir(parents=True, exist_ok=True)
        with closing(self._connect()) as db, db:
            db.execute("""
                CREATE TABLE IF NOT EXISTS uploads (
                    id TEXT PRIMARY KEY, owner TEXT NOT NULL, fingerprint TEXT NOT NULL,
                    record TEXT NOT NULL, status TEXT NOT NULL
                )
            """)
            interrupted = db.execute("SELECT record FROM uploads WHERE status = 'processing'").fetchall()
        for (record,) in interrupted:
            self.fail(DocumentStatus.model_validate_json(record), "Processing was interrupted. Upload the PDF again.")

    def create(self, filename: str, owner: str, payload: bytes) -> DocumentStatus:
        document_id = f"doc_{uuid4().hex}"
        while document_id == self.settings.default_document_id:
            document_id = f"doc_{uuid4().hex}"
        record = DocumentStatus(document_id=document_id, filename=filename, status="processing")
        with closing(self._connect()) as db, db:
            db.execute(
                "INSERT INTO uploads VALUES (?, ?, ?, ?, ?)",
                (record.document_id, owner, sha256(payload).hexdigest(), record.model_dump_json(), record.status),
            )
        folder = self.root / record.document_id
        try:
            folder.mkdir()
            (folder / "input.pdf").write_bytes(payload)
        except OSError:
            self.fail(record, "Could not save the PDF. Upload it again.")
            raise
        return record

    def get(self, document_id: str, owner: str) -> tuple[DocumentStatus, str] | None:
        with closing(self._connect()) as db:
            row = db.execute(
                "SELECT record, fingerprint FROM uploads WHERE id = ? AND owner = ?", (document_id, owner),
            ).fetchone()
        if row is None:
            return None
        return DocumentStatus.model_validate_json(row[0]), row[1]

    def _save(self, record: DocumentStatus) -> None:
        with closing(self._connect()) as db, db:
            db.execute(
                "UPDATE uploads SET record = ?, status = ? WHERE id = ?",
                (record.model_dump_json(), record.status, record.document_id),
            )

    def fail(self, record: DocumentStatus, message: str) -> None:
        folder = self.root / record.document_id
        try:
            shutil.rmtree(folder)
        except FileNotFoundError:
            pass
        except OSError:
            logger.error("Could not discard artifacts for %s", record.document_id)
        self._save(record.model_copy(update={"status": "failed", "error": message}))

    def process(self, record: DocumentStatus, embeddings: RetrievalEmbeddings) -> None:
        folder = self.root / record.document_id
        path = folder / "input.pdf"
        try:
            key = self.settings.google_api_key
            provider = GeminiFigureDescriber(key) if key is not None else None
            cache = FigureCache(folder / "figure-descriptions") if provider is not None else None
            evidence = enrich_pdf(path, ingest_pdf(path), figure_provider=provider, figure_cache=cache)
            build_index(folder, record.document_id, evidence, embeddings)
            warnings = [ExtractionWarning(code=issue.code, page=issue.page) for issue in evidence.issues]
            self._save(record.model_copy(update={"status": "ready", "warnings": warnings}))
        except Exception as error:
            logger.warning("PDF processing failed for %s (%s)", record.document_id, type(error).__name__)
            self.fail(record, "Could not extract and index usable PDF evidence. Upload a readable PDF and try again.")
