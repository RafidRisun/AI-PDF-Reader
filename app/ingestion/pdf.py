import re
from collections import Counter
from dataclasses import replace
from hashlib import sha256
from io import BytesIO
from itertools import groupby
from pathlib import Path
from typing import TYPE_CHECKING

from .figures import PDF_RENDER_LOCK
from .models import Element, IngestionIssue, IngestionResult, PageCoverage, Region

if TYPE_CHECKING:
    from docling.document_converter import DocumentConverter
    from docling_core.types.doc import DoclingDocument


MIN_NATIVE_CHARACTERS = 12
CAPTION_LABEL = re.compile(
    r"^\s*((?:table|fig(?:ure)?\.?)\s+(?:[A-Z]+[.-])?"
    r"[A-Z]*\d+(?:[.-]\d+)*[A-Z]?)(?=$|[\s.:)–—-])",
    re.IGNORECASE,
)
EQUATION_LABEL = re.compile(r"\(([A-Z0-9]+(?:\.\d+)+)\)\s*$", re.IGNORECASE)
SECTION_NUMBER = re.compile(r"^([A-Z0-9]+(?:\.\d+)+)\s", re.IGNORECASE)
SECTION_NUMBERED_CAPTION = re.compile(r"\s([A-Z0-9]+(?:\.\d+)+)\.\d+[A-Z]?$", re.IGNORECASE)


class PdfInputError(ValueError):
    """The supplied file cannot be used as an input PDF."""


class PdfExtractionError(RuntimeError):
    """The extraction pipeline could not process a validated PDF."""


def _native_text_counts(payload: bytes) -> list[int]:
    with PDF_RENDER_LOCK:
        return _read_native_text_counts(payload)


def _read_native_text_counts(payload: bytes) -> list[int]:
    try:
        import pymupdf
    except ImportError as error:
        raise PdfExtractionError("Install the ingestion extra to process PDFs.") from error

    try:
        pdf = pymupdf.open(stream=payload, filetype="pdf")
    except (pymupdf.FileDataError, ValueError) as error:
        raise PdfInputError("The input is not a valid PDF.") from error

    with pdf:
        if not pdf.is_pdf or not pdf.page_count:
            raise PdfInputError("The input is not a valid PDF with pages.")
        if pdf.needs_pass or (pdf.metadata or {}).get("encryption"):
            raise PdfInputError("The input PDF is encrypted.")

        counts = []
        for index in range(pdf.page_count):
            try:
                page = pdf.load_page(index)
                counts.append(sum(character.isalnum() for character in page.get_text()))
            except RuntimeError:
                # A damaged native text layer can still have a readable rendering.
                counts.append(0)
        return counts


def _convert(
    payload: bytes,
    name: str,
    page_range: tuple[int, int],
    full_page_ocr: bool,
    *,
    converters: dict[bool, "DocumentConverter"],
    ocr_language: str,
    artifacts_path: Path | None,
    enrich_formulas: bool,
) -> tuple[str, "DoclingDocument"]:
    from docling.datamodel.accelerator_options import AcceleratorDevice, AcceleratorOptions
    from docling.datamodel.base_models import InputFormat
    from docling.datamodel.pipeline_options import OcrMode, PdfPipelineOptions, RapidOcrOptions, TableFormerMode
    from docling.document_converter import DocumentConverter, PdfFormatOption
    from docling_core.types.io import DocumentStream

    if full_page_ocr not in converters:
        options = PdfPipelineOptions(
            artifacts_path=artifacts_path,
            do_ocr=full_page_ocr,
            do_table_structure=True,
            do_formula_enrichment=enrich_formulas,
            enable_remote_services=False,
            accelerator_options=AcceleratorOptions(device=AcceleratorDevice.CPU),
            ocr_options=RapidOcrOptions(mode=OcrMode.FULL_PAGE, lang=[ocr_language], backend="onnxruntime"),
        )
        options.table_structure_options.mode = TableFormerMode.ACCURATE
        converters[full_page_ocr] = DocumentConverter(
            allowed_formats=[InputFormat.PDF],
            format_options={InputFormat.PDF: PdfFormatOption(pipeline_options=options)},
        )

    result = converters[full_page_ocr].convert(
        DocumentStream(name=name, stream=BytesIO(payload)), page_range=page_range, raises_on_error=False,
    )
    return result.status.value, result.document


def _elements(
    doc: "DoclingDocument",
    headings: list[tuple[int, str]],
    pages: set[int],
    issues: list[IngestionIssue],
    text_pages: set[int],
) -> list[Element]:
    from docling_core.types.doc import PictureItem, SectionHeaderItem, TableItem, TextItem

    elements = []
    page_headings: dict[int, list[tuple[Region, tuple[str, ...]]]] = {}
    for item, _ in doc.iterate_items(traverse_pictures=True):
        if not isinstance(item, (TextItem, PictureItem, TableItem)):
            continue

        provenance = [prov for prov in item.prov if prov.page_no in pages]
        regions = []
        for prov in provenance:
            box = prov.bbox.to_top_left_origin(doc.pages[prov.page_no].size.height)
            regions.append(Region(prov.page_no, (box.l, box.t, box.r, box.b), prov.charspan))

        kind = item.label.value
        if not regions:
            issues.append(IngestionIssue("missing_provenance", detail=kind))
            continue

        text = (item.text or item.orig) if isinstance(item, TextItem) else ""
        if text.strip() and (kind == "title" or isinstance(item, SectionHeaderItem)):
            previous_section = tuple(title for _, title in headings)
            for region in regions:
                page_headings.setdefault(region.page, []).append((region, previous_section))
            level = 0 if kind == "title" else item.level
            while headings and headings[-1][0] >= level:
                headings.pop()
            headings.append((level, text.strip()))

        caption = None
        rows = ()
        header_rows = ()
        if isinstance(item, (TableItem, PictureItem)):
            caption = item.caption_text(doc).strip() or None
            if isinstance(item, TableItem):
                grid = item.data.grid
                rows = tuple(tuple(cell.text for cell in row) for row in grid)
                header_rows = tuple(index for index, row in enumerate(grid) if any(cell.column_header for cell in row))
            else:
                kind = "figure"

        label = CAPTION_LABEL.match(caption or (text if kind == "caption" else ""))
        if kind == "formula":
            label = EQUATION_LABEL.search(item.orig or "") or EQUATION_LABEL.search(text)

        item_pages = {region.page for region in regions}
        if len(item_pages) == 1:
            if any(character.isalnum() for character in text) or any(
                character.isalnum() for row in rows for cell in row for character in cell
            ):
                text_pages.update(item_pages)
        elif text:
            for prov in provenance:
                start, end = prov.charspan
                if any(character.isalnum() for character in text[start:end]):
                    text_pages.add(prov.page_no)

        section = tuple(title for _, title in headings)
        if kind in {"figure", "table"}:
            first_region = regions[0]
            following = [
                (heading.bounds[1], previous)
                for heading, previous in page_headings.get(first_region.page, ())
                if heading.bounds[1] >= first_region.bounds[3]
            ]
            if following:
                # Docling can emit a floating object after a heading it sits above.
                section = min(following, key=lambda match: match[0])[1]

        elements.append(Element(
            kind=kind,
            section=section,
            regions=tuple(regions),
            text=text,
            label=label.group(1) if label else None,
            caption=caption,
            table_rows=rows,
            header_rows=header_rows,
            original_formula=item.orig if kind == "formula" else None,
            enriched_formula=(item.text or None) if kind == "formula" else None,
        ))
    return elements


def _resolve_caption_sections(elements: list[Element]) -> list[Element]:
    sections: dict[str, set[tuple[str, ...]]] = {}
    for element in elements:
        if element.kind in {"section_header", "title"} and (number := SECTION_NUMBER.match(element.text)):
            sections.setdefault(number[1].casefold(), set()).add(element.section)

    resolved = []
    for element in elements:
        if element.kind in {"figure", "table"} and element.label and element.section:
            caption_number = SECTION_NUMBERED_CAPTION.search(element.label)
            current_number = SECTION_NUMBER.match(element.section[-1])
            if caption_number and current_number:
                owner = caption_number[1].casefold()
                current = current_number[1].casefold()
                candidates = sections.get(owner, set())
                # Use the numbered heading for floats when both numbers follow the same chapter scheme.
                if owner != current and owner.split(".")[0] == current.split(".")[0] and len(candidates) == 1:
                    element = replace(element, section=next(iter(candidates)))
        resolved.append(element)
    return resolved


def ingest_pdf(
    path: str | Path, *, ocr_language: str = "en", artifacts_path: Path | None = None,
    enrich_formulas: bool = False,
) -> IngestionResult:
    """Extract one local PDF with physical-page provenance and coverage warnings."""
    try:
        payload = Path(path).read_bytes()
    except OSError as error:
        raise PdfInputError("Could not read the input PDF.") from error

    native_counts = _native_text_counts(payload)
    full_ocr_pages = [count < MIN_NATIVE_CHARACTERS for count in native_counts]
    headings = []
    elements = []
    processed = set()
    text_pages = set()
    converters = {}
    issues = []

    for full_page_ocr, group in groupby(enumerate(full_ocr_pages, 1), key=lambda entry: entry[1]):
        numbers = [page for page, _ in group]
        page_range = (numbers[0], numbers[-1])
        page_span = f"{page_range[0]}–{page_range[1]}"
        try:
            status, doc = _convert(
                payload, "document.pdf", page_range, full_page_ocr,
                converters=converters, ocr_language=ocr_language, artifacts_path=artifacts_path,
                enrich_formulas=enrich_formulas,
            )
            if status not in {"success", "partial_success"}:
                raise PdfExtractionError(f"PDF conversion failed for pages {page_span}.")

            converted_pages = set(doc.pages).intersection(numbers)
            elements.extend(_elements(doc, headings, converted_pages, issues, text_pages))
        except PdfExtractionError:
            raise
        except Exception as error:
            raise PdfExtractionError(f"PDF conversion failed for pages {page_span}.") from error

        if status == "partial_success":
            issues.append(IngestionIssue("partial_conversion", detail=page_span))
        processed.update(converted_pages)

    label_counts = Counter()
    for item in elements:
        if item.kind in {"table", "figure"} and item.label:
            item_pages = {region.page for region in item.regions}
            label_counts.update((page, item.label) for page in item_pages)

    pages = tuple(
        PageCoverage(number, number in processed, number in text_pages, full_page_ocr)
        for number, full_page_ocr in enumerate(full_ocr_pages, 1)
    )
    for page in pages:
        if not page.processed:
            issues.append(IngestionIssue("not_processed", page.number))
        elif not page.has_text:
            issues.append(IngestionIssue("no_text", page.number))
    for (page, label), count in label_counts.items():
        if count > 1:
            issues.append(IngestionIssue("duplicate_label", page, label))

    incomplete = not text_pages or any(issue.code in {"partial_conversion", "not_processed"} for issue in issues)
    return IngestionResult(
        sha256=sha256(payload).hexdigest(),
        page_count=len(pages),
        status="partial" if incomplete else "success",
        pages=pages,
        elements=tuple(_resolve_caption_sections(elements)),
        issues=tuple(issues),
    )
