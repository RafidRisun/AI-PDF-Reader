import pytest

from app.ingestion.formulas import select_formula


def test_clean_fraction_preserves_the_sign_and_exponent():
    native = "sigmoid(z) = 1 1 + e-z . (4.1.1)"
    latex = r"\operatorname{sigmoid}(z) = \frac{1}{1 + e^{-z}}"
    result = select_formula(native, latex, label="4.1.1", fraction=("1", "1 + e-z"), scripts=("-z",))

    assert result.status == "enriched"
    assert result.selected == latex
    assert result.native == native


@pytest.mark.parametrize("candidate", [
    r"\operatorname{sigmoid}(z) = \frac{1}{1 + e^{+z}}",
    r"\operatorname{sigmoid}(z) = \frac{1}{1 + e-z}",
    r"\operatorname{sigmoid}(z) = \frac{1}{1 + e^{-z}",
    r"\operatorname{sigmoid}(z) = \frac{1 1}{+ e^{-z}}",
])
def test_changed_or_malformed_structured_candidate_remains_unresolved(candidate):
    native = "sigmoid(z) = 1 1 + e-z . (4.1.1)"
    result = select_formula(native, candidate, label="4.1.1", fraction=("1", "1 + e-z"), scripts=("-z",))

    assert result.status == "unresolved"
    assert result.selected is None
    assert result.enriched == candidate


def test_linear_formula_keeps_readable_native_when_enrichment_is_corrupted():
    native = "predicted value = intercept + weight × feature. (3.1.1)"
    result = select_formula(native, r"\predicted value = i n t e r c e p t + w e i g h t", label="3.1.1")

    assert result.status == "native"
    assert result.selected == native


def test_fraction_with_lost_variable_names_stays_unresolved():
    native = "P(hypothesis | evidence) = P(evidence | hypothesis) × P(hypothesis) P(evidence) . (2.2.1)"
    candidate = r"P(pothesis \mid evidence) = \frac{P(evidence \mid pothesis) \times P(pothesis)}{P(evidence)}"
    result = select_formula(native, candidate, label="2.2.1",
                            fraction=("P(evidence | hypothesis) × P(hypothesis)", "P(evidence)"))

    assert result.status == "unresolved"


@pytest.mark.parametrize("native", ["x =", "x = a +"])
def test_incomplete_native_formula_stays_unresolved(native):
    assert select_formula(native, None).status == "unresolved"


def test_lowered_script_cannot_be_promoted_to_an_exponent():
    pymupdf = pytest.importorskip("pymupdf")
    from app.ingestion.formulas import validate_formula
    from app.ingestion.models import Element, Region

    with pymupdf.open() as pdf:
        page = pdf.new_page()
        page.insert_text((100, 100), "y = x", fontsize=12)
        page.insert_text((127, 103), "1", fontsize=8)
        item = Element("formula", (), (Region(1, (95, 80, 145, 115)),),
                       original_formula="y = x1", enriched_formula="y = x^{1}")

        assert validate_formula(item, pdf).status == "unresolved"


def test_recovers_an_unambiguous_fraction_when_the_model_loses_a_label():
    pymupdf = pytest.importorskip("pymupdf")
    from app.ingestion.formulas import validate_formula
    from app.ingestion.models import Element, Region

    with pymupdf.open() as pdf:
        page = pdf.new_page()
        page.insert_text((100, 104), "rate =", fontsize=10)
        page.insert_text((135, 96), "successes", fontsize=10)
        page.draw_line((133, 101), (181, 101))
        page.insert_text((140, 114), "attempts", fontsize=10)
        item = Element("formula", (), (Region(1, (98, 86, 183, 118)),),
                       original_formula="rate = successes attempts", enriched_formula=r"rate = \frac{success}{attempts}")

        result = validate_formula(item, pdf)

    assert result.status == "geometry"
    assert result.selected == "rate = (successes) / (attempts)"
    assert result.enriched == item.enriched_formula
