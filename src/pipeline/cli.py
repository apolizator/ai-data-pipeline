"""Command-line entry point: `pipeline <command>`."""

from urllib.parse import urljoin

import typer

from pipeline.catalog.changes import ChangeRecord, perturb_records
from pipeline.catalog.store import apply_run, load_current_records
from pipeline.config import get_settings
from pipeline.db.session import open_db
from pipeline.scraping.books import scrape_books
from pipeline.scraping.fetch import PoliteFetcher

app = typer.Typer(no_args_is_help=True, add_completion=False)

SCRAPE_SOURCE = "books.toscrape.com"


@app.callback()
def main() -> None:
    """ai-data-pipeline demo: scraping, invoice extraction and document Q&A."""


@app.command("init-db")
def init_db_command() -> None:
    """Create the database tables."""
    settings = get_settings()
    open_db(settings)
    typer.echo(f"Database ready: {settings.db_url}")


def _change_line(change: ChangeRecord) -> str:
    if change.kind in ("price", "stock"):
        return f"  {change.kind:<7} {change.title}: {change.old_value} -> {change.new_value}"
    return f"  {change.kind:<7} {change.title}"


def _print_changes(changes: list[ChangeRecord], limit: int = 10) -> None:
    for change in changes[:limit]:
        typer.echo(_change_line(change))
    if len(changes) > limit:
        typer.echo(f"  ...and {len(changes) - limit} more")


@app.command()
def scrape(
    max_pages: int | None = typer.Option(
        None, "--max-pages", min=1, help="Stop after this many listing pages (20 books each)."
    ),
) -> None:
    """Scrape books.toscrape.com and record price and stock changes."""
    settings = get_settings()
    fetcher = PoliteFetcher(settings.scrape_user_agent, settings.scrape_delay_seconds)
    start_url = urljoin(settings.scrape_base_url, "catalogue/page-1.html")

    def progress(done: int) -> None:
        if done % 50 == 0:
            typer.echo(f"  {done} books...")

    result = scrape_books(fetcher, start_url, max_pages=max_pages, progress=progress)
    with open_db(settings)() as session:
        run = apply_run(session, result.records, SCRAPE_SOURCE, result.complete)
    status = "complete" if run.complete else "partial"
    typer.echo(f"Run #{run.run_id}: {run.items} books ({status}), {len(run.changes)} changes")
    if result.errors:
        typer.echo(f"  {len(result.errors)} book pages could not be fetched")
    _print_changes(run.changes)


@app.command("simulate-changes")
def simulate_changes(
    count: int = typer.Option(5, "--count", min=1, help="How many books to change."),
    seed: int | None = typer.Option(None, "--seed", help="Random seed, for repeatable demos."),
) -> None:
    """Demo only: change a few prices and stock levels to show change alerts."""
    settings = get_settings()
    with open_db(settings)() as session:
        records = load_current_records(session)
        if not records:
            typer.echo("No books yet. Run `pipeline scrape` first.")
            raise typer.Exit(1)
        perturbed = perturb_records(records, min(count, len(records)), seed)
        run = apply_run(session, perturbed, source="simulated", complete=True)
    typer.echo(
        f"Simulated run #{run.run_id}: {len(run.changes)} changes (simulation, not real price data)"
    )
    _print_changes(run.changes)
