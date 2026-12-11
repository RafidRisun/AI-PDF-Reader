from dataclasses import replace
from hashlib import sha256
from pathlib import Path

from .figures import FigureCache, FigureDescriber, crop_figure
from .formulas import validate_formula
from .models import FormulaEvidence, IngestionIssue, IngestionResult, TableEvidence
from .pdf import PdfInputError
from .tables import validate_table


def enrich_pdf(
    path: str | Path,
    extraction: IngestionResult,
    *,
    figure_provider: FigureDescriber | None = None,
    figure_cache: FigureCache | None = None,
) -> IngestionResult:
    """Attach structured evidence to an extraction of the same local PDF bytes."""
    import pymupdf

    if (figure_provider is None) != (figure_cache is None):
        raise ValueError("Provide both a figure provider and cache to describe figures.")
    try:
        payload = Path(path).read_bytes()
    except OSError as error:
        raise PdfInputError("Could not read the input PDF for enrichment.") from error
    if sha256(payload).hexdigest() != extraction.sha256:
        raise PdfInputError("The input PDF does not match the extraction fingerprint.")

    enrichment_issues = {"table_unresolved", "formula_unresolved", "figure_region_ambiguous", "figure_description_failed"}
    issues = [issue for issue in extraction.issues if issue.code not in enrichment_issues]
    elements = []
    with pymupdf.open(stream=payload, filetype="pdf") as pdf:
        for item in extraction.elements:
            page = item.regions[0].page if item.regions else None
            if item.kind == "table":
                try:
                    table = validate_table(item, pdf)
                except (RuntimeError, ValueError):
                    table = TableEvidence(item.table_rows, item.header_rows, "unresolved")
                if table.status == "unresolved":
                    issues.append(IngestionIssue("table_unresolved", page, item.label))
                item = replace(item, table=table)
            elif item.kind == "formula":
                try:
                    formula = validate_formula(item, pdf)
                except (RuntimeError, ValueError):
                    formula = FormulaEvidence(item.original_formula or "", item.enriched_formula, "unresolved")
                if formula.status == "unresolved":
                    issues.append(IngestionIssue("formula_unresolved", page, item.label))
                item = replace(item, formula=formula)
            elif item.kind == "figure" and figure_provider is not None and figure_cache is not None:
                if len(item.regions) != 1:
                    issues.append(IngestionIssue("figure_region_ambiguous", page, item.label))
                else:
                    try:
                        png = crop_figure(pdf, item.regions[0])
                        description = figure_cache.describe(extraction.sha256, png, item.caption, figure_provider)
                        item = replace(item, figure_description=description)
                    except (OSError, RuntimeError):
                        issues.append(IngestionIssue("figure_description_failed", page, item.label))
            elements.append(item)

    return replace(extraction, elements=tuple(elements), issues=tuple(issues))
