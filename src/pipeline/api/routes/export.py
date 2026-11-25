from fastapi import APIRouter, Response

from pipeline.api.deps import FiltersDep, SessionDep
from pipeline.export.tables import (
    BOOK_COLUMNS,
    INVOICE_COLUMNS,
    book_rows,
    invoice_rows,
    rows_to_csv,
    rows_to_xlsx,
)

router = APIRouter(prefix="/export", tags=["export"])

XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


def _attachment(content: bytes, media_type: str, filename: str) -> Response:
    return Response(
        content,
        media_type=media_type,
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@router.get("/books.csv")
def books_csv(filters: FiltersDep, session: SessionDep) -> Response:
    data = rows_to_csv(book_rows(session, filters), BOOK_COLUMNS)
    return _attachment(data, "text/csv; charset=utf-8", "books.csv")


@router.get("/books.xlsx")
def books_xlsx(filters: FiltersDep, session: SessionDep) -> Response:
    data = rows_to_xlsx(book_rows(session, filters), BOOK_COLUMNS, "Books")
    return _attachment(data, XLSX, "books.xlsx")


@router.get("/invoices.xlsx")
def invoices_xlsx(session: SessionDep) -> Response:
    data = rows_to_xlsx(invoice_rows(session), INVOICE_COLUMNS, "Invoices")
    return _attachment(data, XLSX, "invoices.xlsx")
