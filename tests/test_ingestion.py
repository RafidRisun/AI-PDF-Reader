import hashlib

import pytest

from app.ingestion import PdfExtractionError, PdfInputError, ingest_pdf

pymupdf = pytest.importorskip("pymupdf")
docling_types = pytest.importorskip("docling_core.types.doc")


def make_pdf(path, *page_texts):
    with pymupdf.open() as pdf:
        for text in page_texts:
            pdf.new_page().insert_text((72, 72), text)
        pdf.save(path)
    return path


def test_missing_and_invalid_pdf_are_rejected(tmp_path):
    path = tmp_path / "input.pdf"
    with pytest.raises(PdfInputError, match="read"):
        ingest_pdf(path)

    path.write_bytes(b"This is not a PDF.")
    with pytest.raises(PdfInputError, match="valid PDF"):
        ingest_pdf(path)


def test_password_protected_pdf_is_rejected(tmp_path):
    path = tmp_path / "locked.pdf"
    with pymupdf.open() as pdf:
        pdf.new_page()
        pdf.save(path, encryption=pymupdf.PDF_ENCRYPT_AES_256, owner_pw="owner", user_pw="reader")

    with pytest.raises(PdfInputError, match="encrypted"):
        ingest_pdf(path)


def test_preserves_sections_table_grid_labels_and_physical_pages(tmp_path, monkeypatch):
    from app.ingestion import pdf as parser

    path = make_pdf(tmp_path / "with spaces.pdf", "Born digital first page", "Born digital second page")
    doc = docling_types.DoclingDocument(name="fixture")
    for page in (1, 2):
        doc.add_page(page_no=page, size=docling_types.Size(width=600, height=800))

    box = docling_types.BoundingBox(l=20, t=760, r=150, b=720, coord_origin="BOTTOMLEFT")
    first = docling_types.ProvenanceItem(page_no=1, bbox=box, charspan=(0, 5))
    second = docling_types.ProvenanceItem(page_no=2, bbox=box, charspan=(0, 5))
    doc.add_heading(text="Results", level=1, prov=first)
    doc.add_heading(text="Trial run", level=2, prov=second)
    doc.add_text(label="text", text="Measurements for the trial.", prov=second)
    caption = doc.add_text(label="caption", text="Table 1. Recorded totals", prov=second)
    table = docling_types.TableData(
        num_rows=2,
        num_cols=1,
        table_cells=[
            docling_types.TableCell(
                text=text, row_span=1, col_span=1,
                start_row_offset_idx=row, end_row_offset_idx=row + 1,
                start_col_offset_idx=0, end_col_offset_idx=1, column_header=row == 0,
            )
            for row, text in enumerate(("Total", "17"))
        ],
    )
    doc.add_table(data=table, caption=caption, prov=second)
    doc.add_picture(prov=second)
    monkeypatch.setattr(parser, "_convert", lambda *args, **kwargs: ("success", doc))

    result = ingest_pdf(path)

    assert result.sha256 == hashlib.sha256(path.read_bytes()).hexdigest()
    assert result.page_count == 2
    assert [page.number for page in result.pages] == [1, 2]
    assert not result.issues
    assert any(item.kind == "caption" and item.regions[0].page == 2 for item in result.elements)
    table_item = next(item for item in result.elements if item.kind == "table")
    assert table_item.section == ("Results", "Trial run")
    assert table_item.label == "Table 1"
    assert table_item.caption == "Table 1. Recorded totals"
    assert table_item.table_rows == (("Total",), ("17",))
    assert table_item.header_rows == (0,)
    assert table_item.regions[0].page == 2
    assert table_item.regions[0].bounds == (20, 40, 150, 80)
    picture = next(item for item in result.elements if item.kind == "figure")
    assert picture.regions[0].page == 2
    assert picture.label is None


def test_figure_before_next_heading_keeps_its_physical_section(tmp_path, monkeypatch):
    from app.ingestion import pdf as parser

    path = make_pdf(tmp_path / "layout.pdf", "Born digital page with a figure")
    doc = docling_types.DoclingDocument(name="figure ordering")
    doc.add_page(page_no=1, size=docling_types.Size(width=600, height=800))

    def region(top, bottom):
        return docling_types.ProvenanceItem(
            page_no=1, charspan=(0, 1), bbox=docling_types.BoundingBox(
                l=20, t=top, r=180, b=bottom, coord_origin="TOPLEFT",
            ),
        )

    doc.add_heading(text="First section", level=1, prov=region(20, 40))
    doc.add_heading(text="Next section", level=1, prov=region(300, 320))
    caption = doc.add_text(label="caption", text="Figure 1. Results", prov=region(240, 260))
    doc.add_picture(prov=region(70, 230), caption=caption)
    monkeypatch.setattr(parser, "_convert", lambda *args, **kwargs: ("success", doc))

    result = ingest_pdf(path)
    figure = next(item for item in result.elements if item.kind == "figure")
    assert figure.section == ("First section",)


def test_numbered_figure_can_float_onto_the_next_sections_page(tmp_path, monkeypatch):
    from app.ingestion import pdf as parser

    path = make_pdf(tmp_path / "float.pdf", "First section and next heading", "Figure on its own physical page")
    doc = docling_types.DoclingDocument(name="cross-page figure")
    for page in (1, 2):
        doc.add_page(page_no=page, size=docling_types.Size(width=600, height=800))
    box = docling_types.BoundingBox(l=20, t=40, r=200, b=100, coord_origin="TOPLEFT")
    first, second = (docling_types.ProvenanceItem(page_no=page, bbox=box, charspan=(0, 30)) for page in (1, 2))
    doc.add_heading(text="2.1 Results", level=1, prov=first)
    doc.add_heading(text="2.2 Discussion", level=1, prov=first)
    caption = doc.add_text(label="caption", text="Figure 2.1.1. Results", prov=second)
    doc.add_picture(prov=second, caption=caption)
    monkeypatch.setattr(parser, "_convert", lambda *args, **kwargs: ("success", doc))

    figure = next(item for item in ingest_pdf(path).elements if item.kind == "figure")
    assert figure.section == ("2.1 Results",)
    assert figure.regions[0].page == 2


def test_sparse_pages_are_routed_to_ocr_and_coverage_is_reported(tmp_path, monkeypatch):
    from app.ingestion import pdf as parser

    path = make_pdf(tmp_path / "some sparse.pdf", "Native page with text", "", "", "Last native page text")
    calls = []

    def convert(payload, name, page_range, full_page_ocr, **kwargs):
        calls.append((page_range, full_page_ocr))
        doc = docling_types.DoclingDocument(name=name)
        if page_range == (4, 4):
            return "partial_success", doc
        for page in range(page_range[0], page_range[1] + 1):
            doc.add_page(page_no=page, size=docling_types.Size(width=600, height=800))
        return "success", doc

    monkeypatch.setattr(parser, "_convert", convert)

    result = ingest_pdf(path)

    assert calls == [((1, 1), False), ((2, 3), True), ((4, 4), False)]
    assert [page.full_page_ocr for page in result.pages] == [False, True, True, False]
    assert [page.processed for page in result.pages] == [True, True, True, False]
    assert result.status == "partial"
    assert {(issue.code, issue.page) for issue in result.issues} >= {
        ("no_text", 2), ("no_text", 3), ("not_processed", 4), ("partial_conversion", None),
    }


def test_failed_conversion_is_an_operational_error(tmp_path, monkeypatch):
    from app.ingestion import pdf as parser

    path = make_pdf(tmp_path / "input.pdf", "Native page with text")
    monkeypatch.setattr(parser, "_convert", lambda *args, **kwargs: ("failure", None))

    with pytest.raises(PdfExtractionError, match="conversion failed"):
        ingest_pdf(path)


def test_linked_caption_only_counts_as_text_on_its_own_page(tmp_path, monkeypatch):
    from app.ingestion import pdf as parser

    path = make_pdf(tmp_path / "caption.pdf", "some native cover text", "some native caption text")
    doc = docling_types.DoclingDocument(name="fixture")
    for page in (1, 2):
        doc.add_page(page_no=page, size=docling_types.Size(width=600, height=800))
    box = docling_types.BoundingBox(l=20, t=40, r=150, b=80)
    caption = doc.add_text(
        label="caption", text="Figure 1. A diagram on the preceding page",
        prov=docling_types.ProvenanceItem(page_no=2, bbox=box, charspan=(0, 41)),
    )
    doc.add_picture(caption=caption, prov=docling_types.ProvenanceItem(page_no=1, bbox=box, charspan=(0, 0)))
    monkeypatch.setattr(parser, "_convert", lambda *args, **kwargs: ("success", doc))

    result = ingest_pdf(path)

    assert [page.has_text for page in result.pages] == [False, True]
    assert {(issue.code, issue.page) for issue in result.issues} == {("no_text", 1)}


def test_entirely_unreadable_pdf_reports_partial_coverage(tmp_path, monkeypatch):
    from app.ingestion import pdf as parser

    path = make_pdf(tmp_path / "empty.pdf", "")
    doc = docling_types.DoclingDocument(name="fixture")
    doc.add_page(page_no=1, size=docling_types.Size(width=600, height=800))
    monkeypatch.setattr(parser, "_convert", lambda *args, **kwargs: ("success", doc))

    result = ingest_pdf(path)

    assert result.status == "partial"
    assert result.pages[0].full_page_ocr is True
    assert result.issues[0].code == "no_text"


def test_native_page_load_failure_preserves_physical_slot_for_ocr(tmp_path, monkeypatch):
    from app.ingestion import pdf as parser

    path = make_pdf(tmp_path / "damaged page.pdf", "first page native text", "second page native text")
    load_page = pymupdf.Document.load_page

    def load_one_damaged_page(document, index):
        if index == 1:
            raise RuntimeError("damaged page tree")
        return load_page(document, index)

    monkeypatch.setattr(pymupdf.Document, "load_page", load_one_damaged_page)

    def convert(payload, name, page_range, full_page_ocr, **kwargs):
        doc = docling_types.DoclingDocument(name=name)
        doc.add_page(page_no=page_range[0], size=docling_types.Size(width=600, height=800))
        return "success", doc

    monkeypatch.setattr(parser, "_convert", convert)

    result = ingest_pdf(path)

    assert result.page_count == 2
    assert [page.full_page_ocr for page in result.pages] == [False, True]
