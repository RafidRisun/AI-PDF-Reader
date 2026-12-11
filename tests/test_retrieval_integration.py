"""Opt-in verification with Docling, the local embedding model, and real PDF bytes."""

import os

import pytest

pytestmark = pytest.mark.skipif(
    os.getenv("NIDUSLAB_VERIFY_RETRIEVAL") != "1", reason="requires local layout and embedding models",
)


def test_conflicting_pdf_facts_stay_with_the_selected_document(tmp_path):
    import pymupdf

    from app.ingestion import enrich_pdf, ingest_pdf
    from app.retrieval import SentenceTransformerEmbeddings, build_index, load_index

    embeddings = SentenceTransformerEmbeddings()
    indexes = tmp_path / "indexes"
    facts = (("first", 17, 1), ("second", 44, 2))
    for document_id, days, deadline_page in facts:
        source = tmp_path / f"{document_id}.pdf"
        with pymupdf.open() as pdf:
            for page_number in (1, 2):
                page = pdf.new_page()
                text = (
                    f"The payment deadline is {days} calendar days from the date of invoice."
                    if page_number == deadline_page else "Customer support handles product returns and exchanges."
                )
                page.insert_text((72, 100), text, fontsize=12)
            pdf.save(source)
        evidence = enrich_pdf(source, ingest_pdf(source))
        build_index(indexes, document_id, evidence, embeddings)

    for document_id, days, page in facts:
        index = load_index(indexes, document_id, embeddings)
        for method in ("dense", "bm25", "hybrid"):
            result = index.search("What is the payment deadline?", method=method, limit=1)[0]
            assert result.metadata["document_id"] == document_id
            assert result.metadata["page"] == page
            assert f"{days} calendar days" in result.page_content


def test_calculates_the_house_price_from_the_matching_textbook_index():
    import json
    import re
    from hashlib import sha256
    from pathlib import Path

    from langchain_core.runnables import RunnableLambda

    from app.chains import answer_question
    from app.config import Settings
    from app.retrieval import SentenceTransformerEmbeddings, load_index

    if not (pdf := os.getenv("NIDUSLAB_TEXTBOOK_PDF")):
        pytest.skip("set NIDUSLAB_TEXTBOOK_PDF and build the textbook index first")
    root = Settings().data_dir / "indexes"
    index = load_index(root, "textbook", SentenceTransformerEmbeddings(),
                       expected_sha256=sha256(Path(pdf).read_bytes()).hexdigest())

    def propose(prompt):
        payload = json.loads(prompt.to_messages()[-1].content)
        evidence = payload["evidence"][0]
        assert evidence["sources"][0]["page"] == 16
        example_text = evidence["content"].split("\n\n")[1]
        model_description = " ".join(re.split(r"(?<=[.!?])\s+", example_text, maxsplit=2)[:2])
        return {
            "status": "calculation_required", "answer": "", "source_ids": [],
            "calculation": {
                "formula_id": evidence["id"], "formula_quote": model_description,
                "inputs": [
                    {"name": "area", "quantity": "100 square metre", "source_id": None},
                    {"name": "age", "quantity": "20 years", "source_id": None},
                ],
            },
        }

    response = answer_question(
        "What price does the fitted model predict for a 100 square metre house aged 20 years?",
        index, RunnableLambda(propose),
    )
    assert response.answer.splitlines() == [
        "Formula: house prices = 40 + 2.1 × area − 1.5 × age",
        "Substitution: 40 + 2.1 × 100 − 1.5 × 20 (area = 100 m², age = 20 years)",
        "Result: 220 thousand dollars",
    ]
    assert [source.model_dump() for source in response.sources] == [
        {"section": "Worked Example: Reading a fitted model", "page": 16, "type": "text", "label": ""},
    ]
