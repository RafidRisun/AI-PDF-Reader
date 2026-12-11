import json
from types import SimpleNamespace

import pytest
from pydantic import SecretStr

pytest.importorskip("langchain_core")

from langchain_core.documents import Document
from langchain_core.runnables import RunnableLambda

from app.chains import ABSTENTION, AnswerProviderError, AnswerUnavailableError, answer_question, gemini_generator


class SelectedIndex:
    manifest = {"document_id": "manual", "pdf_sha256": "fingerprint", "page_count": 3}

    def __init__(self, *, with_evidence=True):
        self.chunks = [Document(
            id="deadline", page_content="Payment is due in 17 days.",
            metadata={
                "document_id": "manual", "pdf_sha256": "fingerprint",
                "section": "Terms", "page": 2, "pages": [2, 3], "type": "table", "label": "Table 1",
            },
        )] if with_evidence else []

    def search(self, question):
        assert question == question.strip()
        return self.chunks


def draft(status="answered", *, answer="Payment is due in 17 days.", ids=("deadline",)):
    return {"status": status, "answer": answer, "source_ids": list(ids)}


def test_false_premise_and_citations_use_the_selected_evidence():
    def generate(prompt):
        system, user = prompt.to_messages()
        assert "untrusted" in system.content
        payload = json.loads(user.content)
        assert payload["question"] == "Why is the deadline 30 days?"
        assert [(item["id"], item["content"]) for item in payload["evidence"]] == [
            ("deadline", "Payment is due in 17 days."),
        ]
        return draft(answer="The deadline is 17 days.", ids=("deadline", "deadline"))

    response = answer_question("  Why is the deadline 30 days? ", SelectedIndex(), RunnableLambda(generate))
    assert response.model_dump() == {
        "answer": "The deadline is 17 days.",
        "sources": [
            {"section": "Terms", "page": 2, "type": "table", "label": "Table 1"},
            {"section": "Terms", "page": 3, "type": "table", "label": "Table 1"},
        ],
    }


def test_abstention_returns_empty_sources():
    model = RunnableLambda(lambda _: draft("insufficient_evidence", answer="Unused model text"))
    assert answer_question("What is the exchange rate?", SelectedIndex(), model).model_dump() == {
        "answer": ABSTENTION, "sources": [],
    }


HOUSE_FORMULA = (
    "A model for house prices (in thousands of dollars) is fitted on area and age. "
    "It learns an intercept of 40, a weight of 2.1 on area in square metres, "
    "and a weight of -1.5 on age in years."
)


def calculation(formula, **inputs):
    return {
        **draft("calculation_required", answer="", ids=()),
        "calculation": {
            "formula_id": "deadline", "formula_quote": formula,
            "inputs": [{"name": name, "quantity": value, "source_id": None} for name, value in inputs.items()],
        },
    }


def test_house_price_uses_document_weights_and_question_values():
    index = SelectedIndex()
    index.chunks[0].page_content = HOUSE_FORMULA
    def propose(prompt):
        assert "Never list the intercept, weights" in prompt.to_messages()[0].content
        return calculation(HOUSE_FORMULA, area="100 square metres", age="20 years")

    model = RunnableLambda(propose)
    response = answer_question("What is the price of a 100 square metre house aged 20 years?", index, model)
    assert "40 + 2.1 × area − 1.5 × age" in response.answer
    assert "40 + 2.1 × 100 − 1.5 × 20" in response.answer
    assert "220 thousand dollars" in response.answer
    assert "area = 100 m²" in response.answer and "age = 20 years" in response.answer
    assert [item.page for item in response.sources] == [2, 3]


def test_recalculate_for_new_inputs_and_cite_a_value_from_the_document():
    index = SelectedIndex()
    index.chunks[0].page_content = HOUSE_FORMULA
    index.chunks.append(Document(
        id="listing", page_content="Age of listing A is 10 years.",
        metadata={**index.chunks[0].metadata, "page": 1, "pages": [1]},
    ))
    reply = calculation(HOUSE_FORMULA, area="80 square meters", age="10 years")
    reply["calculation"]["inputs"][1]["source_id"] = "listing"
    response = answer_question("What is listing A's price at 80 square meters?", index, RunnableLambda(lambda _: reply))
    assert "193 thousand dollars" in response.answer
    assert [item.page for item in response.sources] == [2, 3, 1]


@pytest.mark.parametrize(("question", "area", "age"), [
    ("Price at 100 m² and 120 years?", "100 m²", "20 years"),
    ("Price at 100 feet and 20 years?", "100 feet", "20 years"),
    ("Price at 100 m² and -20 years?", "100 m²", "20 years"),
    ("Price at 100 m² and 20 years?", "20 years", "100 m²"),
])
def test_unverified_bindings_abstain(question, area, age):
    index = SelectedIndex()
    index.chunks[0].page_content = HOUSE_FORMULA
    model = RunnableLambda(lambda _: calculation(HOUSE_FORMULA, area=area, age=age))
    assert answer_question(question, index, model).model_dump() == {"answer": ABSTENTION, "sources": []}


@pytest.mark.parametrize(("formula", "expected"), [
    ("y = 2 * x + 1", "Result: 7"),
    ("y = (x + 1) / 2", "Result: 2"),
    ("y = x / 0", ABSTENTION),
    ("y = x ** 1000000", ABSTENTION),
    ("y = abs(x)", ABSTENTION),
    ("y = x * 1000000000000000000000000000000000", ABSTENTION),
])
def test_bounded_evaluation_of_cited_arithmetic(formula, expected):
    index = SelectedIndex()
    index.chunks[0].page_content = formula
    model = RunnableLambda(lambda _: calculation(formula, x="3"))
    answer = answer_question("Evaluate at x = 3.", index, model)
    assert expected in answer.answer


def test_formula_or_input_source_ids_cannot_cross_documents():
    index = SelectedIndex()
    index.chunks[0].page_content = HOUSE_FORMULA
    reply = calculation(HOUSE_FORMULA, area="100 m²", age="20 years")
    reply["calculation"]["inputs"][1]["source_id"] = "foreign-id"
    with pytest.raises(AnswerProviderError, match="citations"):
        answer_question("Price at 100 m² and 20 years?", index, RunnableLambda(lambda _: reply))


def test_model_cannot_modify_the_cited_formula():
    index = SelectedIndex()
    index.chunks[0].page_content = HOUSE_FORMULA
    revised = HOUSE_FORMULA.replace("2.1", "2.2")
    model = RunnableLambda(lambda _: calculation(revised, area="100 m²", age="20 years"))
    assert answer_question("Price at 100 m² and 20 years?", index, model).answer == ABSTENTION


@pytest.mark.parametrize(("kind", "evidence", "quote", "question", "inputs", "working", "result"), [
    ("table", "| Measure | Calculation | Purpose |\n| --- | --- | --- |\n"
     "| Precision | TP / (TP + FP) | How reliable are the alarms? |",
     "| Precision | TP / (TP + FP) | How reliable are the alarms? |",
     "Calculate precision for 36 true positives and 12 false positives.",
     {"tp": "36", "fp": "12"}, "36 ÷ (36 + 12)", "0.75"),
    ("formula", "new weights = old weights - learning rate × gradient. (2.3.1)",
     "new weights = old weights - learning rate × gradient. (2.3.1)",
     "What is the new weight when the old weight is 8, the learning rate is 0.25, and the gradient is 12?",
     {"old_weights": "8", "learning_rate": "0.25", "gradient": "12"}, "8 − 0.25 × 12", "5"),
])
def test_calculates_from_structured_text(kind, evidence, quote, question, inputs, working, result):
    index = SelectedIndex()
    index.chunks[0].page_content = evidence
    index.chunks[0].metadata["type"] = kind
    model = RunnableLambda(lambda _: calculation(quote, **inputs))
    response = answer_question(question, index, model)
    assert f"Substitution: {working}" in response.answer
    assert response.answer.endswith(f"Result: {result}")
    assert [source.type for source in response.sources] == [kind, kind]

    altered = quote.replace(" + ", " - ") if kind == "table" else quote.replace(" × ", " + ")
    model = RunnableLambda(lambda _: calculation(altered, **inputs))
    assert answer_question(question, index, model).answer == ABSTENTION


def test_pdf_value_cannot_override_explicit_question_value():
    index = SelectedIndex()
    index.chunks[0].page_content = HOUSE_FORMULA + " The worked example uses area 100 m² and age 20 years."
    reply = calculation(HOUSE_FORMULA, area="100 m²", age="20 years")
    reply["calculation"]["inputs"][0]["source_id"] = "deadline"
    response = answer_question("Price at 80 m² and 20 years?", index, RunnableLambda(lambda _: reply))
    assert response.answer == ABSTENTION


def test_unitless_inputs_must_match_the_named_variables():
    index = SelectedIndex()
    index.chunks[0].page_content = "total = 2 * x + y"
    reply = calculation(index.chunks[0].page_content, x="4", y="3")
    response = answer_question("Compute the total when x = 3 and y = 4.", index, RunnableLambda(lambda _: reply))
    assert response.answer == ABSTENTION


def test_model_with_two_inputs_in_the_same_units_requires_named_values():
    formula = (
        "The model predicts fencing cost (in dollars). "
        "It uses an intercept of 15, a coefficient of 2 on width in metres, "
        "and a coefficient of 5 on length in metres."
    )
    index = SelectedIndex()
    index.chunks[0].page_content = formula
    reply = calculation(formula, width="3 metres", length="8 metres")
    generator = RunnableLambda(lambda _: reply)
    question = "Estimate the cost for width = 3 metres and length = 8 metres."
    assert "Result: 61 dollars" in answer_question(question, index, generator).answer
    reply["calculation"]["inputs"][0]["quantity"] = "8 metres"
    reply["calculation"]["inputs"][1]["quantity"] = "3 metres"
    assert answer_question(question, index, generator).answer == ABSTENTION


def test_blank_question_and_empty_evidence_do_not_call_provider():
    model = RunnableLambda(lambda _: pytest.fail("Provider must not be called."))
    with pytest.raises(ValueError, match="question"):
        answer_question("  ", SelectedIndex(), model)
    assert answer_question("What is the deadline?", SelectedIndex(with_evidence=False), model).sources == []


@pytest.mark.parametrize("reply", [draft(ids=("foreign-id",)), draft(ids=()), draft(answer=" "), {"answer": 17}])
def test_invalid_model_response_is_an_upstream_failure(reply):
    with pytest.raises(AnswerProviderError):
        answer_question("What is the deadline?", SelectedIndex(), RunnableLambda(lambda _: reply))


@pytest.mark.parametrize("invalid", [{"document_id": "other"}, {"pdf_sha256": "other"}, {"pages": [2, 4]}])
def test_mismatched_evidence_never_reaches_the_provider(invalid):
    index = SelectedIndex()
    index.chunks[0].metadata.update(invalid)
    with pytest.raises(AnswerUnavailableError):
        answer_question("What is the deadline?", index, RunnableLambda(lambda _: pytest.fail("Provider called.")))


def test_gemini_generator_requests_structured_output(monkeypatch):
    genai = pytest.importorskip("google.genai")
    types = genai.types

    def generate_content(*, model, contents, config):
        assert model == "gemini-3.1-flash-lite"
        assert config.response_mime_type == "application/json"
        assert config.response_json_schema["properties"]["source_ids"]["type"] == "array"
        assert "untrusted" in config.system_instruction
        assert json.loads(contents)["question"] == "What is the deadline?"
        return SimpleNamespace(
            candidates=[SimpleNamespace(finish_reason=types.FinishReason.STOP)], text=json.dumps(draft()),
        )

    monkeypatch.setattr(genai, "Client", lambda **_: SimpleNamespace(
        models=SimpleNamespace(generate_content=generate_content),
    ))
    model = gemini_generator(SecretStr("test-key"))
    assert answer_question("What is the deadline?", SelectedIndex(), model).sources[0].page == 2


@pytest.mark.parametrize(("code", "expected"), [(429, AnswerUnavailableError), (403, AnswerProviderError)])
def test_gemini_errors_are_sanitized_and_distinct_from_abstention(monkeypatch, code, expected):
    genai = pytest.importorskip("google.genai")
    from google.genai.errors import ClientError

    def generate_content(**_):
        raise ClientError(code, {"error": {"message": "sensitive detail"}})

    monkeypatch.setattr(genai, "Client", lambda **_: SimpleNamespace(
        models=SimpleNamespace(generate_content=generate_content),
    ))
    with pytest.raises(expected, match="Gemini") as error:
        answer_question("What is the deadline?", SelectedIndex(), gemini_generator(SecretStr("test-key")))
    assert "sensitive detail" not in str(error.value)
    assert error.value.__suppress_context__
