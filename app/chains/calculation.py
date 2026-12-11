import ast
import operator
import re
import unicodedata
from collections.abc import Mapping
from decimal import Decimal, DecimalException, localcontext
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, WithJsonSchema

_NAME = r"[a-z_][a-z_0-9]*"
_NUMBER = r"[+-]?(?:[0-9]+(?:\.[0-9]+)?|\.[0-9]+)"
_UNIT = r"[a-z][a-z0-9 +/^-]*"
_QUANTITY = re.compile(rf"(?P<number>{_NUMBER})(?:\s*(?P<unit>{_UNIT}))?")
_EQUATION = re.compile(rf"(?P<target>{_NAME})(?:\s*\(in (?P<unit>{_UNIT})\))?\s*=\s*(?P<rhs>[\w .+*/()-]+)")
_AFFINE = re.compile(
    rf"(?:a model for|the model predicts) (?P<target>[a-z][a-z0-9 -]*) \(in (?P<unit>{_UNIT})\)[^.]*\."
    rf" (?:it|the model) (?:learns|uses|has) an intercept of (?P<intercept>{_NUMBER})(?P<weights>.+)\."
)
_WEIGHT = re.compile(
    rf", (?:and )?a (?:weight|coefficient) of (?P<value>{_NUMBER}) on "
    rf"(?P<feature>[a-z][a-z0-9 ]*) in (?P<unit>{_UNIT})(?=,|$)"
)
_UNIT_ALIASES = {
    "m2": "m²", "m 2": "m²", "m^2": "m²",
    "square metres": "m²", "square metre": "m²", "square meters": "m²", "square meter": "m²",
    "year": "years", "thousands of dollars": "thousand dollars",
}
_MAGNITUDE_LIMIT = Decimal("1e18")
_OPERATIONS = {ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul, ast.Div: operator.truediv}
_NUMBER_START = r"(?<![\w.+-])(?<!\d,)"
_QUANTITY_END = r"(?![\w-]|[.,]\d|\s*(?:[/^]\s*\w|per\b))"
_STRING_SCHEMA = WithJsonSchema({"type": "string"})


class UnsupportedCalculation(ValueError):
    """The cited formula or quantities cannot be verified or evaluated."""


class CalculationInput(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")

    name: Annotated[str, Field(max_length=64, pattern=rf"^{_NAME}$"), _STRING_SCHEMA]
    quantity: Annotated[str, Field(min_length=1, max_length=80), _STRING_SCHEMA]
    source_id: str | None


class CalculationPlan(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")

    formula_id: str
    formula_quote: Annotated[str, Field(min_length=1, max_length=1000), _STRING_SCHEMA]
    inputs: Annotated[list[CalculationInput], Field(max_length=12)]

    def cited_ids(self) -> list[str]:
        return [self.formula_id, *(item.source_id for item in self.inputs if item.source_id is not None)]


def _normalize(text: str) -> str:
    return " ".join(unicodedata.normalize("NFKC", text).replace("−", "-").casefold().split())


def _unit(text: str | None) -> str:
    unit = (text or "").strip()
    return _UNIT_ALIASES.get(unit, unit)


def _bounded(value: Decimal) -> Decimal:
    if not value.is_finite() or abs(value) > _MAGNITUDE_LIMIT:
        raise UnsupportedCalculation("The value exceeds the calculation limit.")
    return value


def _decimal(text: str) -> Decimal:
    if len(text) > 32 or not re.fullmatch(_NUMBER, text):
        raise UnsupportedCalculation("The number uses unsupported syntax.")
    return _bounded(Decimal(text))


def _format_number(value: Decimal) -> str:
    if not value:
        return "0"
    if value.adjusted() < -12:
        return f"{value.normalize():E}"
    result = format(value, "f")
    return result.rstrip("0").rstrip(".") if "." in result else result


def _find_formula(quote: str, evidence: str) -> tuple[str, str, str, dict[str, str]]:
    quote = _normalize(quote)
    equation = _EQUATION.fullmatch(quote)
    if equation and any(_normalize(line) == quote for line in evidence.splitlines()):
        return equation["target"], equation["rhs"].strip(), _unit(equation["unit"]), {}

    affine = _AFFINE.fullmatch(quote)
    if not affine or quote not in _normalize(evidence):
        raise UnsupportedCalculation("The cited passage is not a supported complete formula.")

    expression = _format_number(_decimal(affine["intercept"]))
    units = {}
    weights = affine["weights"]
    end = 0
    for weight in _WEIGHT.finditer(weights):
        name = weight["feature"].replace(" ", "_")
        if weight.start() != end or name in units:
            raise UnsupportedCalculation("The formula has an ambiguous coefficient.")
        end = weight.end()
        units[name] = _unit(weight["unit"])
        number = _decimal(weight["value"])
        sign = "-" if number < 0 else "+"
        expression += f" {sign} {_format_number(abs(number))} * {name}"
    if not units or end != len(weights):
        raise UnsupportedCalculation("The formula has an unsupported coefficient.")
    return affine["target"], expression, _unit(affine["unit"]), units


def _stated_values(text: str, name: str, unit: str, *, require_name: bool) -> set[Decimal]:
    text = _normalize(text)
    if unit:
        aliases = {_normalize(unit), *(alias for alias, canonical in _UNIT_ALIASES.items() if canonical == unit)}
        unit_pattern = "|".join(re.escape(alias) for alias in sorted(aliases, key=len, reverse=True))
        unit_suffix = rf"\s*(?:{unit_pattern})"
    else:
        unit_suffix = r"(?=\s*(?:[,.;?!)]|and\b|or\b|$))"
    quantity = rf"(?P<number>{_NUMBER}){unit_suffix}{_QUANTITY_END}"
    name_pattern = rf"\b(?:{re.escape(name)}|{re.escape(name.replace('_', ' '))})(?:\s*(?:=|:)\s*|\s+is\s+|\s+)"
    matches = list(re.finditer(name_pattern + quantity, text))
    if not matches and not require_name:
        matches = list(re.finditer(_NUMBER_START + quantity, text))
    return {_decimal(match["number"]) for match in matches}


def _input_value(
    item: CalculationInput, question: str, evidence: Mapping[str, str], input_units: Mapping[str, str],
) -> Decimal:
    quantity = _normalize(item.quantity)
    unit = input_units.get(item.name, "")
    match = _QUANTITY.fullmatch(quantity)
    if not match or _unit(match["unit"]) != unit:
        raise UnsupportedCalculation("The input unit does not match the formula.")

    value = _decimal(match["number"])
    require_name = not unit or list(input_units.values()).count(unit) > 1
    question_values = _stated_values(question, item.name, unit, require_name=require_name)
    if item.source_id is None:
        source_values = question_values
    else:
        source_values = _stated_values(evidence[item.source_id], item.name, unit, require_name=require_name)
    if source_values != {value} or (question_values and question_values != {value}):
        raise UnsupportedCalculation("The input value is not grounded unambiguously in its source.")
    return value


def _evaluate(node: ast.AST, expression: str, values: Mapping[str, Decimal]) -> Decimal:
    if isinstance(node, ast.Constant) and type(node.value) in (int, float):
        return _decimal(ast.get_source_segment(expression, node) or "")
    if isinstance(node, ast.Name) and node.id in values:
        return values[node.id]
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.UAdd, ast.USub)):
        operand = _evaluate(node.operand, expression, values)
        return -operand if isinstance(node.op, ast.USub) else operand
    if isinstance(node, ast.BinOp):
        operation = _OPERATIONS.get(type(node.op))
        if operation or isinstance(node.op, ast.Pow):
            left = _evaluate(node.left, expression, values)
            right = _evaluate(node.right, expression, values)
            if operation:
                return _bounded(operation(left, right))
            if right == right.to_integral_value() and abs(right) <= 8:
                return _bounded(left ** int(right))
    raise UnsupportedCalculation("The expression uses unsupported arithmetic.")


def _display(expression: str) -> str:
    return expression.replace("**", "^").replace("*", "×").replace("/", "÷").replace("-", "−")


def calculate(plan: CalculationPlan, question: str, evidence: Mapping[str, str]) -> str:
    """Evaluate a cited formula and render the result from the checked operands."""
    try:
        with localcontext() as context:
            context.prec = 28
            target, expression, result_unit, input_units = _find_formula(
                plan.formula_quote, evidence[plan.formula_id],
            )
            if len(expression) > 256:
                raise UnsupportedCalculation("The expression is too long.")
            tree = ast.parse(expression, mode="eval")
            nodes = list(ast.walk(tree))
            names = {node.id for node in nodes if isinstance(node, ast.Name)}
            if len(nodes) > 64 or len(names) != len(plan.inputs) or names != {item.name for item in plan.inputs}:
                raise UnsupportedCalculation("The supplied inputs do not match the formula.")
            values = {item.name: _input_value(item, question, evidence, input_units) for item in plan.inputs}
            result = _evaluate(tree.body, expression, values)
    except (DecimalException, SyntaxError):
        raise UnsupportedCalculation("The expression could not be evaluated.") from None

    def substitution(match: re.Match[str]) -> str:
        number = _format_number(values[match[0]])
        return f"({number})" if number.startswith("-") else number

    numeric_expression = re.sub(rf"\b{_NAME}\b", substitution, expression)
    bindings = ", ".join(f"{name} = {_format_number(value)} {input_units.get(name, '')}".rstrip()
                         for name, value in values.items())
    if bindings:
        bindings = f" ({bindings})"
    return (
        f"Formula: {target} = {_display(expression)}\n"
        f"Substitution: {_display(numeric_expression)}{bindings}\n"
        f"Result: {_format_number(result)} {result_unit}".rstrip()
    )
