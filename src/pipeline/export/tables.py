"""Turn rows into CSV or XLSX bytes, safe to open in a spreadsheet."""

import csv
import io
from collections.abc import Mapping, Sequence
from datetime import datetime

from openpyxl import Workbook
from openpyxl.styles import Font
from openpyxl.utils import get_column_letter
from sqlalchemy import select
from sqlalchemy.orm import Session

from pipeline.catalog.search import SearchFilters, search_books
from pipeline.db.models import Invoice

FORMULA_STARTS = ("=", "+", "-", "@", "\t", "\r")

BOOK_COLUMNS = [
    "upc",
    "title",
    "category",
    "price",
    "stock_count",
    "in_stock",
    "rating",
    "url",
    "updated_at",
]
INVOICE_COLUMNS = [
    "invoice_number",
    "vendor_name",
    "invoice_date",
    "currency",
    "line_description",
    "quantity",
    "unit_price",
    "line_amount",
    "subtotal",
    "tax",
    "total",
    "needs_review",
]


def safe_cell(value: object) -> object:
    """Stop spreadsheet apps from running text as a formula (CSV/formula injection)."""
    if isinstance(value, str) and value.startswith(FORMULA_STARTS):
        return "'" + value
    if isinstance(value, datetime):
        return value.isoformat()
    return value


def rows_to_csv(rows: Sequence[Mapping[str, object]], columns: Sequence[str]) -> bytes:
    buffer = io.StringIO()
    writer = csv.writer(buffer)
    writer.writerow(columns)
    for row in rows:
        writer.writerow([safe_cell(row.get(column)) for column in columns])
    return buffer.getvalue().encode("utf-8-sig")


def rows_to_xlsx(
    rows: Sequence[Mapping[str, object]], columns: Sequence[str], sheet_name: str
) -> bytes:
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = sheet_name
    sheet.append(list(columns))
    for cell in sheet[1]:
        cell.font = Font(bold=True)
    for row in rows:
        sheet.append([safe_cell(row.get(column)) for column in columns])
    sheet.freeze_panes = "A2"
    for index, column in enumerate(columns, start=1):
        values = [column, *(row.get(column) for row in rows)]
        longest = max(len(str(v)) for v in values if v is not None)
        sheet.column_dimensions[get_column_letter(index)].width = min(longest + 2, 60)
    buffer = io.BytesIO()
    workbook.save(buffer)
    return buffer.getvalue()


def book_rows(
    session: Session, filters: SearchFilters | None = None, limit: int | None = None
) -> list[dict]:
    books = search_books(session, filters or SearchFilters(), limit=limit)
    return [{column: getattr(book, column) for column in BOOK_COLUMNS} for book in books]


def invoice_rows(session: Session) -> list[dict]:
    """One row per line item (columns in INVOICE_COLUMNS order); no lines still gives one row."""
    rows = []
    for invoice in session.scalars(select(Invoice).order_by(Invoice.id)):
        for line in invoice.lines or [None]:
            rows.append(
                {
                    "invoice_number": invoice.invoice_number,
                    "vendor_name": invoice.vendor_name,
                    "invoice_date": invoice.invoice_date,
                    "currency": invoice.currency,
                    "line_description": line.description if line else None,
                    "quantity": line.quantity if line else None,
                    "unit_price": line.unit_price if line else None,
                    "line_amount": line.amount if line else None,
                    "subtotal": invoice.subtotal,
                    "tax": invoice.tax,
                    "total": invoice.total,
                    "needs_review": invoice.needs_review,
                }
            )
    return rows
