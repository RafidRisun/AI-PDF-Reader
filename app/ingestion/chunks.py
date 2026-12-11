import json
import re
from collections.abc import Iterator
from hashlib import sha256

from langchain_core.documents import Document

from .models import Element, IngestionResult

PROSE_SIZE = 400
PROSE_OVERLAP = 50
_TOKEN = re.compile(r"\w+|[^\w\s]")
_EXAMPLE = re.compile(r"^(?:[\d.]+\s+)?(?:worked\s+)?example\b", re.IGNORECASE)
_STRUCTURED = {"table", "figure", "formula"}
_EXCLUDED = {"page_header", "page_footer"}
_HEADINGS = {"title", "section_header"}


def _prose_windows(text: str) -> Iterator[str]:
    tokens = list(_TOKEN.finditer(text))
    for start in range(0, len(tokens), PROSE_SIZE - PROSE_OVERLAP):
        stop = min(start + PROSE_SIZE, len(tokens))
        yield text[tokens[start].start():tokens[stop - 1].end()]
        if stop == len(tokens):
            break


def _structured_text(item: Element) -> str:
    if item.kind == "table":
        body = item.table.markdown if item.table and item.table.status != "unresolved" else None
    elif item.kind == "figure":
        body = "\n\n".join(part for part in (item.figure_text, item.figure_description) if part)
        if not (item.caption or body) and item.figure_text is not None:
            return item.label or f"Figure on page {item.regions[0].page}"
    else:
        if item.formula and item.formula.status != "unresolved":
            return (item.formula.selected or "").strip()
        return ""
    return "\n\n".join(part.strip() for part in (item.caption, body) if part and part.strip())


def _prose_by_page(item: Element, pages: tuple[int, ...]) -> list[tuple[str, tuple[int, ...]]]:
    fallback = [(item.text.strip(), pages)]
    if len(pages) == 1:
        return fallback
    spans = sorted((region.charspan, region.page) for region in item.regions if region.charspan is not None)
    previous_stop = 0
    pieces = []
    for (start, stop), page in spans:
        if not previous_stop <= start < stop <= len(item.text) or item.text[previous_stop:start].strip():
            return fallback
        text = item.text[start:stop].strip()
        if text:
            pieces.append((text, (page,)))
        previous_stop = stop
    if len(spans) != len(item.regions) or item.text[previous_stop:].strip():
        return fallback
    return pieces


def chunk_evidence(evidence: IngestionResult, document_id: str) -> list[Document]:
    """Convert the selected PDF's evidence into ordered chunks with citation metadata."""
    chunks: list[Document] = []
    prose: list[str] = []
    prose_source: tuple[tuple[str, ...], tuple[int, ...]] = ((), ())
    example_section: tuple[str, ...] | None = None
    example_parts: list[str] = []
    example_pages: dict[int, None] = {}
    example_items: list[tuple[str, Element, tuple[int, ...]]] = []
    linked_captions = {
        (region.page, " ".join(item.caption.split()))
        for item in evidence.elements if item.kind in {"table", "figure"} and item.caption
        for region in item.regions
    }

    def append(text: str, kind: str, section: tuple[str, ...], pages: tuple[int, ...],
               label: str = "", *, item: Element | None = None) -> None:
        metadata = {
            "document_id": document_id,
            "pdf_sha256": evidence.sha256,
            "section": section[-1] if section else "",
            "section_path": list(section),
            "page": pages[0],
            "pages": list(pages),
            "type": kind,
            "label": label,
        }
        if item is not None and kind == "figure" and item.figure_text is not None and len(item.regions) == 1:
            metadata["figure_bounds"] = list(item.regions[0].bounds)
        identity = json.dumps([len(chunks), metadata, text], sort_keys=True, ensure_ascii=False)
        chunks.append(Document(id=sha256(identity.encode("utf-8")).hexdigest(), page_content=text, metadata=metadata))

    def flush_prose() -> None:
        if prose:
            section, pages = prose_source
            for window in _prose_windows("\n\n".join(prose)):
                append(window, "text", section, pages)
        prose.clear()

    def flush_example() -> None:
        nonlocal example_section
        if example_section is not None:
            append("\n\n".join(example_parts), "text", example_section, tuple(example_pages))
            for text, item, pages in example_items:
                kind = item.kind if item.kind in _STRUCTURED else "text"
                append(text, kind, example_section, pages, item.label or "", item=item)
        example_section = None
        example_parts.clear()
        example_pages.clear()
        example_items.clear()

    for item in evidence.elements:
        if item.kind in _EXCLUDED:
            continue
        pages = tuple(dict.fromkeys(region.page for region in item.regions))
        if not pages or any(not 1 <= page <= evidence.page_count for page in pages):
            continue
        structured = item.kind in _STRUCTURED
        text = _structured_text(item) if structured else item.text.strip()
        if not text or (item.kind == "caption" and all((page, " ".join(text.split())) in linked_captions for page in pages)):
            continue
        example_marker = not structured and bool(_EXAMPLE.match(text))
        if example_section is not None and (
            item.section != example_section or item.kind in _HEADINGS or example_marker
        ):
            flush_example()
        if example_section is None and (example_marker or any(_EXAMPLE.match(heading) for heading in item.section)):
            flush_prose()
            example_section = item.section
        if example_section is not None:
            example_parts.append(text)
            example_pages.update(dict.fromkeys(pages))
            if structured or item.kind == "caption":
                example_items.append((text, item, pages))
            continue
        if structured or item.kind == "caption":
            flush_prose()
            append(text, item.kind if structured else "text", item.section, pages, item.label or "", item=item)
            continue
        for part, part_pages in _prose_by_page(item, pages):
            source = item.section, part_pages
            if source != prose_source or item.kind in _HEADINGS:
                flush_prose()
                prose_source = source
            prose.append(part)

    flush_prose()
    flush_example()
    return chunks
