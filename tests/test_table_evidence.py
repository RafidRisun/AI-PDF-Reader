import pytest

from app.ingestion.models import Element, Region
from app.ingestion.tables import validate_table


def test_rebuilds_collapsed_rows_when_geometry_and_column_text_agree():
    pymupdf = pytest.importorskip("pymupdf")
    with pymupdf.open() as pdf:
        page = pdf.new_page(width=300, height=250)
        page.draw_rect((30, 30, 260, 150))
        page.draw_line((150, 30), (150, 150))
        for index, (name, weight) in enumerate((('Item', 'Weight'), ('Birch', '16'), ('Cedar', '27'))):
            if index:
                page.draw_line((30, 30 + index * 40), (260, 30 + index * 40))
            page.insert_text((40, 55 + index * 40), name)
            page.insert_text((155, 55 + index * 40), weight)
        raw = Element(kind="table", section=(), regions=(Region(1, (28, 28, 263, 153)),),
                      table_rows=(("Item", "Weight"), ("Birch Cedar", "16 27")), header_rows=(0,))

        table = validate_table(raw, pdf)

    assert table.status == "repaired"
    assert table.rows == (("Item", "Weight"), ("Birch", "16"), ("Cedar", "27"))
    assert "| Birch | 16 |" in table.markdown
    assert raw.table_rows[-1] == ("Birch Cedar", "16 27")


def test_unverifiable_header_split_has_no_markdown():
    raw = Element(kind="table", section=(), regions=(), header_rows=(0,),
                  table_rows=(("Item", "Price", "per unit"), ("Birch", "17", ""), ("Cedar", "20", "")))

    table = validate_table(raw, None)

    assert table.status == "unresolved"
    assert table.markdown is None
    assert table.rows == raw.table_rows


def test_unverifiable_single_body_row_has_no_markdown():
    raw = Element("table", (), (), table_rows=(("Item", "Weight"), ("Birch Cedar", "16 27")), header_rows=(0,))

    assert validate_table(raw, None).status == "unresolved"


def test_header_repair_cannot_publish_conflicting_body(monkeypatch):
    from app.ingestion import tables

    raw = Element("table", (), (), table_rows=(("Item", "Price", "USD"), ("Birch", "17", ""), ("Cedar", "20", "")),
                  header_rows=(0,))
    native = (("Item", "Price", "USD"), ("Birch", "99", ""), ("Cedar", "20", ""))
    monkeypatch.setattr(tables, "_read_geometry", lambda item, pdf, strategy:
                        native if strategy == "lines" else (("Item", "Price USD"), ("Birch", "99"), ("Cedar", "20")))

    assert validate_table(raw, None).status == "unresolved"
