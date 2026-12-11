import json
from contextlib import closing
from dataclasses import replace
from hashlib import sha256
from threading import Event
from time import monotonic, sleep

import pytest

pytest.importorskip("fastapi")
pytest.importorskip("pypdf")
pytest.importorskip("langchain_core")
pymupdf = pytest.importorskip("pymupdf")

from fastapi.testclient import TestClient
from langchain_core.runnables import RunnableLambda
from pydantic import SecretStr

from app.chains import ABSTENTION, AnswerProviderError, AnswerUnavailableError
from app.config import Settings
from app.retrieval import build_index
from test_retrieval import KeywordEmbeddings, element, evidence


def test_browser_entry_point_serves_packaged_assets(tmp_path):
    from app.main import create_app

    with TestClient(create_app(Settings(_env_file=None, data_dir=tmp_path))) as client:
        page = client.get("/")
        assert page.status_code == 200
        assert "/static/styles.css" in page.text
        assert "/static/app.js" in page.text
        assert client.get("/static/styles.css").headers["content-type"].startswith("text/css")
        assert client.get("/static/app.js").status_code == 200
        assert "/" not in client.get("/openapi.json").json()["paths"]


def test_upload_access_and_answer_contract(tmp_path, monkeypatch):
    from app import main
    from app.documents import jobs

    def pdf(text, page, *, encrypted=False):
        with pymupdf.open() as document:
            for _ in range(page):
                last = document.new_page()
            last.insert_text((50, 50), text)
            if encrypted:
                return document.tobytes(
                    encryption=pymupdf.PDF_ENCRYPT_AES_256, owner_pw="owner", user_pw="password",
                )
            return document.tobytes()

    def poll(client, document_id):
        until = monotonic() + 5
        while monotonic() < until:
            response = client.get(f"/documents/{document_id}")
            assert response.status_code == 200
            if response.json()["status"] != "processing":
                return response.json()
            sleep(0.02)
        pytest.fail("Upload did not finish")

    embeddings = KeywordEmbeddings()
    facts = [("The deadline is 17 days.", 1), ("The deadline is 42 days.", 2)]
    payloads = [pdf(text, page) for text, page in facts]
    extracted = {
        sha256(payload).hexdigest(): evidence(element(text, page=page))
        for payload, (text, page) in zip(payloads, facts, strict=True)
    }
    release_first_job = Event()

    def ingest(path):
        digest = sha256(path.read_bytes()).hexdigest()
        if digest == sha256(payloads[0]).hexdigest():
            assert release_first_job.wait(5)
        return replace(extracted.get(digest, evidence()), sha256=digest)

    def generate(prompt):
        request = json.loads(prompt.to_messages()[-1].content)
        match request["question"]:
            case "Unknown?":
                return {"status": "insufficient_evidence", "answer": "", "source_ids": []}
            case "Provider unavailable?":
                raise AnswerUnavailableError("temporarily unavailable")
            case "Provider failed?":
                raise AnswerProviderError("upstream failure")
        [chunk] = request["evidence"]
        return {"status": "answered", "answer": chunk["content"], "source_ids": [chunk["id"]]}

    monkeypatch.setattr(jobs, "ingest_pdf", ingest)
    monkeypatch.setattr(main, "SentenceTransformerEmbeddings", lambda: embeddings)
    monkeypatch.setattr(main, "gemini_generator", lambda key: RunnableLambda(generate))
    settings = Settings(
        _env_file=None, data_dir=tmp_path, google_api_key=SecretStr("test-key"), max_upload_bytes=4096,
    )
    build_index(tmp_path / "indexes", "textbook", evidence(element("The deadline is 90 days.")), embeddings)
    question = {"question": "  What is the deadline?  "}
    api = main.create_app(settings)
    with TestClient(api) as client, closing(TestClient(api)) as outsider:
        assert client.get("/docs").status_code == 200
        properties = client.get("/openapi.json").json()["paths"]
        assert "multipart/form-data" in properties["/documents"]["post"]["requestBody"]["content"]
        for payload, code in [
            (b"not a PDF", 422), (pdf("secret", 1, encrypted=True), 422), (b"x" * 4097, 413),
        ]:
            assert client.post("/documents", files={"file": ("input.pdf", payload)}).status_code == code
        assert client.post("/documents", files={"file": ("large.pdf", b"x" * 75000)}).status_code == 413
        ids = []
        for payload, (text, page) in zip(payloads, facts, strict=True):
            response = client.post("/documents", files={"file": ("policy.pdf", payload)})
            assert response.status_code == 202
            document_id = response.json()["document_id"]
            ids.append(document_id)
            assert response.json()["status"] == "processing"
            selected = {**question, "document_id": document_id}
            try:
                assert outsider.get(f"/documents/{document_id}").status_code == 404
                assert outsider.post("/ask", json=selected).status_code == 404
                if page == 1:
                    assert client.get(f"/documents/{document_id}").json()["status"] == "processing"
                    assert client.post("/ask", json=selected).status_code == 409
            finally:
                release_first_job.set()
            assert poll(client, document_id)["status"] == "ready"
            assert client.post("/ask", json=selected).json() == {
                "answer": text, "sources": [{"page": page, "section": "Rules", "type": "text", "label": ""}],
            }

        assert ids[0] != ids[1]
        failed = client.post("/documents", files={"file": ("empty.pdf", pdf("", 1))}).json()["document_id"]
        assert poll(client, failed)["status"] == "failed"
        assert not (tmp_path / "documents" / failed).exists()
        assert client.post("/ask", json={**question, "document_id": failed}).status_code == 409
        assert client.post("/ask", json=question).json()["answer"] == "The deadline is 90 days."
        assert client.post("/ask", json={"question": "Unknown?"}).json() == {"answer": ABSTENTION, "sources": []}
        for body, code in [
            ({"question": "   "}, 422), ({**question, "document_id": None}, 422),
            ({**question, "document_id": "../textbook"}, 422), ({**question, "document_id": "missing"}, 404),
            ({"question": "Provider unavailable?"}, 503), ({"question": "Provider failed?"}, 502),
        ]:
            assert client.post("/ask", json=body).status_code == code
        session = dict(client.cookies)

    with TestClient(main.create_app(settings), cookies=session) as restarted:
        assert restarted.get(f"/documents/{ids[0]}").json()["status"] == "ready"


def test_local_upload_and_on_demand_figure_request(tmp_path, monkeypatch):
    from types import SimpleNamespace

    from app import main
    from app.documents import jobs

    genai = pytest.importorskip("google.genai")
    errors, types = genai.errors, genai.types
    with pymupdf.open() as pdf:
        page = pdf.new_page()
        page.insert_text((20, 25), "The deadline is 17 days.")
        page = pdf.new_page()
        page.draw_rect((30, 30, 150, 80), fill=(1, 0, 0))
        page.insert_text((40, 55), "Reject")
        payload = pdf.tobytes()

    extraction = evidence(
        element("The deadline is 17 days."),
        element(kind="figure", page=2, label="Figure 4.2", caption="Loan decision tree"),
    )
    monkeypatch.setattr(jobs, "ingest_pdf", lambda path: replace(extraction, sha256=sha256(payload).hexdigest()))
    monkeypatch.setattr(main, "SentenceTransformerEmbeddings", KeywordEmbeddings)
    calls = []
    clients = []

    def generate_content(*, model, contents, config):
        calls.append(contents)
        if isinstance(contents, str):
            request = json.loads(contents)
            if request["question"] == "Is Gemini available?":
                raise errors.ServerError(503, {"error": {"message": "synthetic upstream failure"}}, None)
            if "caption" in request["question"]:
                evidence_id = next(row["id"] for row in request["evidence"] if row["sources"][0]["type"] == "figure")
                answer = "Loan decision tree"
            else:
                evidence_id = next(row["id"] for row in request["evidence"] if row["sources"][0]["type"] == "text")
                answer = "The deadline is 17 days."
        else:
            text, image = contents
            request = json.loads(text)
            evidence_id = request["figure_image_evidence_id"]
            row = next(row for row in request["evidence"] if row["id"] == evidence_id)
            assert row["sources"][0]["page"] == 2
            assert "Reject" in row["content"]
            assert image.inline_data.mime_type == "image/png"
            crop = pymupdf.Pixmap(image.inline_data.data)
            assert crop.width == crop.height == 200
            assert crop.pixel(70, 70)[:3] == (255, 0, 0)
            answer = "Reject."
        return SimpleNamespace(
            candidates=[SimpleNamespace(finish_reason=types.FinishReason.STOP)],
            text=json.dumps({"status": "answered", "answer": answer, "source_ids": [evidence_id]}),
        )

    def connect(**kwargs):
        clients.append(kwargs["http_options"].retry_options.attempts)
        return SimpleNamespace(models=SimpleNamespace(generate_content=generate_content))

    monkeypatch.setattr(genai, "Client", connect)
    settings = Settings(_env_file=None, data_dir=tmp_path, google_api_key=SecretStr("test-key"))
    with TestClient(main.create_app(settings)) as client:
        uploaded = client.post("/documents", files={"file": ("loan.pdf", payload)})
        assert uploaded.status_code == 202
        document_id = uploaded.json()["document_id"]
        until = monotonic() + 5
        while monotonic() < until:
            status = client.get(f"/documents/{document_id}").json()
            if status["status"] != "processing":
                break
            sleep(0.02)
        assert status["status"] == "ready"
        assert clients == calls == []

        response = client.post("/ask", json={"document_id": document_id, "question": "What is the deadline?"})
        assert response.json()["answer"] == "The deadline is 17 days."
        assert len(calls) == 1 and isinstance(calls[0], str)
        response = client.post(
            "/ask", json={"document_id": document_id, "question": "What is the caption of Figure 4.2?"},
        )
        assert response.json()["answer"] == "Loan decision tree"
        assert len(calls) == 2 and isinstance(calls[1], str)
        response = client.post(
            "/ask", json={"document_id": document_id, "question": "Which outcome does the branch in Figure 4.2 show?"},
        )
        assert response.json() == {
            "answer": "Reject.", "sources": [{"section": "Rules", "page": 2, "type": "figure", "label": "Figure 4.2"}],
        }
        assert len(calls) == 3 and clients == [1]
        response = client.post("/ask", json={"document_id": document_id, "question": "Is Gemini available?"})
        assert response.status_code == 503
        assert response.json() == {"detail": "Gemini is temporarily unavailable."}
        assert len(calls) == 4
