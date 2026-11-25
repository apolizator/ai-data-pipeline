import csv
import io
from datetime import UTC, datetime

from openpyxl import load_workbook
from typer.testing import CliRunner

from pipeline.catalog.search import SearchFilters
from pipeline.catalog.store import apply_run
from pipeline.cli import app
from pipeline.export.tables import (
    BOOK_COLUMNS,
    INVOICE_COLUMNS,
    book_rows,
    invoice_rows,
    rows_to_csv,
    rows_to_xlsx,
    safe_cell,
)
from pipeline.extraction.service import process_invoice
from pipeline.llm.fake import FakeLLM
from tests.helpers import EXPECTED, read_pdf, rec


def seed_books(session):
    apply_run(
        session,
        [rec("p1", "12.00", category="Poetry"), rec("h1", "8.00", category="History")],
        "test",
        True,
    )


def test_safe_cell():
    assert safe_cell("-1+2") == "'-1+2" and safe_cell("@cmd") == "'@cmd"
    assert safe_cell("\tx") == "'\tx" and safe_cell("plain") == "plain"
    assert safe_cell(5) == 5 and safe_cell(None) is None
    assert safe_cell(datetime(2026, 1, 2, 3, 4, tzinfo=UTC)) == "2026-01-02T03:04:00+00:00"


def test_csv_has_bom_and_round_trips_quotes():
    data = rows_to_csv([{"title": 'He said "hi", ok'}], ["title"])
    assert data.startswith(b"\xef\xbb\xbf")
    assert list(csv.reader(io.StringIO(data.decode("utf-8-sig"))))[1] == ['He said "hi", ok']


def test_formula_like_text_is_neutralized_in_csv_and_xlsx():
    rows = [{"title": '=HYPERLINK("http://x")'}]
    assert "'=HYPERLINK" in rows_to_csv(rows, ["title"]).decode("utf-8-sig")
    cell = load_workbook(io.BytesIO(rows_to_xlsx(rows, ["title"], "Books"))).active["A2"]
    assert cell.data_type == "s" and cell.value.startswith("'=")


def test_xlsx_header_bold_and_frozen():
    data = rows_to_xlsx([{"title": "x" * 100, "n": 1}], ["title", "n"], "Books")
    ws = load_workbook(io.BytesIO(data))["Books"]
    assert ws.freeze_panes == "A2" and ws["A1"].font.bold and ws["A1"].value == "title"
    assert ws.column_dimensions["A"].width == 60 and ws.column_dimensions["B"].width == 3


def test_book_rows_follow_filters(session):
    seed_books(session)
    rows = book_rows(session, SearchFilters(category="Poetry"))
    assert [r["upc"] for r in rows] == ["p1"] and list(rows[0]) == BOOK_COLUMNS
    assert len(book_rows(session)) == 2


def test_invoice_rows_one_per_line(session):
    process_invoice(session, "a.pdf", read_pdf("INV-2026-0101"), FakeLLM(), EXPECTED)
    rows = invoice_rows(session)
    assert len(rows) == 3 and {r["invoice_number"] for r in rows} == {"INV-2026-0101"}
    assert list(rows[0]) == INVOICE_COLUMNS and str(rows[0]["line_amount"]) == "65.00"


def test_cli_export_writes_file(cli_env, session, tmp_path):
    seed_books(session)
    out = tmp_path / "books.xlsx"
    result = CliRunner().invoke(app, ["export", "books", "--format", "xlsx", "--out", str(out)])
    assert result.exit_code == 0, result.output
    assert out.exists() and "Wrote 2 rows" in result.output


def test_cli_export_default_path_and_query(cli_env, session, tmp_path, monkeypatch):
    seed_books(session)
    monkeypatch.chdir(tmp_path)
    result = CliRunner().invoke(app, ["export", "books", "--query", "poetry"])
    assert result.exit_code == 0, result.output
    text = (tmp_path / "exports" / "books.csv").read_bytes().decode("utf-8-sig")
    assert "p1" in text and "h1" not in text
