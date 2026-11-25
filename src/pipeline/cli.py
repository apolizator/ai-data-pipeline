"""Command-line entry point: `pipeline <command>`."""

import typer

from pipeline.config import get_settings
from pipeline.db.session import open_db

app = typer.Typer(no_args_is_help=True, add_completion=False)


@app.callback()
def main() -> None:
    """ai-data-pipeline demo: scraping, invoice extraction and document Q&A."""


@app.command("init-db")
def init_db_command() -> None:
    """Create the database tables."""
    settings = get_settings()
    open_db(settings)
    typer.echo(f"Database ready: {settings.db_url}")
