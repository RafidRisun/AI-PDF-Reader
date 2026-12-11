import json
import re
from hashlib import sha256
from pathlib import Path

import pytest

pytest.importorskip("langchain_core")

from app.ingestion.models import (
    Element, FormulaEvidence, IngestionResult, PageCoverage, Region, TableEvidence,
)
from app.retrieval import IndexUnavailableError, SentenceTransformerEmbeddings, build_index, chunk_evidence, load_index


class KeywordEmbeddings:
    model_id = "test-keywords-v1"
    terms = ("deadline", "support", "crates", "warehouse")

    def embed_query(self, text):
        tokens = set(re.findall(r"\w+", text.lower()))
        return [float(term in tokens) for term in self.terms] + [0.01]

    def embed_documents(self, texts):
        return [self.embed_query(text) for text in texts]


def evidence(*elements, identity="test", pages=2):
    return IngestionResult(
        sha256(identity.encode()).hexdigest(), pages, "success",
        tuple(PageCoverage(page, True, True, False) for page in range(1, pages + 1)),
        elements, (),
    )


def element(text="", *, page=1, section=("Handbook", "Rules"), kind="text", **fields):
    return Element(kind, section, (Region(page, (0, 0, 100, 100)),), text=text, **fields)


def test_chunks_keep_citation_metadata_and_validated_structured_content():
    source = evidence(
        element("General policy."),
        element(kind="table", label="Table 1", caption="Payment rules",
                table=TableEvidence((("Days",), ("17",)), (0,), "repaired", "| Days |\n| --- |\n| 17 |")),
        element(kind="figure", label="Figure 1", caption="Routing", page=2,
                figure_description="Send cancelled orders to support."),
        element(kind="formula", page=2, label="(1)", formula=FormulaEvidence("x", "y", "native", "x")),
        element(kind="formula", page=2, original_formula="unverified",
                formula=FormulaEvidence("unverified", None, "unresolved")),
        element(kind="table", page=2, caption="Unresolved grid",
                table=TableEvidence((("unsafe pairing",),), (), "unresolved")),
        element(kind="figure", page=2),
    )

    chunks = chunk_evidence(source, "manual")
    assert [chunk.metadata["type"] for chunk in chunks] == ["text", "table", "figure", "formula", "table"]
    table, figure, formula, unresolved = chunks[1:]
    assert "| 17 |" in table.page_content
    assert figure.metadata["section"] == "Rules"
    assert figure.metadata["section_path"] == ["Handbook", "Rules"]
    assert figure.metadata["page"] == 2
    assert figure.metadata["label"] == "Figure 1"
    assert "cancelled orders" in figure.page_content
    assert formula.page_content == "x"
    assert formula.metadata["label"] == "(1)"
    assert unresolved.page_content == "Unresolved grid"
    assert all(chunk.metadata["document_id"] == "manual" for chunk in chunks)
    assert [chunk.id for chunk in chunks] == [chunk.id for chunk in chunk_evidence(source, "manual")]
    assert not {chunk.id for chunk in chunks} & {chunk.id for chunk in chunk_evidence(source, "other")}


def test_prose_overlaps_without_crossing_pages_or_sections_and_keeps_examples_whole():
    words = [f"word{n}" for n in range(440)]
    worked = " ".join(["example"] * 450)
    source = evidence(
        element(" ".join(words)),
        element("Different section", section=("Exceptions",)),
        element("Different page", page=2, section=("Exceptions",)),
        element(worked, page=2, section=("Worked Example",)),
    )
    first, second, section, page, example = chunk_evidence(source, "notes")
    assert first.page_content.split() == words[:400]
    assert second.page_content.split() == words[350:]
    assert section.page_content == "Different section"
    assert page.metadata["page"] == 2
    assert example.page_content == worked


def test_prose_uses_pdf_provenance_to_locate_text_within_a_multi_page_element():
    first = "The collection is closed."
    second = "Delivery resumes in July."
    source = evidence(Element(
        "text", ("Policy",),
        (Region(1, (0, 0, 100, 100), (0, len(first))),
         Region(2, (0, 0, 100, 100), (len(first) + 1, len(first) + 1 + len(second)))),
        text=f"{first}\n{second}",
    ))
    chunks = chunk_evidence(source, "policy")
    assert [(chunk.page_content, chunk.metadata["page"]) for chunk in chunks] == [(first, 1), (second, 2)]


def test_keeps_worked_example_together_across_a_page_break_and_a_formula():
    heading = ("Worked Example 1",)
    source = evidence(
        element("Worked Example 1", kind="section_header", section=heading),
        element("Substitute 2 into the expression.", section=heading),
        element(kind="formula", page=2, section=heading, label="(1)",
                formula=FormulaEvidence("2 + x", None, "native", "2 + x")),
        element("The result is 5.", page=2, section=heading),
        element("Next section", page=2, section=("Other topic",)),
    )
    chunks = chunk_evidence(source, "examples")
    example, formula, other = chunks
    assert example.metadata["pages"] == [1, 2]
    assert all(text in example.page_content for text in ("Substitute 2", "2 + x", "result is 5"))
    assert formula.metadata["page"] == 2
    assert other.page_content == "Next section"


def test_caption_without_a_linked_object_remains_retrievable():
    source = evidence(
        element("Table 4. Payment terms.", kind="caption", label="Table 4"),
        element("Figure 1. Unlinked chart.", kind="caption", label="Figure 1"),
        element(kind="table", label="Table 4", caption="Table 4. Payment terms."),
    )
    chunks = chunk_evidence(source, "manual")
    assert [chunk.page_content for chunk in chunks] == ["Figure 1. Unlinked chart.", "Table 4. Payment terms."]


def test_embedding_includes_tail_of_evidence_longer_than_the_model_window():
    import numpy as np

    class Tokenizer:
        def __call__(self, text, **kwargs):
            return {"offset_mapping": [match.span() for match in re.finditer(r"\S+", text)]}

        def num_special_tokens_to_add(self, pair=False):
            return 2

    class SmallModel:
        tokenizer = Tokenizer()
        max_seq_length = 6

        def encode(self, texts, **kwargs):
            return np.asarray([[1, float("deadline" in text.split()[:4])] for text in texts])

    embeddings = SentenceTransformerEmbeddings()
    embeddings._model = SmallModel()
    first, second = embeddings.embed_documents(["a b c d e deadline", "a b c d e extension"])
    assert first[1] > second[1] == 0


@pytest.mark.parametrize("method", ["dense", "bm25", "hybrid"])
def test_reload_searches_only_the_selected_pdf(tmp_path, method):
    embeddings = KeywordEmbeddings()
    records = [
        ("first", evidence(element("The payment deadline is 17 days.", page=1),
                           element("Support handles returns.", page=2), identity="first"), 17, 1),
        ("second", evidence(element("Support handles returns.", page=1),
                            element("The payment deadline is 44 days.", page=2), identity="second"), 44, 2),
    ]
    for document_id, source, _, _ in records:
        build_index(tmp_path, document_id, source, embeddings)

    for document_id, source, days, page in records:
        index = load_index(tmp_path, document_id, embeddings, expected_sha256=source.sha256)
        top = index.search("What is the payment deadline?", method=method, limit=1)[0]
        assert f"{days} days" in top.page_content
        assert top.metadata["document_id"] == document_id
        assert top.metadata["page"] == page
        assert index.manifest["coverage"]["pages"][1]["number"] == 2
    with pytest.raises(IndexUnavailableError):
        load_index(tmp_path, "missing", embeddings)


def test_hybrid_ranking_uses_agreement_between_dense_and_lexical_results(tmp_path):
    class RankedEmbeddings(KeywordEmbeddings):
        def embed_query(self, text):
            return [1.0, 0.0]

        def embed_documents(self, texts):
            return [[1.0, 0.0], [0.8, 0.6], [0.6, 0.8], [0.0, 1.0]]

    embeddings = RankedEmbeddings()
    source = evidence(
        element("Semantic candidate", page=1),
        element("rare component", page=2),
        element("related topic", page=3),
        element("rare rare rare", page=4), pages=4,
    )
    build_index(tmp_path, "index", source, embeddings)
    index = load_index(tmp_path, "index", embeddings)
    assert index.search("rare", method="dense", limit=1)[0].metadata["page"] == 1
    assert index.search("rare", method="bm25", limit=1)[0].metadata["page"] == 4
    assert index.search("rare", method="hybrid", limit=1)[0].metadata["page"] == 2


def test_validates_identity_and_preserves_index_after_failed_rebuild(tmp_path, monkeypatch):
    embeddings = KeywordEmbeddings()
    source = evidence(element("The deadline is 17 days."))
    artifact = build_index(tmp_path, "manual", source, embeddings)
    original_bytes = artifact.read_bytes()
    wrong_model = KeywordEmbeddings()
    wrong_model.model_id = "another-model"
    with pytest.raises(IndexUnavailableError, match="embedding"):
        load_index(tmp_path, "manual", wrong_model)
    with pytest.raises(IndexUnavailableError, match="fingerprint"):
        load_index(tmp_path, "manual", embeddings, expected_sha256="0" * 64)
    with pytest.raises(ValueError, match="document ID"):
        load_index(tmp_path, "../manual", embeddings)
    with pytest.raises(ValueError, match="usable"):
        build_index(tmp_path, "manual", evidence(element()), embeddings)

    def fail_replace(self, target):
        assert self.exists()
        raise OSError("replacement failed")

    with monkeypatch.context() as patch:
        patch.setattr(Path, "replace", fail_replace)
        with pytest.raises(OSError, match="replacement failed"):
            build_index(tmp_path, "manual", evidence(element("The deadline changed.")), embeddings)
    assert not list(tmp_path.glob("*.tmp"))
    assert artifact.read_bytes() == original_bytes
    assert load_index(tmp_path, "manual", embeddings).search("unmatched", method="bm25") == []

    copied = artifact.with_name("index-copied.zip")
    copied.write_bytes(original_bytes)
    with pytest.raises(IndexUnavailableError, match="document identity"):
        load_index(tmp_path, "copied", embeddings)

    artifact.write_bytes(b"truncated")
    with pytest.raises(IndexUnavailableError):
        load_index(tmp_path, "manual", embeddings)


def test_cli_search_prints_ranked_evidence_and_rejects_a_missing_index(tmp_path, monkeypatch, capsys):
    from app.retrieval import __main__ as cli

    monkeypatch.setattr(cli, "SentenceTransformerEmbeddings", KeywordEmbeddings)
    build_index(tmp_path, "manual", evidence(element("The deadline is 17 days.")), KeywordEmbeddings())
    cli.main(["--index-dir", str(tmp_path), "search", "manual", "deadline", "--method", "bm25"])
    result = json.loads(capsys.readouterr().out)
    assert result[0]["metadata"]["page"] == 1
    assert result[0]["page_content"] == "The deadline is 17 days."

    with pytest.raises(SystemExit) as error:
        cli.main(["--index-dir", str(tmp_path), "search", "unknown", "deadline"])
    assert error.value.code == 2
    assert "selected document index is missing" in capsys.readouterr().err
