import re
from math import isfinite
from typing import TYPE_CHECKING

from .models import Element, FormulaEvidence

if TYPE_CHECKING:
    import pymupdf


LATEX_COMMANDS = {
    "frac": "", "dfrac": "", "tfrac": "", "left": "", "right": "", "text": "", "mathrm": "",
    "operatorname": "", "times": "×", "cdot": "×", "mid": "|", "vert": "|",
    "alpha": "α", "beta": "β", "theta": "θ", "sigma": "σ", "mu": "μ", "pi": "π",
}
COMMAND = re.compile(r"\\([A-Za-z]+|.)")
TOKENS = re.compile(r"[^\W\d_]+|\d+(?:\.\d+)?|[^\s{}^_]", re.UNICODE)
GROUP = r"\{((?:[^{}]|\{[^{}]*\})*)\}"
FRACTION = re.compile(r"\\(?:dfrac|tfrac|frac)\s*" + GROUP + r"\s*" + GROUP)


def _expression(text: str, label: str | None) -> str:
    text = text.strip()
    if label:
        for suffix in (f"({label})", rf"\tag{{{label}}}"):
            text = text.removesuffix(suffix).rstrip()
    return text.rstrip(".").strip()


def _atoms(text: str) -> list[str]:
    mapped = COMMAND.sub(lambda match: LATEX_COMMANDS.get(match[1], match[0]), text)
    return TOKENS.findall(mapped.replace("−", "-").replace("·", "×"))


def _balanced(text: str) -> bool:
    opens = []
    pairs = {"}": "{", ")": "(", "]": "["}
    for symbol in text:
        if symbol in pairs.values():
            opens.append(symbol)
        elif symbol in pairs and (not opens or opens.pop() != pairs[symbol]):
            return False
    return not opens


def select_formula(
    native: str,
    enriched: str | None,
    *,
    label: str | None = None,
    needs_layout: bool = False,
    fraction: tuple[str, str] | None = None,
    scripts: tuple[str, ...] = (),
) -> FormulaEvidence:
    source = _expression(native, label)
    unresolved = FormulaEvidence(native, enriched, "unresolved")
    if not (needs_layout or fraction or scripts):
        operators = "=≈+-−×*/"
        if source and source[-1] not in operators and _balanced(source) and any(symbol in source for symbol in operators):
            return FormulaEvidence(native, enriched, "native", native)
        return unresolved

    if not enriched or not (fraction or scripts) or not source:
        return unresolved
    candidate = _expression(enriched, label)
    if not _balanced(candidate) or any(command not in LATEX_COMMANDS for command in COMMAND.findall(candidate)):
        return unresolved
    if _atoms(candidate) != _atoms(source):
        return unresolved

    fractions = FRACTION.findall(candidate)
    if fraction and (len(fractions) != 1 or [_atoms(part) for part in fractions[0]] != [_atoms(part) for part in fraction]):
        return unresolved
    exponents = re.findall(r"\^\s*\{([^{}]+)\}", candidate)
    if not fraction and any(command in {"frac", "dfrac", "tfrac"} for command in COMMAND.findall(candidate)):
        return unresolved
    if "_" in candidate or candidate.count("^") != len(exponents) or [_atoms(exp) for exp in exponents] != [_atoms(exp) for exp in scripts]:
        return unresolved
    return FormulaEvidence(native, enriched, "enriched", enriched)


def validate_formula(item: Element, pdf: "pymupdf.Document") -> FormulaEvidence:
    import pymupdf

    native = item.original_formula or ""
    unresolved = FormulaEvidence(native, item.enriched_formula, "unresolved")
    if len(item.regions) != 1:
        return unresolved
    region = item.regions[0]
    if not 1 <= region.page <= pdf.page_count or not all(isfinite(value) for value in region.bounds):
        return unresolved

    page = pdf[region.page - 1]
    box = pymupdf.Rect(region.bounds) * page.derotation_matrix
    words = page.get_text("words", clip=box + (-1, -2, 1, 2))
    if not words:
        return unresolved

    # A fraction bar must separate visible words above and below within its width.
    fractions = []
    fraction_bar = None
    for drawing in page.get_drawings():
        bar = drawing["rect"]
        if drawing["type"] != "s" or bar.width < 8 or bar.height > 0.5 or not box.contains(bar):
            continue
        within = [word for word in words if bar.x0 - 1 <= word[0] and word[2] <= bar.x1 + 1]
        above = [word[4] for word in within if (word[1] + word[3]) / 2 < bar.y0 - 1]
        below = [word[4] for word in within if (word[1] + word[3]) / 2 > bar.y0 + 1]
        if above and below:
            fractions.append((" ".join(above), " ".join(below)))
            fraction_bar = bar
    if len(fractions) > 1:
        return unresolved

    spans = [span for block in page.get_text("rawdict", clip=box + (-1, -2, 1, 2))["blocks"]
             for line in block.get("lines", ()) for span in line["spans"]]
    baseline_sizes = [span["size"] for span in spans if any(char["c"].isalnum() for char in span["chars"])]
    sizes = max(baseline_sizes, default=0)
    scripts = []
    base = None
    smaller = ""
    for span in spans:
        for char in span["chars"]:
            if not char["c"].strip():
                continue
            if span["size"] < 0.85 * sizes:
                x, y = char["origin"]
                if not base or base["origin"][1] - y < 1 or not 0 <= x - base["origin"][0] <= 2 * sizes:
                    return unresolved
                smaller += char["c"]
                continue
            if smaller:
                scripts.append(smaller)
                smaller = ""
            base = char
    if smaller:
        scripts.append(smaller)
    centers = [(word[1] + word[3]) / 2 for word in words]
    selection = select_formula(
        native, item.enriched_formula, label=item.label,
        needs_layout=max(centers) - min(centers) > 4,
        fraction=fractions[0] if fractions else None,
        scripts=tuple(scripts),
    )
    if selection.status != "unresolved" or scripts or fraction_bar is None:
        return selection

    # Rebuild a simple fraction only when all native tokens account for the layout.
    left = " ".join(word[4] for word in words if word[2] < fraction_bar.x0 - 1).strip()
    right = " ".join(word[4] for word in words if word[0] > fraction_bar.x1 + 1)
    numerator, denominator = fractions[0]
    flattened = _expression(f"{left} {numerator} {denominator} {right}", item.label)
    if left.endswith("=") and not _expression(right, item.label) and _atoms(flattened) == _atoms(_expression(native, item.label)):
        selected = f"{left} ({numerator}) / ({denominator})"
        return FormulaEvidence(native, item.enriched_formula, "geometry", selected)
    return selection
