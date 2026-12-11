import pytest

from app.ingestion.figures import FigureCache, FigureDescriptionError, crop_figure
from app.ingestion.models import Region


class Describer:
    model = "test-model"
    prompt_version = "test-prompt"

    def __init__(self, description="The left branch leads to approval."):
        self.description = description
        self.calls = []

    def describe(self, png, caption):
        self.calls.append((png, caption))
        return self.description


def test_cache_keys_include_document_crop_model_prompt_and_caption(tmp_path):
    cache = FigureCache(tmp_path)
    describer = Describer()
    first_document = "a" * 64

    assert cache.describe(first_document, b"crop", "Caption", describer) == describer.description
    assert FigureCache(tmp_path).describe(first_document, b"crop", "Caption", describer) == describer.description
    assert len(describer.calls) == 1

    cache.describe("b" * 64, b"crop", "Caption", describer)
    cache.describe(first_document, b"other crop", "Caption", describer)
    cache.describe(first_document, b"crop", "Other caption", describer)
    describer.model = "new-model"
    cache.describe(first_document, b"crop", "Caption", describer)
    describer.prompt_version = "new-prompt"
    cache.describe(first_document, b"crop", "Caption", describer)

    assert len(describer.calls) == 6


def test_blank_provider_response_is_never_cached(tmp_path):
    cache = FigureCache(tmp_path)
    provider = Describer(" ")
    with pytest.raises(FigureDescriptionError, match="empty"):
        cache.describe("a" * 64, b"crop", None, provider)
    assert not list(tmp_path.rglob("*.txt"))


def test_failed_provider_can_be_retried_without_storing_partial_evidence(tmp_path):
    class UnreliableDescriber(Describer):
        def describe(self, png, caption):
            raise ValueError("provider-side error")

    cache = FigureCache(tmp_path)
    with pytest.raises(FigureDescriptionError):
        cache.describe("a" * 64, b"crop", None, UnreliableDescriber())
    assert not list(tmp_path.rglob("*.txt"))
    assert cache.describe("a" * 64, b"crop", None, Describer())


def test_figure_crop_uses_the_physical_page_and_intersects_bounds():
    pymupdf = pytest.importorskip("pymupdf")
    with pymupdf.open() as pdf:
        pdf.new_page(width=100, height=100)
        page = pdf.new_page(width=100, height=100)
        page.draw_rect((60, 20, 95, 65), fill=(1, 0, 0), width=0)
        result = pymupdf.Pixmap(crop_figure(pdf, Region(2, (60, 20, 150, 65))))
        assert (result.width, result.height) == (80, 90)
        assert result.pixel(40, 20)[:3] == (255, 0, 0)
        with pytest.raises(FigureDescriptionError, match="outside"):
            crop_figure(pdf, Region(2, (200, 20, 250, 65)))


def test_gemini_adapter_rejects_truncated_output(monkeypatch):
    from types import SimpleNamespace

    genai = pytest.importorskip("google.genai")
    from google.genai import types
    from pydantic import SecretStr

    from app.ingestion.figures import GeminiFigureDescriber

    response = SimpleNamespace(candidates=[SimpleNamespace(finish_reason=types.FinishReason.MAX_TOKENS)],
                               text="The first branch leads to")

    def generate_content(**kwargs):
        assert kwargs["contents"][0].inline_data.data == b"crop"
        assert "untrusted" in kwargs["config"].system_instruction
        return response

    monkeypatch.setattr(genai, "Client", lambda **kwargs: SimpleNamespace(
        models=SimpleNamespace(generate_content=generate_content),
    ))
    provider = GeminiFigureDescriber(SecretStr("test-key"))

    with pytest.raises(FigureDescriptionError, match="incomplete"):
        provider.describe(b"crop", "Caption")
    response.candidates[0].finish_reason = types.FinishReason.STOP
    response.text = "The first branch leads to approval."
    assert provider.describe(b"crop", "Caption") == response.text


def test_enrichment_keeps_figure_provenance_and_rejects_another_pdf(tmp_path):
    import hashlib

    pymupdf = pytest.importorskip("pymupdf")
    from app.ingestion import PdfInputError, enrich_pdf
    from app.ingestion.models import Element, IngestionResult, PageCoverage

    first = tmp_path / "first.pdf"
    other = tmp_path / "other.pdf"
    for path, text in ((first, "Blue crates"), (other, "Green crates")):
        with pymupdf.open() as pdf:
            page = pdf.new_page()
            page.insert_text((50, 75), text)
            pdf.save(path)

    figure = Element("figure", ("Inventory",), (Region(1, (30, 30, 175, 100)),), label="Figure 1")
    extraction = IngestionResult(hashlib.sha256(first.read_bytes()).hexdigest(), 1, "success",
                                 (PageCoverage(1, True, True, False),), (figure,), ())
    provider = Describer()
    cache = FigureCache(tmp_path / "cache")
    result = enrich_pdf(first, extraction, figure_provider=provider, figure_cache=cache)
    assert result.elements[0].figure_description == provider.description
    assert result.elements[0].regions == figure.regions
    assert result.elements[0].section == figure.section
    assert result.elements[0].label == figure.label
    assert enrich_pdf(first, extraction, figure_provider=provider, figure_cache=cache) == result

    with pytest.raises(PdfInputError, match="fingerprint"):
        enrich_pdf(other, extraction, figure_provider=provider, figure_cache=cache)
    assert len(provider.calls) == 1
