"""Collect retrieval ranks or question-only API responses for the textbook rubric."""

import argparse
import json
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen


def retrieve(cases, index_dir, pdf, include_evidence):
    from app.chains.figures import render_figure, select_figure
    from app.config import Settings
    from app.retrieval import SentenceTransformerEmbeddings, load_index

    settings = Settings()
    root = index_dir or settings.data_dir / "indexes"
    index = load_index(root, settings.default_document_id, SentenceTransformerEmbeddings())
    for case in cases:
        chunks = index.search(case["question"])
        result = {"id": case["id"], "target_rank": None}
        if "page" in case:
            result["target_rank"] = next((
                position for position, chunk in enumerate(chunks, 1)
                if case["page"] in chunk.metadata["pages"]
                and chunk.metadata["type"] == case["type"]
                and ("label" not in case or chunk.metadata["label"] == case["label"])
            ), None)
        if include_evidence:
            result["evidence"] = [
                {"text": chunk.page_content, "metadata": chunk.metadata} for chunk in chunks
            ]
        if case["category"] == "figure":
            figure = select_figure(case["question"], chunks)
            result["selected_figure"] = figure.metadata["label"] if figure else None
            if figure is not None and pdf is not None:
                result["crop_bytes"] = len(render_figure(pdf, figure))
        yield result


def ask(cases, port):
    for case in cases:
        request = Request(
            f"http://127.0.0.1:{port}/ask",
            data=json.dumps({"question": case["question"]}).encode(),
            headers={"Content-Type": "application/json"},
        )
        try:
            with urlopen(request, timeout=180) as response:
                yield {"id": case["id"], "http": response.status, **json.load(response)}
        except HTTPError as error:
            with error:
                try:
                    detail = json.load(error).get("detail", error.reason)
                except (AttributeError, ValueError):
                    detail = error.reason
                yield {"id": case["id"], "http": error.code, "detail": detail}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--api-port", type=int, help="Ask the local API. The server may send excerpts and crops to Gemini.")
    parser.add_argument("--index-dir", type=Path, help="Use an alternate directory for local retrieval.")
    parser.add_argument("--pdf", type=Path, help="Render the selected textbook figure crops during local retrieval.")
    parser.add_argument("--evidence", action="store_true", help="Include the full retrieved excerpts for manual grading.")
    args = parser.parse_args()
    cases = json.loads(Path(__file__).with_name("textbook_questions.json").read_text(encoding="utf-8"))
    rows = retrieve(cases, args.index_dir, args.pdf, args.evidence) if args.api_port is None else ask(cases, args.api_port)
    for row in rows:
        print(json.dumps(row), flush=True)


if __name__ == "__main__":
    main()
