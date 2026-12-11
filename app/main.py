import logging
import re
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from contextlib import asynccontextmanager
from functools import cache
from hashlib import sha256
from pathlib import PurePosixPath
from secrets import token_hex
from typing import Annotated

from fastapi import FastAPI, File, HTTPException, Request, Response, UploadFile
from fastapi.responses import JSONResponse
from starlette.concurrency import run_in_threadpool

from app.api.models import AskRequest
from app.chains import AnswerProviderError, AnswerUnavailableError, answer_question, gemini_generator
from app.chains.answer import Answer
from app.config import DocumentId, Settings
from app.documents.jobs import DocumentStatus, DocumentStore, validate_pdf
from app.ingestion import PdfInputError
from app.retrieval import IndexUnavailableError, SentenceTransformerEmbeddings, load_index

logger = logging.getLogger(__name__)
_SESSION_COOKIE = "niduslab_session"


def _session_token(request: Request) -> str:
    token = request.cookies.get(_SESSION_COOKIE, "")
    return token if re.fullmatch(r"[0-9a-f]{64}", token) else ""


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings if settings is not None else Settings()
    store = DocumentStore(settings)
    embeddings = SentenceTransformerEmbeddings()

    @cache
    def generator():
        if settings.google_api_key is None:
            raise AnswerUnavailableError("The server has no Gemini API key configured.")
        return gemini_generator(settings.google_api_key)

    @asynccontextmanager
    async def lifespan(api: FastAPI):
        store.initialize()
        with ThreadPoolExecutor(max_workers=1, thread_name_prefix="pdf-ingestion") as worker:
            api.state.worker = worker
            yield

    api = FastAPI(title="NidusLab PDF Chatbot", lifespan=lifespan)

    @api.exception_handler(sqlite3.Error)
    async def storage_unavailable(request: Request, error: sqlite3.Error):
        logger.warning("Upload metadata unavailable (%s)", type(error).__name__)
        return JSONResponse(status_code=503, content={"detail": "Upload storage is unavailable. Try again later."})

    def selected_upload(document_id: str, request: Request) -> tuple[DocumentStatus, str]:
        token = _session_token(request)
        row = store.get(document_id, sha256(token.encode()).hexdigest()) if token else None
        if row is None:
            raise HTTPException(404, "Document not found.", headers={"Cache-Control": "no-store"})
        return row

    @api.post(
        "/documents", status_code=202, response_model=DocumentStatus, response_model_exclude_none=True,
        max_body_size=settings.max_upload_bytes + 64 * 1024,
        responses={413: {"description": "PDF exceeds the upload limit"}, 503: {"description": "Storage unavailable"}},
    )
    async def upload(request: Request, response: Response, file: Annotated[UploadFile, File()]):
        """Upload a PDF. Processing may send figure crops and captions to Gemini."""
        payload = await file.read(settings.max_upload_bytes + 1)
        if len(payload) > settings.max_upload_bytes:
            raise HTTPException(413, "The PDF exceeds the configured upload size limit.")
        try:
            await run_in_threadpool(validate_pdf, payload)
        except PdfInputError as error:
            raise HTTPException(422, str(error)) from None

        previous_token = _session_token(request)
        token = previous_token or token_hex(32)
        filename = PurePosixPath((file.filename or "").replace("\\", "/")).name
        try:
            record = await run_in_threadpool(
                store.create, filename or "upload.pdf", sha256(token.encode()).hexdigest(), payload,
            )
        except OSError:
            raise HTTPException(503, "Could not save the PDF. Try again later.") from None
        request.app.state.worker.submit(store.process, record, embeddings)
        if not previous_token:
            response.set_cookie(_SESSION_COOKIE, token, httponly=True, samesite="lax",
                                secure=request.url.scheme == "https")
        response.headers["Cache-Control"] = "no-store"
        return record

    @api.get(
        "/documents/{document_id}", response_model=DocumentStatus, response_model_exclude_none=True,
        responses={404: {"description": "Upload unavailable to this session"}},
    )
    def status(document_id: DocumentId, request: Request, response: Response):
        """Check an upload using the session cookie issued by the upload endpoint."""
        response.headers["Cache-Control"] = "no-store"
        return selected_upload(document_id, request)[0]

    @api.post(
        "/ask", response_model=Answer,
        responses={
            404: {"description": "Upload unavailable to this session"},
            409: {"description": "Upload processing or failed"},
            502: {"description": "Answer provider failed"},
            503: {"description": "Selected index or dependency unavailable"},
        },
    )
    def ask(body: AskRequest, request: Request, response: Response) -> Answer:
        """Ask the textbook by default or select an explicit, ready upload."""
        response.headers["Cache-Control"] = "no-store"
        document_id = settings.default_document_id
        root = settings.data_dir / "indexes"
        fingerprint = None
        if body.document_id is not None:
            record, fingerprint = selected_upload(body.document_id, request)
            if record.status == "processing":
                raise HTTPException(409, "The upload is still processing.")
            if record.status == "failed":
                raise HTTPException(409, record.error)
            document_id = record.document_id
            root = store.root / document_id

        try:
            index = load_index(root, document_id, embeddings, expected_sha256=fingerprint)
            return answer_question(body.question, index, generator())
        except IndexUnavailableError:
            raise HTTPException(503, "The selected document index is unavailable.") from None
        except AnswerUnavailableError as error:
            raise HTTPException(503, str(error)) from None
        except AnswerProviderError:
            raise HTTPException(502, "The answer provider failed to return a usable response.") from None
        except (ImportError, OSError, RuntimeError, ValueError) as error:
            logger.warning("Answering failed (%s)", type(error).__name__)
            raise HTTPException(503, "An answering dependency is unavailable. Try again later.") from None

    return api


app = create_app()
