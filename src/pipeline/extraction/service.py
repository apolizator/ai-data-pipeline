"""Extract an invoice from a PDF, check it, and store it once."""

import hashlib
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Literal

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from pipeline.db.models import Invoice, InvoiceLine
from pipeline.extraction.pdf import pdf_to_text
from pipeline.extraction.schemas import InvoiceData
from pipeline.extraction.validate import TOLERANCE, check_invoice
from pipeline.llm.base import LLMClient, LLMUnavailableError

INVOICE_INSTRUCTIONS = """You extract structured data from invoice text.
Rules:
- Copy every number exactly as printed. Never recompute or correct subtotals or totals,
  even when they look wrong: a separate check compares them.
- Write dates as YYYY-MM-DD.
- Use the 3-letter ISO currency code (for example GBP, EUR, USD), even if the invoice
  only shows a symbol such as £.
- Output one line item per printed row of the items table, in the printed order.
- vendor_name is the company that issued the invoice, not the customer it is billed to."""

NEEDS_LLM = "This document needs an LLM. Set LLM_PROVIDER and its API key in .env."


@dataclass
class ExtractionResult:
    data: InvoiceData
    review_reasons: list[str]
    source: Literal["llm", "fixture"]


def find_fixture(text: str, fixtures_dir: Path) -> InvoiceData | None:
    """Offline mode: the expected JSON whose invoice number appears in the text."""
    for path in sorted(fixtures_dir.glob("*.json")):
        data = InvoiceData.model_validate_json(path.read_text(encoding="utf-8"))
        if data.invoice_number in text:
            return data
    return None


def extract_invoice(pdf_bytes: bytes, llm: LLMClient, fixtures_dir: Path) -> ExtractionResult:
    text = pdf_to_text(pdf_bytes)
    if llm.supports_generation:
        data = llm.extract(text, InvoiceData, INVOICE_INSTRUCTIONS)
        source = "llm"
    else:
        data = find_fixture(text, fixtures_dir)
        if data is None:
            raise LLMUnavailableError(NEEDS_LLM)
        source = "fixture"
    return ExtractionResult(data, check_invoice(data), source)


CENT = Decimal("0.01")


def _money(value: float) -> Decimal:
    """2-decimal money, so 164.4 is stored and shown as 164.40."""
    return Decimal(str(round(value, 2))).quantize(CENT)


def _find_by_hash(session: Session, digest: str) -> Invoice | None:
    return session.scalar(select(Invoice).where(Invoice.file_sha256 == digest))


def process_invoice(
    session: Session, file_name: str, pdf_bytes: bytes, llm: LLMClient, fixtures_dir: Path
) -> tuple[Invoice, bool]:
    """Store the invoice in this file. Returns (invoice, created).

    The same file uploaded again returns the stored record without calling the LLM.
    """
    digest = hashlib.sha256(pdf_bytes).hexdigest()
    existing = _find_by_hash(session, digest)
    if existing is not None:
        return existing, False

    result = extract_invoice(pdf_bytes, llm, fixtures_dir)
    data = result.data
    vendor = data.vendor_name.strip()[:255]
    number = data.invoice_number[:100]
    reasons = list(result.review_reasons)
    same_number = session.scalar(
        select(Invoice).where(
            func.lower(Invoice.vendor_name) == vendor.lower(),
            Invoice.invoice_number == number,
        )
    )
    if same_number is not None:
        reasons.append(
            f"Possible duplicate: invoice {number} from {vendor} "
            f"already recorded (id {same_number.id})"
        )

    invoice = Invoice(
        file_name=file_name[:255],
        file_sha256=digest,
        vendor_name=vendor,
        invoice_number=number,
        invoice_date=date.fromisoformat(data.invoice_date),
        currency=data.currency,
        subtotal=_money(data.subtotal),
        tax=_money(data.tax),
        total=_money(data.total),
        needs_review=bool(reasons),
        review_reasons=reasons,
        extraction_source=result.source,
        lines=[
            InvoiceLine(
                description=line.description[:500],
                quantity=Decimal(str(round(line.quantity, 3))),
                unit_price=_money(line.unit_price),
                amount=_money(line.amount),
            )
            for line in data.line_items
        ],
    )
    session.add(invoice)
    try:
        session.commit()
    except IntegrityError:  # the same file arrived twice at the same moment
        session.rollback()
        existing = _find_by_hash(session, digest)
        if existing is None:
            raise
        return existing, False
    return invoice, True


def compare_invoices(expected: InvoiceData, actual: InvoiceData) -> list[str]:
    """Differences that matter when checking an extraction against a known answer."""
    problems = []
    if expected.vendor_name.strip().lower() != actual.vendor_name.strip().lower():
        problems.append(f"vendor_name: expected {expected.vendor_name}, got {actual.vendor_name}")
    for field in ("invoice_number", "invoice_date", "currency"):
        e, a = getattr(expected, field), getattr(actual, field)
        if e != a:
            problems.append(f"{field}: expected {e}, got {a}")
    for field in ("subtotal", "tax", "total"):
        e, a = getattr(expected, field), getattr(actual, field)
        if abs(e - a) > TOLERANCE:
            problems.append(f"{field}: expected {e:.2f}, got {a:.2f}")
    if len(expected.line_items) != len(actual.line_items):
        problems.append(
            f"line_items: expected {len(expected.line_items)}, got {len(actual.line_items)}"
        )
    else:
        pairs = zip(expected.line_items, actual.line_items, strict=True)
        for n, (e_line, a_line) in enumerate(pairs, start=1):
            if abs(e_line.amount - a_line.amount) > TOLERANCE:
                problems.append(
                    f"line {n} amount: expected {e_line.amount:.2f}, got {a_line.amount:.2f}"
                )
    return problems
