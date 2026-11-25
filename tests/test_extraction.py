from datetime import date, timedelta

import pytest
from typer.testing import CliRunner

from pipeline.cli import app
from pipeline.db.models import Invoice
from pipeline.extraction.pdf import InvalidPDFError, NoTextLayerError, pdf_to_text
from pipeline.extraction.schemas import InvoiceData, InvoiceLineData
from pipeline.extraction.service import compare_invoices, extract_invoice, process_invoice
from pipeline.extraction.validate import check_invoice
from pipeline.llm.base import LLMUnavailableError
from pipeline.llm.fake import FakeLLM
from tests.conftest import StubLLM
from tests.helpers import (
    EXPECTED,
    INVOICES,
    load_expected,
    make_blank_pdf,
    make_text_pdf,
    read_pdf,
)


def test_fake_mode_uses_fixture():
    r = extract_invoice(read_pdf("INV-2026-0102"), FakeLLM(), EXPECTED)
    assert (r.source, r.data.invoice_number, r.review_reasons) == ("fixture", "INV-2026-0102", [])


def test_wrong_total_is_flagged():
    r = extract_invoice(read_pdf("INV-2026-0104"), FakeLLM(), EXPECTED)
    assert any(x.startswith("Subtotal + tax") for x in r.review_reasons)


def test_llm_path_sends_pdf_text():
    stub = StubLLM(extract_result=load_expected("INV-2026-0101"))
    r = extract_invoice(read_pdf("INV-2026-0101"), stub, EXPECTED)
    assert r.source == "llm" and "INV-2026-0101" in stub.calls[0]["text"]
    assert stub.calls[0]["schema"] is InvoiceData


def test_unknown_pdf_in_fake_mode_needs_llm():
    with pytest.raises(LLMUnavailableError):
        extract_invoice(make_text_pdf("Invoice X-1"), FakeLLM(), EXPECTED)


def test_not_a_pdf_is_rejected():  # Review Focus 2
    with pytest.raises(InvalidPDFError):
        pdf_to_text(b"hello")


def test_broken_pdf_is_rejected():  # Review Focus 2
    with pytest.raises(InvalidPDFError):
        pdf_to_text(b"%PDF-1.7\nthis is not really a pdf")


def test_pdf_without_text_is_rejected():  # Review Focus 2
    with pytest.raises(NoTextLayerError):
        pdf_to_text(make_blank_pdf())


def test_same_file_twice_returns_existing_without_llm_call(session):  # Review Focus 3
    stub = StubLLM(extract_result=load_expected("INV-2026-0101"))
    data = read_pdf("INV-2026-0101")
    inv1, created1 = process_invoice(session, "a.pdf", data, stub, EXPECTED)
    inv2, created2 = process_invoice(session, "b.pdf", data, stub, EXPECTED)
    assert created1 and not created2 and inv1.id == inv2.id
    assert len(stub.calls) == 1 and session.query(Invoice).count() == 1


def test_same_number_in_a_different_file_is_flagged(session):
    stub = StubLLM(extract_result=load_expected("INV-2026-0101"))
    first, _ = process_invoice(session, "a.pdf", read_pdf("INV-2026-0101"), stub, EXPECTED)
    second, created = process_invoice(
        session, "copy.pdf", make_text_pdf("Copy of INV-2026-0101"), stub, EXPECTED
    )
    assert created and second.needs_review and not first.needs_review
    assert second.review_reasons == [
        "Possible duplicate: invoice INV-2026-0101 from Paperleaf Book Distribution Ltd "
        f"already recorded (id {first.id})"
    ]


def test_stored_invoice_keeps_lines_and_money(session):
    invoice, _ = process_invoice(session, "a.pdf", read_pdf("INV-2026-0101"), FakeLLM(), EXPECTED)
    assert str(invoice.total) == "164.40" and invoice.extraction_source == "fixture"
    assert [str(line.amount) for line in invoice.lines] == ["65.00", "49.00", "50.40"]
    assert invoice.invoice_date == date(2026, 1, 12)


def test_line_math_and_future_date():
    today = date(2026, 3, 1)
    data = InvoiceData(
        vendor_name="V",
        invoice_number="N-1",
        invoice_date=(today + timedelta(days=1)).isoformat(),
        currency="gbp ",
        line_items=[InvoiceLineData(description="x", quantity=2, unit_price=3.0, amount=7.0)],
        subtotal=7.0,
        tax=0.0,
        total=7.0,
    )
    assert data.currency == "GBP"
    assert check_invoice(data, today=today) == [
        "Line 1: quantity x unit price (6.00) != amount (7.00)",
        "Invoice date is in the future",
    ]


def test_invalid_date_or_currency_is_rejected():
    base = load_expected("INV-2026-0101").model_dump()
    with pytest.raises(ValueError):
        InvoiceData.model_validate({**base, "invoice_date": "12/01/2026"})
    with pytest.raises(ValueError):
        InvoiceData.model_validate({**base, "currency": "£"})


def test_compare_invoices_reports_total_mismatch():
    expected = load_expected("INV-2026-0101")
    actual = expected.model_copy(update={"total": expected.total + 1})
    assert compare_invoices(expected, actual) == [
        f"total: expected {expected.total:.2f}, got {expected.total + 1:.2f}"
    ]
    assert compare_invoices(expected, expected) == []


def test_cli_extract_folder_in_fake_mode(cli_env, monkeypatch):
    monkeypatch.setenv("INVOICE_FIXTURES_DIR", str(EXPECTED))
    first = CliRunner().invoke(app, ["extract", str(INVOICES)])
    assert first.exit_code == 0, first.output
    assert (
        "INV-2026-0101.pdf: Paperleaf Book Distribution Ltd INV-2026-0101 total GBP" in first.output
    )
    assert "[ok]" in first.output and "[NEEDS REVIEW: Subtotal + tax" in first.output
    again = CliRunner().invoke(app, ["extract", str(INVOICES / "INV-2026-0102.pdf")])
    assert "INV-2026-0102.pdf: already imported" in again.output


def test_cli_eval_extraction_needs_real_llm(cli_env):
    result = CliRunner().invoke(app, ["eval-extraction"])
    assert result.exit_code == 1 and "needs a real LLM" in result.output


def test_long_model_strings_are_clipped_to_column_sizes(session):
    data = load_expected("INV-2026-0101")
    first = data.line_items[0].model_copy(update={"description": "D" * 600})
    long = data.model_copy(
        update={
            "vendor_name": "V" * 300,
            "invoice_number": "N" * 150,
            "line_items": [first, *data.line_items[1:]],
        }
    )
    invoice, _ = process_invoice(
        session, "a.pdf", read_pdf("INV-2026-0101"), StubLLM(extract_result=long), EXPECTED
    )
    assert (len(invoice.vendor_name), len(invoice.invoice_number)) == (255, 100)
    assert len(invoice.lines[0].description) == 500


def test_cli_ask_reports_llm_failures(cli_env, monkeypatch):
    from pipeline.llm.base import LLMError

    class Failing(StubLLM):
        def complete(self, system, user):
            raise LLMError("The language model request failed: quota exceeded")

    monkeypatch.setenv("HANDBOOK_DIR", str(INVOICES.parent / "handbook"))
    monkeypatch.setattr("pipeline.cli.get_llm", lambda settings: Failing())
    result = CliRunner().invoke(app, ["ask", "How many days do I have to return a book?"])
    assert result.exit_code == 1 and "quota exceeded" in result.output
