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
