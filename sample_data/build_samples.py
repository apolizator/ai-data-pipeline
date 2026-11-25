"""Rebuild the sample PDFs from their JSON and Markdown sources.

Run from the project root:  uv run python sample_data/build_samples.py

Every company here is fictional and every page is marked as a sample.
The JSON files are the single source of truth for the invoice PDFs.
"""

import json
from datetime import UTC, date, datetime
from pathlib import Path

from fpdf import FPDF

HERE = Path(__file__).parent
INVOICES = HERE / "invoices"
EXPECTED = INVOICES / "expected"
HANDBOOK = HERE / "handbook"

FOOTER = "SAMPLE DOCUMENT - fictional companies, generated for a portfolio demo"
CREATED = datetime(2026, 1, 1, tzinfo=UTC)
NEXT_LINE = {"new_x": "LMARGIN", "new_y": "NEXT"}

VENDOR_ADDRESSES = {
    "Paperleaf Book Distribution Ltd": "Unit 7, Riverside Trading Estate, Bristol",
    "Inkwell Stationery Co": "22 Mill Lane, Leeds",
    "Northline Freight Ltd": "Depot 3, Canal Road, Bristol",
}
BUYER = ["Harbor Lane Books", "4 Harbor Lane", "Portsmouth"]


class SamplePDF(FPDF):
    def footer(self) -> None:
        self.set_y(-15)
        self.set_font("Helvetica", "I", 8)
        self.set_text_color(120)
        self.cell(0, 10, FOOTER, align="C")
        self.set_text_color(0)


def new_pdf(title: str) -> SamplePDF:
    pdf = SamplePDF(format="A4")
    pdf.set_creation_date(CREATED)
    pdf.set_title(title)
    pdf.set_author("Harbor Lane Books (fictional)")
    pdf.set_auto_page_break(auto=True, margin=20)
    pdf.add_page()
    return pdf


def money(value: float) -> str:
    return f"£{value:,.2f}"


def build_invoice(data: dict) -> Path:
    pdf = new_pdf(f"Invoice {data['invoice_number']}")
    pdf.set_font("Helvetica", "B", 20)
    pdf.cell(0, 12, "INVOICE", **NEXT_LINE)
    pdf.set_font("Helvetica", "B", 12)
    pdf.cell(0, 7, data["vendor_name"], **NEXT_LINE)
    pdf.set_font("Helvetica", "", 10)
    pdf.cell(0, 6, VENDOR_ADDRESSES[data["vendor_name"]], **NEXT_LINE)
    pdf.ln(4)

    issued = date.fromisoformat(data["invoice_date"])
    details = [
        ("Invoice number", data["invoice_number"]),
        ("Invoice date", f"{issued.day} {issued:%B %Y}"),
        ("Currency", data["currency"]),
    ]
    for label, value in details:
        pdf.cell(40, 6, f"{label}:")
        pdf.cell(0, 6, value, **NEXT_LINE)
    pdf.ln(4)
    pdf.set_font("Helvetica", "B", 10)
    pdf.cell(0, 6, "Bill to:", **NEXT_LINE)
    pdf.set_font("Helvetica", "", 10)
    for line in BUYER:
        pdf.cell(0, 5, line, **NEXT_LINE)
    pdf.ln(6)

    widths = (100, 18, 32, 32)
    pdf.set_font("Helvetica", "B", 10)
    for width, heading in zip(widths, ("Description", "Qty", "Unit price", "Amount"), strict=True):
        pdf.cell(width, 8, heading, border="B", align="L" if heading == "Description" else "R")
    pdf.ln()
    pdf.set_font("Helvetica", "", 10)
    for item in data["line_items"]:
        pdf.cell(widths[0], 7, item["description"])
        pdf.cell(widths[1], 7, f"{item['quantity']:g}", align="R")
        pdf.cell(widths[2], 7, money(item["unit_price"]), align="R")
        pdf.cell(widths[3], 7, money(item["amount"]), align="R")
        pdf.ln()
    pdf.ln(3)

    rate = round(data["tax"] / data["subtotal"] * 100) if data["subtotal"] else 0
    vat_label = f"VAT ({rate}%)" if rate else "VAT (0%, books are zero-rated)"
    totals = [("Subtotal", data["subtotal"]), (vat_label, data["tax"]), ("Total", data["total"])]
    label_width = sum(widths[:3])
    for label, value in totals:
        pdf.set_font("Helvetica", "B" if label == "Total" else "", 10)
        pdf.cell(label_width, 7, label, align="R")
        pdf.cell(widths[3], 7, money(value), align="R", **NEXT_LINE)
    pdf.ln(8)
    pdf.set_font("Helvetica", "", 9)
    pdf.multi_cell(
        0,
        5,
        "Payment due within 30 days from the invoice date. "
        "Please quote the invoice number with your payment.",
        **NEXT_LINE,
    )
    out = INVOICES / f"{data['invoice_number']}.pdf"
    pdf.output(str(out))
    return out


def build_handbook(source: Path) -> Path:
    lines = source.read_text(encoding="utf-8").splitlines()
    pdf = new_pdf(lines[0].lstrip("# ").strip())
    paragraph: list[str] = []

    def flush() -> None:
        if paragraph:
            pdf.set_font("Helvetica", "", 11)
            pdf.multi_cell(0, 6, " ".join(paragraph), **NEXT_LINE)
            pdf.ln(2)
            paragraph.clear()

    for raw in lines:
        line = raw.strip()
        if line.startswith("# "):
            flush()
            pdf.set_font("Helvetica", "B", 16)
            pdf.multi_cell(0, 9, line[2:], **NEXT_LINE)
            pdf.ln(3)
        elif line.startswith("## "):
            flush()
            pdf.ln(2)
            pdf.set_font("Helvetica", "B", 12)
            pdf.multi_cell(0, 7, line[3:], **NEXT_LINE)
        elif line.startswith("- "):
            flush()
            pdf.set_font("Helvetica", "", 11)
            pdf.multi_cell(0, 6, f"- {line[2:]}", **NEXT_LINE)
        elif not line:
            flush()
        else:
            paragraph.append(line)
    flush()
    out = source.with_suffix(".pdf")
    pdf.output(str(out))
    return out


def main() -> None:
    for path in sorted(EXPECTED.glob("*.json")):
        print(build_invoice(json.loads(path.read_text(encoding="utf-8"))).relative_to(HERE))
    for path in sorted(HANDBOOK.glob("*.md")):
        print(build_handbook(path).relative_to(HERE))


if __name__ == "__main__":
    main()
