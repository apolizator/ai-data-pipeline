from sqlalchemy import inspect
from typer.testing import CliRunner

from pipeline.cli import app
from pipeline.db.session import init_db, make_engine


def test_init_db_creates_all_tables(settings):
    engine = make_engine(settings.db_url)
    init_db(engine)
    assert {
        "books",
        "scrape_runs",
        "book_snapshots",
        "changes",
        "invoices",
        "invoice_lines",
    } <= set(inspect(engine).get_table_names())


def test_cli_init_db_creates_database_file(cli_env, tmp_path):
    result = CliRunner().invoke(app, ["init-db"])
    assert result.exit_code == 0 and (tmp_path / "pipeline.db").exists()
