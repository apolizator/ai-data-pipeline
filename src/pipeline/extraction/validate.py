"""Consistency checks that decide whether an extracted invoice needs a human look."""

from datetime import date

from pipeline.extraction.schemas import InvoiceData

TOLERANCE = 0.01 + 1e-9  # one penny, plus room for float rounding


def check_invoice(data: InvoiceData, today: date | None = None) -> list[str]:
    reasons = []
    for n, line in enumerate(data.line_items, start=1):
        product = line.quantity * line.unit_price
        if abs(product - line.amount) > TOLERANCE:
            reasons.append(
                f"Line {n}: quantity x unit price ({product:.2f}) != amount ({line.amount:.2f})"
            )
    line_sum = sum(line.amount for line in data.line_items)
    if abs(line_sum - data.subtotal) > TOLERANCE:
        reasons.append(f"Sum of line amounts ({line_sum:.2f}) != subtotal ({data.subtotal:.2f})")
    if abs(data.subtotal + data.tax - data.total) > TOLERANCE:
        reasons.append(
            f"Subtotal + tax ({data.subtotal + data.tax:.2f}) != total ({data.total:.2f})"
        )
    if date.fromisoformat(data.invoice_date) > (today or date.today()):
        reasons.append("Invoice date is in the future")
    return reasons
