"""Opt-in local checks using the real layout and OCR models."""

import os
import re
from pathlib import Path

import pytest

from app.ingestion import ingest_pdf

pytestmark = pytest.mark.skipif(
    os.getenv("NIDUSLAB_VERIFY_INGESTION") != "1", reason="requires local Docling and OCR models",
)


def test_mixed_pdf_with_unnumbered_table_scan_and_blank_page(tmp_path):
    import pymupdf

    path = tmp_path / "mixed inventory.pdf"
    with pymupdf.open() as pdf, pymupdf.open() as scan:
        first = pdf.new_page(width=600, height=800)
        first.insert_text((72, 82), "The inventory below lists the items in storage.", fontsize=14)
        first.draw_rect((72, 140, 385, 266))
        first.draw_line((272, 140), (272, 266))
        for row, (name, count) in enumerate([("Item", "Count"), ("Walnuts", "17"), ("Hazelnuts", "23")]):
            if row:
                first.draw_line((72, 140 + 42 * row), (385, 140 + 42 * row))
            first.insert_text((82, 166 + 42 * row), name, fontsize=15)
            first.insert_text((290, 166 + 42 * row), count, fontsize=15)
        scanned = scan.new_page(width=600, height=800)
        scanned.insert_text((72, 135), "Field notes confirm seven blue crates.", fontsize=24)
        scanned.insert_text((72, 185), "The crates are stored beside the exit.", fontsize=22)
        second = pdf.new_page(width=600, height=800)
        second.insert_image(second.rect, pixmap=scanned.get_pixmap(dpi=180))
        pdf.new_page(width=600, height=800)
        pdf.save(path)

    with pymupdf.open(path) as source:
        assert not source[1].get_text().strip()
        assert not source[2].get_text().strip()

    result = ingest_pdf(path)

    assert result.page_count == 3
    assert [page.processed for page in result.pages] == [True, True, True]
    assert [page.full_page_ocr for page in result.pages] == [False, True, True]
    assert [page.has_text for page in result.pages] == [True, True, False]
    table = next(item for item in result.elements if item.kind == "table")
    assert table.label is None
    assert table.regions[0].page == 1
    assert ("Walnuts", "17") in table.table_rows
    recognized = " ".join(item.text for item in result.elements if any(r.page == 2 for r in item.regions))
    assert "seven blue crates" in recognized.lower()
    assert {(issue.code, issue.page) for issue in result.issues} == {("no_text", 3)}


def test_textbook_caption_coverage_and_physical_pages():
    import pymupdf

    textbook = os.getenv("NIDUSLAB_TEXTBOOK_PDF")
    if not textbook:
        pytest.skip("set NIDUSLAB_TEXTBOOK_PDF to the assignment textbook")

    with pymupdf.open(Path(textbook)) as source:
        numbered = re.compile(r"^\s*((Table|Figure)\s+[A-Z0-9]+\.\d+\.\d+)\.", re.MULTILINE)
        expected = {
            (kind.lower(), label, page.number + 1)
            for page in source
            for label, kind in numbered.findall(page.get_text())
        }
    assert sum(kind == "table" for kind, _, _ in expected) == 15
    assert sum(kind == "figure" for kind, _, _ in expected) == 18

    result = ingest_pdf(textbook)

    assert result.page_count == 48
    assert [page.number for page in result.pages if page.processed] == list(range(1, 49))
    assert result.status == "success"
    linked = {
        (item.kind, item.label, region.page)
        for item in result.elements if item.kind in {"table", "figure"} and item.label
        for region in item.regions
    }
    assert expected <= linked
    table = next(item for item in result.elements if item.label == "Table 3.5.1" and item.kind == "table")
    assert table.regions[0].page == 18
    zero_row = next(row for row in table.table_rows if "exactly to zero" in row[0])
    assert zero_row[-2:] == ("no", "yes")
    figure = next(item for item in result.elements if item.label == "Figure 7.1.1" and item.kind == "figure")
    assert figure.regions[0].page == 33
    assert any("Decision Trees" in part for part in figure.section)
    assert any(item.kind == "figure" and not item.label for item in result.elements)
    assert any(
        item.kind == "formula" and item.original_formula and any(region.page == 13 for region in item.regions)
        for item in result.elements
    )
