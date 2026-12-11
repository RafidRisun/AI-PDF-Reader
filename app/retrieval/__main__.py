import argparse
import json
from pathlib import Path

from app.config import Settings
from app.ingestion import PdfExtractionError, enrich_pdf, ingest_pdf
from app.ingestion.figures import FigureCache, GeminiFigureDescriber

from . import IndexUnavailableError, SentenceTransformerEmbeddings, build_index, load_index


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="Build or search a local index for one PDF.")
    parser.add_argument("--index-dir", type=Path, help="Defaults to the indexes folder under DATA_DIR.")
    commands = parser.add_subparsers(dest="command", required=True)
    index_command = commands.add_parser("index", help="Parse and index a PDF.")
    index_command.add_argument("document_id")
    index_command.add_argument("pdf", type=Path)
    index_command.add_argument("--enrich-formulas", action="store_true")
    index_command.add_argument("--describe-figures", action="store_true", help="Enable Gemini figure descriptions.")
    search_command = commands.add_parser("search", help="Return ranked evidence for a document.")
    search_command.add_argument("document_id")
    search_command.add_argument("question")
    search_command.add_argument("--method", choices=("hybrid", "dense", "bm25"), default="hybrid")
    search_command.add_argument("--limit", type=int, default=5)
    args = parser.parse_args(argv)
    settings = Settings()
    root = args.index_dir or settings.data_dir / "indexes"
    embeddings = SentenceTransformerEmbeddings()

    try:
        if args.command == "search":
            index = load_index(root, args.document_id, embeddings)
            results = index.search(args.question, method=args.method, limit=args.limit)
            print(json.dumps([result.model_dump() for result in results], indent=2))
            return

        provider = cache = None
        if args.describe_figures:
            if settings.google_api_key is None:
                parser.error("Figure descriptions require GOOGLE_API_KEY.")
            provider = GeminiFigureDescriber(settings.google_api_key)
            cache = FigureCache(settings.data_dir / "figure-descriptions")
        extraction = ingest_pdf(args.pdf, enrich_formulas=args.enrich_formulas)
        evidence = enrich_pdf(args.pdf, extraction, figure_provider=provider, figure_cache=cache)
        path = build_index(root, args.document_id, evidence, embeddings)
        print(path)
    except (IndexUnavailableError, PdfExtractionError, ValueError) as error:
        parser.error(str(error))


if __name__ == "__main__":
    main()
