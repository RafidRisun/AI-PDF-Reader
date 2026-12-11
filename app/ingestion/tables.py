import re
import unicodedata
from collections import Counter
from math import isfinite
from typing import TYPE_CHECKING

from .models import Element, TableEvidence

if TYPE_CHECKING:
    import pymupdf


Grid = tuple[tuple[str, ...], ...]
PUNCTUATION = str.maketrans({"−": "-", "“": '"', "”": '"', "’": "'"})


def _signature(text: str) -> str:
    return "".join(unicodedata.normalize("NFKC", text).translate(PUNCTUATION).split())


def _merge_continuations(rows: Grid) -> Grid:
    merged = []
    for row in rows:
        if not any(row):
            continue
        if merged and not row[0] and all(not cell or previous for cell, previous in zip(row, merged[-1], strict=True)):
            merged[-1] = tuple(" ".join(filter(None, pair)) for pair in zip(merged[-1], row, strict=True))
        else:
            merged.append(row)
    return tuple(merged)


def _read_geometry(item: Element, pdf: "pymupdf.Document | None", strategy: str) -> Grid:
    if pdf is None or len(item.regions) != 1:
        return ()
    import pymupdf

    region = item.regions[0]
    if not 1 <= region.page <= pdf.page_count or not all(isfinite(value) for value in region.bounds):
        return ()
    page = pdf[region.page - 1]
    # PyMuPDF table finding uses the unrotated coordinate space.
    box = pymupdf.Rect(region.bounds) * page.derotation_matrix
    if box.is_empty:
        return ()
    candidates = page.find_tables(clip=box, strategy=strategy).tables
    if len(candidates) != 1:
        return ()
    return tuple(tuple(" ".join((cell or "").split()) for cell in row) for row in candidates[0].extract())


def _matching_width(native: Grid, width: int) -> Grid:
    if not native:
        return ()
    occupied = [index for index, col in enumerate(zip(*native, strict=True)) if any(col)]
    if len(native[0]) == width:
        return native
    if len(occupied) != width:
        return ()
    return tuple(tuple(row[index] for index in occupied) for row in native)


def _repair_collapsed_body(raw: Grid, native: Grid) -> Grid:
    candidate = _merge_continuations(native)
    if len(candidate) <= len(raw):
        return ()

    headings_match = all(_signature(left) == _signature(right) for left, right in zip(raw[0], candidate[0], strict=True))
    native_columns = [_signature(" ".join(col)) for col in zip(*candidate[1:], strict=True)]
    if headings_match and native_columns == [_signature(cell) for cell in raw[1]]:
        return (raw[0], *candidate[1:])
    return ()


def _body_matches_geometry(body: Grid, native: Grid) -> bool:
    if not native or not body[0][0] or not any(native):
        return False
    heading = _signature(body[0][0])
    lines = iter(row for row in native if any(row))
    for line in lines:
        if line[0] and heading.startswith(_signature(line[0])):
            break
    else:
        return False

    for row in body:
        expected = tuple(_signature(cell) for cell in row)
        actual = ("",) * len(row)
        while actual != expected:
            if line is None:
                return False
            actual = tuple(prefix + _signature(cell) for prefix, cell in zip(actual, line, strict=True))
            if any(not expected_cell.startswith(cell) for expected_cell, cell in zip(expected, actual, strict=True)):
                return False
            line = next(lines, None)
    return line is None


def _word_counts(text: str) -> Counter:
    return Counter(re.findall(r"\w+|[^\w\s]", text, flags=re.UNICODE))


def _repair_split_header(raw: Grid, native: Grid, spare: int) -> Grid:
    reduced = tuple(row[:spare] + row[spare + 1:] for row in raw)
    if not native or any(len(row) != len(reduced[0]) for row in native):
        return ()

    rows = iter(native)
    header_lines = [next(rows)]
    for row in rows:
        if row[0]:
            break
        header_lines.append(row)
    header = tuple(" ".join(filter(None, column)) for column in zip(*header_lines, strict=True))

    # The geometry must place all spare words in exactly one neighboring heading.
    neighbors = [index for index in (spare - 1, spare) if 0 <= index < len(header)]
    matches = 0
    for neighbor in neighbors:
        expected = list(reduced[0])
        expected[neighbor] += " " + raw[0][spare]
        if all(_word_counts(left) == _word_counts(right) for left, right in zip(header, expected, strict=True)):
            matches += 1
    return (header, *reduced[1:]) if matches == 1 else ()


def _markdown(rows: Grid, header_rows: tuple[int, ...]) -> str:
    def line(cells):
        return "| " + " | ".join(" ".join(cell.split()).replace("\\", "\\\\").replace("|", "\\|") for cell in cells) + " |"

    header = tuple(" ".join(rows[index][col] for index in header_rows).strip() for col in range(len(rows[0])))
    body = (line(row) for index, row in enumerate(rows) if index not in header_rows)
    return "\n".join((line(header), line(("---",) * len(header)), *body))


def validate_table(item: Element, pdf: "pymupdf.Document | None") -> TableEvidence:
    raw = item.table_rows
    headers = item.header_rows
    unresolved = TableEvidence(raw, headers, "unresolved")
    width = len(raw[0]) if raw else 0
    if not width or any(len(row) != width for row in raw) or any(not 0 <= row < len(raw) for row in headers):
        return unresolved

    repaired = ()
    if headers == (0,) and len(raw) >= 2:
        spare = [index for index, title in enumerate(raw[0]) if title.strip() and not any(row[index].strip() for row in raw[1:])]
        if spare:
            native = _matching_width(_read_geometry(item, pdf, "lines"), width)
            if len(spare) == 1 and _body_matches_geometry(raw[1:], native):
                repaired = _repair_split_header(raw, _read_geometry(item, pdf, "text"), spare[0])
            if not repaired:
                return unresolved
        elif len(raw) == 2:
            native = _matching_width(_read_geometry(item, pdf, "lines"), width)
            repaired = _repair_collapsed_body(raw, native)
            if not repaired and not _body_matches_geometry(raw[1:], native):
                return unresolved

    rows = repaired or raw
    return TableEvidence(rows, headers, "repaired" if repaired else "unchanged", _markdown(rows, headers))
