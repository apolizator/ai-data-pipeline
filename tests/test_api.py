import io

import pytest
from fastapi.testclient import TestClient
from openpyxl import load_workbook

from pipeline.api.app import create_app
from pipeline.catalog.store import apply_run
from pipeline.db.session import open_db
from pipeline.llm.fake import FakeLLM
from tests.helpers import EXPECTED, HANDBOOK, make_blank_pdf, make_text_pdf, read_pdf, rec

RETURN_QUESTION = "How many days do I have to return a book?"


def make_client(settings, **overrides):
    s = settings.model_copy(
        update={"handbook_dir": HANDBOOK, "invoice_fixtures_dir": EXPECTED, **overrides}
    )
    with open_db(s)() as session:
        apply_run(
            session,
            [
                rec("p1", "12.00", category="Poetry"),
                rec("p2", "25.00", category="Poetry"),
                rec("h1", "8.00", category="History"),
            ],
            "test",
            True,
        )
    return TestClient(create_app(s, llm=FakeLLM()))


@pytest.fixture
def client(settings):
    with make_client(settings) as c:
        yield c


@pytest.fixture
def small_limit_client(settings):
    with make_client(settings, max_upload_mb=1) as c:
        yield c


def upload(client, data: bytes):
    return client.post("/invoices", files={"file": ("test.pdf", data, "application/pdf")})


def test_health(client):
    body = client.get("/health").json()
    assert body == {"status": "ok", "llm": "fake", "books": 3, "invoices": 0}


def test_books_natural_language_query(client):
    assert [b["upc"] for b in client.get("/books", params={"q": "poetry under 15"}).json()] == [
        "p1"
    ]


def test_books_explicit_params_override_query(client):
    got = client.get("/books", params={"q": "poetry under 15", "max_price": 30}).json()
    assert [b["upc"] for b in got] == ["p1", "p2"] and got[0]["price"] == "12.00"


def test_books_rejects_bad_rating(client):
    assert client.get("/books", params={"min_rating": 9}).status_code == 422


def test_book_by_upc_and_404(client):
    assert client.get("/books/h1").json()["category"] == "History"
    r = client.get("/books/nope")
    assert r.status_code == 404 and r.json() == {"detail": "Book not found"}


def test_changes_newest_first(client, settings):
    with open_db(settings)() as session:
        apply_run(session, [rec("p1", "9.00"), rec("p2", "25.00"), rec("h1", "8.00")], "t", True)
    changes = client.get("/changes").json()
    assert [(c["upc"], c["kind"], c["new_value"]) for c in changes] == [("p1", "price", "9.00")]


def test_upload_sample_invoice_then_duplicate(client):  # Review Focus 3
    first = upload(client, read_pdf("INV-2026-0101"))
    second = upload(client, read_pdf("INV-2026-0101"))
    assert first.status_code == 201 and first.json()["duplicate"] is False
    assert second.status_code == 200 and second.json()["duplicate"] is True
    assert second.json()["invoice"]["id"] == first.json()["invoice"]["id"]
    assert len(client.get("/invoices").json()) == 1


def test_uploaded_invoice_details(client):
    invoice = upload(client, read_pdf("INV-2026-0101")).json()["invoice"]
    assert invoice["total"] == "164.40" and invoice["extraction_source"] == "fixture"
    assert [line["amount"] for line in invoice["lines"]] == ["65.00", "49.00", "50.40"]
    assert client.get(f"/invoices/{invoice['id']}").json()["invoice_number"] == "INV-2026-0101"
    assert client.get("/invoices/999").status_code == 404


def test_upload_not_pdf_is_400(client):  # Review Focus 2
    r = upload(client, b"hello")
    assert r.status_code == 400 and "not a readable PDF" in r.json()["detail"]


def test_upload_blank_pdf_is_400(client):  # Review Focus 2
    r = upload(client, make_blank_pdf())
    assert r.status_code == 400 and "No text found" in r.json()["detail"]


def test_upload_unknown_pdf_in_fake_mode_is_503(client):
    r = upload(client, make_text_pdf("Invoice X-1"))
    assert r.status_code == 503 and "needs an LLM" in r.json()["detail"]


def test_upload_too_large_is_413(small_limit_client):
    r = upload(small_limit_client, b"%PDF-" + b"0" * (1024 * 1024 + 1))
    assert r.status_code == 413


def test_wrong_total_invoice_needs_review(client):
    invoice = upload(client, read_pdf("INV-2026-0104")).json()["invoice"]
    assert invoice["needs_review"] is True and invoice["review_reasons"]


def test_ask_known_and_unknown(client):
    known = client.post("/ask", json={"question": RETURN_QUESTION}).json()
    unknown = client.post("/ask", json={"question": "What is the capital of France?"}).json()
    assert known["mode"] == "extractive" and known["sources"][0]["source"] == "returns-policy.pdf"
    assert unknown["mode"] == "no_answer" and unknown["sources"] == []


def test_ask_validates_length(client):
    assert client.post("/ask", json={"question": "hi"}).status_code == 422


def test_export_books_csv(client):
    r = client.get("/export/books.csv")
    assert r.headers["content-type"].startswith("text/csv") and r.content.startswith(
        b"\xef\xbb\xbf"
    )
    assert "attachment" in r.headers["content-disposition"]
    assert r.content.decode("utf-8-sig").count("\n") == 4  # header + 3 books


def test_export_xlsx_files(client):
    books = client.get("/export/books.xlsx", params={"category": "History"})
    assert load_workbook(io.BytesIO(books.content))["Books"].max_row == 2
    upload(client, read_pdf("INV-2026-0101"))
    invoices = client.get("/export/invoices.xlsx")
    assert "attachment" in invoices.headers["content-disposition"]
    assert load_workbook(io.BytesIO(invoices.content))["Invoices"].max_row == 4


def test_cli_serve_runs_uvicorn_with_the_app(cli_env, monkeypatch):
    from typer.testing import CliRunner

    from pipeline.cli import app

    calls = {}
    monkeypatch.setattr("uvicorn.run", lambda api, host, port: calls.update(host=host, port=port))
    result = CliRunner().invoke(app, ["serve", "--host", "0.0.0.0", "--port", "9000"])
    assert result.exit_code == 0, result.output
    assert calls == {"host": "0.0.0.0", "port": 9000}


class FailingLLM:
    supports_generation = True

    def extract(self, text, schema, instructions):
        from pipeline.llm.base import LLMError

        raise LLMError("The language model request failed: quota exceeded")

    def complete(self, system, user):
        from pipeline.llm.base import LLMError

        raise LLMError("The language model request failed: quota exceeded")


def test_llm_failures_are_502_with_a_message(settings):
    s = settings.model_copy(update={"handbook_dir": HANDBOOK, "invoice_fixtures_dir": EXPECTED})
    with TestClient(create_app(s, llm=FailingLLM())) as c:
        r = upload(c, make_text_pdf("Invoice X-1"))
        assert r.status_code == 502 and "quota exceeded" in r.json()["detail"]
        assert c.post("/ask", json={"question": RETURN_QUESTION}).status_code == 502


def test_changes_say_when_they_are_simulated(client, settings):
    with open_db(settings)() as session:
        apply_run(
            session, [rec("p1", "9.00"), rec("p2", "25.00"), rec("h1", "8.00")], "simulated", False
        )
    (change,) = client.get("/changes").json()
    assert change["upc"] == "p1" and change["simulated"] is True
