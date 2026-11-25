from decimal import Decimal

from typer.testing import CliRunner

from pipeline.catalog.store import apply_run, latest_changes, load_current_records
from pipeline.cli import app
from pipeline.db.models import Book
from tests.helpers import rec


def kinds(result):
    return [(c.upc, c.kind) for c in result.changes]


def test_first_run_reports_no_changes(session):  # Review Focus 1
    assert apply_run(session, [rec("a"), rec("b")], "test", complete=True).changes == []


def test_price_and_stock_changes_detected(session):
    apply_run(session, [rec("a", price="10.00"), rec("b", stock=5)], "test", True)
    r = apply_run(session, [rec("a", price="8.50"), rec("b", stock=0)], "test", True)
    assert [(c.upc, c.kind, c.old_value, c.new_value) for c in r.changes] == [
        ("a", "price", "10.00", "8.50"),
        ("b", "stock", "5", "0"),
    ]


def test_partial_run_never_reports_removed(session):  # Review Focus 1
    apply_run(session, [rec("a"), rec("b"), rec("c")], "test", True)
    assert apply_run(session, [rec("a")], "test", complete=False).changes == []


def test_complete_run_reports_removed_and_new(session):
    apply_run(session, [rec("a"), rec("b")], "test", True)
    r = apply_run(session, [rec("a"), rec("d")], "test", True)
    assert kinds(r) == [("d", "new"), ("b", "removed")]


def test_full_run_after_partial_run_reports_no_false_new(session):  # Review Focus 1
    apply_run(session, [rec("a"), rec("b"), rec("c")], "test", True)
    apply_run(session, [rec("a", price="9.00")], "test", complete=False)
    r = apply_run(session, [rec("a", price="9.00"), rec("b"), rec("c")], "test", True)
    assert r.changes == []


def test_partial_runs_before_any_full_run_report_no_new(session):  # Review Focus 1
    apply_run(session, [rec("a")], "test", complete=False)
    apply_run(session, [rec("b")], "test", complete=False)
    r = apply_run(session, [rec("a", price="7.00"), rec("b"), rec("c")], "test", True)
    assert kinds(r) == [("a", "price")]


def test_books_table_holds_latest_values(session):
    apply_run(session, [rec("a", price="10.00")], "test", True)
    first_seen = session.get(Book, "a").first_seen_at
    apply_run(session, [rec("a", price="8.50", title="Renamed")], "test", True)
    session.expire_all()
    book = session.get(Book, "a")
    assert book.price == Decimal("8.50") and book.title == "Renamed"
    assert book.first_seen_at == first_seen


def test_load_current_records_and_latest_changes(session):
    apply_run(session, [rec("b"), rec("a")], "test", True)
    apply_run(session, [rec("a", price="5.00"), rec("b")], "test", True)
    assert [r.upc for r in load_current_records(session)] == ["a", "b"]
    assert [(c.upc, c.kind, c.new_value) for c in latest_changes(session)] == [
        ("a", "price", "5.00")
    ]


def test_cli_simulate_changes(cli_env, session):
    apply_run(session, [rec(str(i)) for i in range(10)], "test", True)
    result = CliRunner().invoke(app, ["simulate-changes", "--count", "3", "--seed", "1"])
    assert result.exit_code == 0, result.output
    assert "3 changes" in result.output and "simulation" in result.output


def test_cli_simulate_without_books_fails(cli_env):
    result = CliRunner().invoke(app, ["simulate-changes"])
    assert result.exit_code == 1 and "pipeline scrape" in result.output
