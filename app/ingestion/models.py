from dataclasses import dataclass
from typing import Literal


@dataclass(frozen=True, slots=True)
class Region:
    """A physical page (1-based) and a left, top, right, bottom box in PDF points."""

    page: int
    bounds: tuple[float, float, float, float]


@dataclass(frozen=True, slots=True)
class TableEvidence:
    rows: tuple[tuple[str, ...], ...]
    header_rows: tuple[int, ...]
    status: Literal["unchanged", "repaired", "unresolved"]
    markdown: str | None = None


@dataclass(frozen=True, slots=True)
class FormulaEvidence:
    native: str
    enriched: str | None
    status: Literal["native", "enriched", "geometry", "unresolved"]
    selected: str | None = None


@dataclass(frozen=True, slots=True)
class Element:
    kind: str
    section: tuple[str, ...]
    regions: tuple[Region, ...]
    text: str = ""
    label: str | None = None
    caption: str | None = None
    table_rows: tuple[tuple[str, ...], ...] = ()
    header_rows: tuple[int, ...] = ()
    original_formula: str | None = None
    enriched_formula: str | None = None
    table: TableEvidence | None = None
    figure_description: str | None = None
    formula: FormulaEvidence | None = None


@dataclass(frozen=True, slots=True)
class PageCoverage:
    number: int
    processed: bool
    has_text: bool
    full_page_ocr: bool


@dataclass(frozen=True, slots=True)
class IngestionIssue:
    code: str
    page: int | None = None
    detail: str | None = None


@dataclass(frozen=True, slots=True)
class IngestionResult:
    sha256: str
    page_count: int
    status: Literal["success", "partial"]
    pages: tuple[PageCoverage, ...]
    elements: tuple[Element, ...]
    issues: tuple[IngestionIssue, ...]
