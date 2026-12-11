import re
from collections.abc import Iterable
from hashlib import sha256
from math import isfinite
from pathlib import Path

from langchain_core.documents import Document

from app.ingestion.figures import PDF_RENDER_LOCK, crop_figure
from app.ingestion.models import Region

_NUMBERED_FIGURE = re.compile(
    r"\b(?:fig(?:ure)?\.?|diagram|chart|plot)\s+((?:[a-z]+[.-])?[a-z]*\d+(?:[.-]\d+)*[a-z]?)\b",
    re.IGNORECASE,
)
_VISUAL_QUESTION = re.compile(
    r"\b(?:in|on|from|according to|using|shown by)\s+(?:(?:the|this|that)\s+)?"
    r"(?:figure|diagram|chart|plot|graph|flowchart)\b|\b(?:which|what)\b.*\b(?:arrow|branch|axis|axes)\b|"
    r"\b(?:figure|diagram|chart|plot|graph|flowchart|tree)\b.*\b(?:show|shows|depict|depicts)\b|"
    r"\b(?:predict|predicts|reject|approve|classify)\b.*\b(?:tree|diagram)\b|"
    r"\b(?:tree|diagram)\b.*\b(?:predict|predicts|reject|approve|classify)\b",
    re.IGNORECASE,
)
_METADATA_QUESTION = re.compile(r"\b(?:caption|figure title|(?:what|which) page)\b", re.IGNORECASE)
_PAGE_REFERENCE = re.compile(r"\bpage\s+(\d+)\b", re.IGNORECASE)
_ANCHOR = re.compile(r"\b[a-z0-9]{3,}\b")
_GENERIC_WORDS = {
    "the", "this", "that", "with", "from", "according", "using", "shown", "show", "shows", "does", "what", "which",
    "page", "figure", "diagram", "chart", "plot", "graph", "flowchart", "branch", "arrow", "axis", "axes",
}


def select_figure(question: str, chunks: Iterable[Document]) -> Document | None:
    if _METADATA_QUESTION.search(question):
        return None
    reference = _NUMBERED_FIGURE.search(question)
    if reference is None and not _VISUAL_QUESTION.search(question):
        return None
    page = _PAGE_REFERENCE.search(question)
    terms = set(_ANCHOR.findall(question.casefold())) - _GENERIC_WORDS
    for chunk in chunks:
        if chunk.metadata["type"] != "figure" or "figure_bounds" not in chunk.metadata:
            continue
        if page and chunk.metadata["page"] != int(page[1]):
            continue
        if reference:
            label = _NUMBERED_FIGURE.search(chunk.metadata["label"])
            if label and label[1].casefold() == reference[1].casefold():
                return chunk
        else:
            figure_terms = set(_ANCHOR.findall(
                f'{chunk.metadata["section"]} {chunk.page_content}'.casefold(),
            ))
            if page or terms & figure_terms:
                return chunk
    return None


def render_figure(path: Path, chunk: Document) -> bytes:
    import pymupdf

    bounds = chunk.metadata["figure_bounds"]
    if (not isinstance(bounds, list) or len(bounds) != 4
            or any(type(value) not in (int, float) or not isfinite(value) for value in bounds)):
        raise ValueError("Invalid figure bounds in the selected index.")
    payload = path.read_bytes()
    if sha256(payload).hexdigest() != chunk.metadata["pdf_sha256"]:
        raise ValueError("The source PDF does not match the selected index.")
    with PDF_RENDER_LOCK, pymupdf.open(stream=payload, filetype="pdf") as pdf:
        return crop_figure(pdf, Region(chunk.metadata["page"], tuple(bounds)), max_dimension=1600)
