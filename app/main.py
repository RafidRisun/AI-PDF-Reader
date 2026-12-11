import logging
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from contextlib import asynccontextmanager
from functools import cache
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from app.api.routes import create_router
from app.chains import AnswerUnavailableError, gemini_generator
from app.config import Settings
from app.documents.jobs import DocumentStore
from app.retrieval import SentenceTransformerEmbeddings

logger = logging.getLogger(__name__)
STATIC_DIR = Path(__file__).with_name("static")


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

    api.include_router(create_router(settings, store, embeddings, generator))
    api.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")

    @api.get("/", include_in_schema=False)
    def browser():
        return FileResponse(STATIC_DIR / "index.html")

    return api


app = create_app()
