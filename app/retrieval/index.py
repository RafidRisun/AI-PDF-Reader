import json
import re
import unicodedata
from collections import Counter
from dataclasses import asdict
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path
from tempfile import NamedTemporaryFile
from typing import Literal
from zipfile import BadZipFile, ZipFile

import numpy as np
from langchain_core.documents import Document
from rank_bm25 import BM25Plus

from app.ingestion.chunks import PROSE_OVERLAP, PROSE_SIZE, chunk_evidence
from app.ingestion.models import IngestionResult

from .embeddings import RetrievalEmbeddings

SearchMethod = Literal["hybrid", "dense", "bm25"]
_SCHEMA_VERSION = 1
_DOCUMENT_ID = re.compile(r"[a-z0-9][a-z0-9_-]{0,79}")
_DIGEST = re.compile(r"[0-9a-f]{64}")
_TERMS = re.compile(r"\d+(?:[.,]\d+)*|[^\W\d_]+|[=+−×÷<>%]")
_RRF_CONSTANT = 60


class IndexUnavailableError(RuntimeError):
    """The selected document's persisted index could not be loaded."""


def _artifact_path(root: Path, document_id: str) -> Path:
    if not _DOCUMENT_ID.fullmatch(document_id):
        raise ValueError("Invalid document ID. Use 1–80 lowercase ASCII letters, digits, underscores or hyphens, starting with a letter or digit.")
    return root / f"index-{document_id}.zip"


def _terms(text: str) -> list[str]:
    return _TERMS.findall(unicodedata.normalize("NFKC", text).casefold())


def _index_text(chunk: Document) -> str:
    heading = " ".join(chunk.metadata["section_path"][-1:])
    label = chunk.metadata["label"]
    return "\n".join(part for part in (heading, label, chunk.page_content) if part)


def _normalized_vectors(rows: list[list[float]], count: int) -> np.ndarray:
    vectors = np.asarray(rows, dtype=np.float64)
    if vectors.ndim != 2 or vectors.shape[0] != count or not vectors.shape[1]:
        raise ValueError("The embedding model returned the wrong number or shape of vectors.")
    lengths = np.linalg.norm(vectors, axis=1)
    if not np.isfinite(lengths).all() or (lengths == 0).any():
        raise ValueError("The embedding model returned a zero or non-finite vector.")
    return np.ascontiguousarray(vectors / lengths[:, None], dtype=np.float32)


def _extractor_versions() -> dict[str, str]:
    versions = {}
    for package in ("docling", "docling-core", "PyMuPDF", "rapidocr"):
        try:
            versions[package] = version(package)
        except PackageNotFoundError:
            continue
    return versions


def build_index(
    root: Path, document_id: str, evidence: IngestionResult, embeddings: RetrievalEmbeddings,
) -> Path:
    """Atomically publish chunks, exact FAISS index vectors and coverage for one PDF."""
    path = _artifact_path(root, document_id)
    if not _DIGEST.fullmatch(evidence.sha256):
        raise ValueError("Invalid PDF fingerprint.")
    chunks = chunk_evidence(evidence, document_id)
    if not chunks:
        raise ValueError("The PDF contains no usable evidence to index.")
    vectors = _normalized_vectors(embeddings.embed_documents([_index_text(chunk) for chunk in chunks]), len(chunks))
    coverage = {
        "status": evidence.status,
        "pages": [asdict(page) for page in evidence.pages],
        "issues": [asdict(issue) for issue in evidence.issues],
        "indexed_pages": sorted({page for chunk in chunks for page in chunk.metadata["pages"]}),
        "chunks_by_type": dict(Counter(chunk.metadata["type"] for chunk in chunks)),
    }
    manifest = {
        "schema_version": _SCHEMA_VERSION,
        "document_id": document_id,
        "pdf_sha256": evidence.sha256,
        "page_count": evidence.page_count,
        "embedding_model": embeddings.model_id,
        "dimension": vectors.shape[1],
        "chunk_count": len(chunks),
        "prose_size": PROSE_SIZE,
        "prose_overlap": PROSE_OVERLAP,
        "extractor_versions": _extractor_versions(),
        "coverage": coverage,
    }
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = None
    try:
        with NamedTemporaryFile(dir=path.parent, suffix=".tmp", delete=False) as stream:
            temporary = Path(stream.name)
            with ZipFile(stream, "w") as archive:
                archive.writestr("manifest.json", json.dumps(manifest, ensure_ascii=False))
                records = [chunk.model_dump(include={"id", "metadata", "page_content"}) for chunk in chunks]
                archive.writestr("chunks.json", json.dumps(records, ensure_ascii=False))
                with archive.open("faiss-vectors.npy", "w", force_zip64=True) as vector_file:
                    np.save(vector_file, vectors, allow_pickle=False)
        temporary.replace(path)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)
    return path


class DocumentIndex:
    """Search a single loaded document through FAISS, BM25 or rank fusion."""

    def __init__(
        self, chunks: list[Document], vectors: np.ndarray, manifest: dict, embeddings: RetrievalEmbeddings,
    ) -> None:
        import faiss

        self._chunks = chunks
        self.manifest = manifest
        self._embeddings = embeddings
        self._dense = faiss.IndexFlatIP(vectors.shape[1])
        self._dense.add(vectors)
        corpus = [_terms(_index_text(chunk)) for chunk in chunks]
        # BM25Plus with no delta keeps scores positive on matches even in a one-chunk PDF.
        self._lexical = BM25Plus(corpus, delta=0) if any(corpus) else None

    def _dense_ranking(self, question: str, limit: int) -> list[int]:
        query = _normalized_vectors([self._embeddings.embed_query(question)], 1)
        if query.shape[1] != self._dense.d:
            raise ValueError("The query embedding dimension does not match the selected index.")
        _, indices = self._dense.search(query, limit)
        return indices[0].tolist()

    def _lexical_ranking(self, question: str, limit: int) -> list[int]:
        terms = list(dict.fromkeys(_terms(question)))
        if not terms or self._lexical is None:
            return []
        scores = self._lexical.get_scores(terms)
        ranking = np.argsort(-scores, kind="stable")[:limit]
        return [int(index) for index in ranking if scores[index] > 0]

    def search(self, question: str, *, limit: int = 5, method: SearchMethod = "hybrid") -> list[Document]:
        question = question.strip()
        if not question:
            raise ValueError("Enter a question to search the selected document.")
        if type(limit) is not int or limit < 1:
            raise ValueError("The search limit must be a positive integer.")
        if method not in ("hybrid", "dense", "bm25"):
            raise ValueError("Choose hybrid, dense or bm25 search.")

        size = min(limit, len(self._chunks))
        if method == "dense":
            ranking = self._dense_ranking(question, size)
        elif method == "bm25":
            ranking = self._lexical_ranking(question, size)
        else:
            depth = min(max(size * 2, 20), len(self._chunks))
            dense = self._dense_ranking(question, depth)
            lexical = self._lexical_ranking(question, depth)
            scores: dict[int, float] = {}
            for candidates in (dense, lexical):
                for rank, index in enumerate(candidates, start=1):
                    scores[index] = scores.get(index, 0.0) + 1 / (_RRF_CONSTANT + rank)
            ranking = sorted(scores, key=lambda index: (-scores[index], index))[:size]
        return [self._chunks[index].model_copy(deep=True) for index in ranking]


def _validate_chunk(chunk: Document, document_id: str, fingerprint: str, page_count: int) -> None:
    metadata = chunk.metadata
    if metadata["document_id"] != document_id or metadata["pdf_sha256"] != fingerprint:
        raise IndexUnavailableError("A chunk does not match the selected document identity.")
    pages = metadata["pages"]
    if (
        not isinstance(pages, list) or not pages or metadata["page"] != pages[0]
        or any(type(page) is not int or not 1 <= page <= page_count for page in pages)
        or metadata["type"] not in ("text", "table", "figure", "formula")
        or not isinstance(metadata["label"], str) or not isinstance(metadata["section"], str)
        or not isinstance(metadata["section_path"], list)
        or not all(isinstance(part, str) for part in metadata["section_path"])
        or not chunk.id or not _DIGEST.fullmatch(chunk.id) or not chunk.page_content.strip()
    ):
        raise IndexUnavailableError("A chunk has invalid citation metadata or content.")


def load_index(
    root: Path, document_id: str, embeddings: RetrievalEmbeddings, *, expected_sha256: str | None = None,
) -> DocumentIndex:
    """Open only the named artifact and rebuild the FAISS and BM25 search structures."""
    path = _artifact_path(root, document_id)
    try:
        with ZipFile(path) as archive:
            manifest = json.loads(archive.read("manifest.json"))
            if manifest["schema_version"] != _SCHEMA_VERSION:
                raise IndexUnavailableError("The selected index format is unsupported. Rebuild the index.")
            if manifest["document_id"] != document_id:
                raise IndexUnavailableError("The index does not match the selected document identity.")
            fingerprint = manifest["pdf_sha256"]
            if not _DIGEST.fullmatch(fingerprint) or (expected_sha256 is not None and fingerprint != expected_sha256):
                raise IndexUnavailableError("The index does not match the selected PDF fingerprint.")
            if manifest["embedding_model"] != embeddings.model_id:
                raise IndexUnavailableError("The selected index requires a different embedding model.")
            chunks = [Document.model_validate(record) for record in json.loads(archive.read("chunks.json"))]
            with archive.open("faiss-vectors.npy") as vector_file:
                vectors = np.load(vector_file, allow_pickle=False)
        page_count = manifest["page_count"]
        if type(page_count) is not int or page_count < 1:
            raise IndexUnavailableError("The selected index has an invalid physical page count.")
        for chunk in chunks:
            _validate_chunk(chunk, document_id, fingerprint, page_count)
        if (
            not chunks or len({chunk.id for chunk in chunks}) != len(chunks)
            or manifest["chunk_count"] != len(chunks)
            or type(manifest["dimension"]) is not int or manifest["dimension"] < 1
            or not isinstance(vectors, np.ndarray) or vectors.dtype != np.float32
            or vectors.shape != (len(chunks), manifest["dimension"])
            or not np.allclose(np.linalg.norm(vectors, axis=1), 1)
        ):
            raise IndexUnavailableError("The selected index has invalid chunks or vectors.")
    except (OSError, BadZipFile, EOFError, KeyError, TypeError, ValueError) as error:
        raise IndexUnavailableError("The selected document index is missing or unreadable.") from error
    return DocumentIndex(chunks, vectors, manifest, embeddings)
