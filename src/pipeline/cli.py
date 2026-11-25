"""Command-line entry point: `pipeline <command>`."""

import logging
from enum import StrEnum
from pathlib import Path
from typing import Annotated

import typer
from sqlalchemy.orm import Session

from pipeline.bot.notifier import notifier_from_settings
from pipeline.catalog.changes import ChangeRecord, perturb_records
from pipeline.catalog.search import list_categories, parse_query, search_books
from pipeline.catalog.store import apply_run, load_current_records
from pipeline.config import Settings, get_settings
from pipeline.db.models import SIMULATED_SOURCE
from pipeline.db.session import open_db
from pipeline.export.tables import (
    BOOK_COLUMNS,
    INVOICE_COLUMNS,
    book_rows,
    invoice_rows,
    rows_to_csv,
    rows_to_xlsx,
)
from pipeline.extraction.pdf import InvalidPDFError, NoTextLayerError
from pipeline.extraction.schemas import InvoiceData
from pipeline.extraction.service import compare_invoices, extract_invoice, process_invoice
from pipeline.llm.base import ConfigError, LLMClient, LLMError, LLMUnavailableError
from pipeline.llm.factory import get_embeddings, get_llm
from pipeline.rag.answer import answer_question
from pipeline.rag.chunks import load_chunks
from pipeline.rag.retrievers import VectorRetriever, build_retriever, collection_name
from pipeline.scheduler import notify_changes, run_scrape_job, start_scheduler, start_url
from pipeline.scraping.fetch import PoliteFetcher

app = typer.Typer(no_args_is_help=True, add_completion=False)


def configure_logging() -> None:
    """INFO logs for long-running commands, but never httpx request lines: Telegram API
    URLs contain the bot token."""
    logging.basicConfig(
        level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s"
    )
    logging.getLogger("httpx").setLevel(logging.WARNING)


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


SIMULATION_HEADER = "🧪 Simulation, not real price data"


def _send_alert(
    notify: bool, settings: Settings, changes: list[ChangeRecord], header: str | None = None
) -> None:
    if not notify:
        return
    notifier = notifier_from_settings(settings)
    if notifier is None:
        typer.echo("Telegram not configured; skipping alert")
    elif not changes:
        typer.echo("No changes; no alert sent.")
    elif notify_changes(notifier, changes, header):
        typer.echo("Alert sent to Telegram.")
    else:
        typer.echo("The Telegram alert could not be sent (see the log).")


@app.command()
def scrape(
    max_pages: int | None = typer.Option(
        None, "--max-pages", min=1, help="Stop after this many listing pages (20 books each)."
    ),
    notify: bool = typer.Option(False, "--notify", help="Send the changes to Telegram."),
) -> None:
    """Scrape books.toscrape.com and record price and stock changes."""
    settings = get_settings()
    fetcher = PoliteFetcher(settings.scrape_user_agent, settings.scrape_delay_seconds)

    def progress(done: int) -> None:
        if done % 50 == 0:
            typer.echo(f"  {done} books...")

    run = run_scrape_job(open_db(settings), fetcher, start_url(settings), None, max_pages, progress)
    status = "complete" if run.complete else "partial"
    typer.echo(f"Run #{run.run_id}: {run.items} books ({status}), {len(run.changes)} changes")
    if run.errors:
        typer.echo(f"  {len(run.errors)} book pages could not be fetched")
    if run.note:
        typer.echo(f"  {run.note}")
    _print_changes(run.changes)
    _send_alert(notify, settings, run.changes)


@app.command("simulate-changes")
def simulate_changes(
    count: int = typer.Option(5, "--count", min=1, help="How many books to change."),
    seed: int | None = typer.Option(None, "--seed", help="Random seed, for repeatable demos."),
    notify: bool = typer.Option(False, "--notify", help="Send the changes to Telegram."),
) -> None:
    """Demo only: change a few prices and stock levels to show change alerts."""
    settings = get_settings()
    with open_db(settings)() as session:
        records = load_current_records(session)
        if not records:
            typer.echo("No books yet. Run `pipeline scrape` first.")
            raise typer.Exit(1)
        # Never stored as complete: a simulation must not become the baseline for
        # "new" or "removed" books.
        perturbed = perturb_records(records, min(count, len(records)), seed)
        run = apply_run(session, perturbed, source=SIMULATED_SOURCE, complete=False)
    typer.echo(
        f"Simulated run #{run.run_id}: {len(run.changes)} changes (simulation, not real price data)"
    )
    _print_changes(run.changes)
    _send_alert(notify, settings, run.changes, SIMULATION_HEADER)


def _llm_or_exit(settings: Settings) -> LLMClient:
    try:
        return get_llm(settings)
    except ConfigError as exc:
        typer.echo(str(exc))
        raise typer.Exit(1) from exc


def _extract_line(session: Session, file: Path, llm: LLMClient, settings: Settings) -> str:
    try:
        invoice, created = process_invoice(
            session, file.name, file.read_bytes(), llm, settings.invoice_fixtures_dir
        )
    except (InvalidPDFError, NoTextLayerError, LLMUnavailableError) as exc:
        return f"{file.name}: {exc}"
    except Exception as exc:  # one bad file must not stop a whole folder
        session.rollback()
        return f"{file.name}: extraction failed ({exc})"
    if not created:
        return f"{file.name}: already imported"
    status = (
        f"[NEEDS REVIEW: {'; '.join(invoice.review_reasons)}]" if invoice.needs_review else "[ok]"
    )
    return (
        f"{file.name}: {invoice.vendor_name} {invoice.invoice_number} "
        f"total {invoice.currency} {invoice.total} {status}"
    )


@app.command()
def extract(
    path: Annotated[
        Path, typer.Argument(exists=True, help="A PDF file, or a folder of PDF files.")
    ],
) -> None:
    """Extract invoice data from PDFs and store it."""
    settings = get_settings()
    llm = _llm_or_exit(settings)
    files = sorted(path.glob("*.pdf")) if path.is_dir() else [path]
    with open_db(settings)() as session:
        for file in files:
            typer.echo(_extract_line(session, file, llm, settings))


@app.command("eval-extraction")
def eval_extraction() -> None:
    """Compare LLM extraction with the known answers for the sample invoices."""
    settings = get_settings()
    llm = _llm_or_exit(settings)
    if not llm.supports_generation:
        typer.echo("eval-extraction needs a real LLM (set LLM_PROVIDER and its API key).")
        raise typer.Exit(1)
    fixtures = sorted(settings.invoice_fixtures_dir.glob("*.json"))
    exact = 0
    for path in fixtures:
        expected = InvoiceData.model_validate_json(path.read_text(encoding="utf-8"))
        pdf = path.parent.parent / f"{expected.invoice_number}.pdf"
        try:
            result = extract_invoice(pdf.read_bytes(), llm, settings.invoice_fixtures_dir)
        except Exception as exc:
            typer.echo(f"{expected.invoice_number}: extraction failed ({exc})")
            continue
        problems = compare_invoices(expected, result.data)
        if problems:
            typer.echo(f"{expected.invoice_number}: {'; '.join(problems)}")
        else:
            exact += 1
            typer.echo(f"{expected.invoice_number}: exact")
    typer.echo(f"{exact}/{len(fixtures)} invoices extracted exactly")


@app.command()
def search(
    query: Annotated[str, typer.Argument(help='For example: "poetry under 20 with 4+ stars".')],
) -> None:
    """Search the scraped catalog with a plain-English request."""
    settings = get_settings()
    llm = _llm_or_exit(settings)
    with open_db(settings)() as session:
        try:
            filters = parse_query(query, llm, list_categories(session))
        except LLMError as exc:
            typer.echo(str(exc))
            raise typer.Exit(1) from exc
        books = search_books(session, filters)
    if not books:
        typer.echo("No books match.")
    for book in books:
        typer.echo(f"£{book.price}  {'★' * book.rating}  {book.title} ({book.category})")
    used = filters.model_dump(exclude_none=True)
    typer.echo("Filters: " + (", ".join(f"{k}={v}" for k, v in used.items()) or "none"))


@app.command()
def ingest() -> None:
    """Index the handbook PDFs for question answering."""
    settings = get_settings()
    try:
        embeddings = get_embeddings(settings)
    except ConfigError as exc:
        typer.echo(str(exc))
        raise typer.Exit(1) from exc
    chunks = load_chunks(settings.handbook_dir)
    if embeddings is None:
        typer.echo(f"Keyword mode (no embeddings): {len(chunks)} chunks ready.")
        return
    name = collection_name(settings)
    count = VectorRetriever(embeddings, settings.data_dir / "chroma", name).index(chunks)
    typer.echo(f"Indexed {count} chunks into Chroma collection {name}.")


@app.command()
def ask(
    question: Annotated[str, typer.Argument(help="A question about the handbook.")],
) -> None:
    """Answer a question from the handbook, with sources."""
    settings = get_settings()
    llm = _llm_or_exit(settings)
    try:
        retriever = build_retriever(settings)
    except ConfigError as exc:
        typer.echo(str(exc))
        raise typer.Exit(1) from exc
    try:
        answer = answer_question(question, retriever, llm)
    except LLMError as exc:
        typer.echo(str(exc))
        raise typer.Exit(1) from exc
    typer.echo(answer.answer)
    if answer.sources:
        typer.echo("Sources:")
        for source in answer.sources:
            typer.echo(f"- {source.source} p.{source.page}")
    typer.echo(f"(mode: {answer.mode})")


class Dataset(StrEnum):
    books = "books"
    invoices = "invoices"


class ExportFormat(StrEnum):
    csv = "csv"
    xlsx = "xlsx"


@app.command()
def export(
    dataset: Annotated[Dataset, typer.Argument(help="What to export.")],
    fmt: Annotated[ExportFormat, typer.Option("--format", help="File format.")] = ExportFormat.csv,
    out: Annotated[Path | None, typer.Option("--out", help="Output file path.")] = None,
    query: Annotated[
        str | None, typer.Option("--query", help='Books only, e.g. "poetry under 20".')
    ] = None,
) -> None:
    """Export books or invoices to CSV or Excel."""
    settings = get_settings()
    with open_db(settings)() as session:
        if dataset is Dataset.books:
            filters = None
            if query:
                filters = parse_query(query, _llm_or_exit(settings), list_categories(session))
            rows, columns, sheet = book_rows(session, filters), BOOK_COLUMNS, "Books"
        else:
            if query:
                typer.echo("--query applies to books only; exporting all invoices.")
            rows, columns, sheet = invoice_rows(session), INVOICE_COLUMNS, "Invoices"
    if fmt is ExportFormat.csv:
        data = rows_to_csv(rows, columns)
    else:
        data = rows_to_xlsx(rows, columns, sheet)
    path = out or Path("exports") / f"{dataset.value}.{fmt.value}"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    typer.echo(f"Wrote {len(rows)} rows to {path}")


@app.command()
def serve(
    host: Annotated[str, typer.Option("--host", help="Use 0.0.0.0 inside Docker.")] = "127.0.0.1",
    port: Annotated[int, typer.Option("--port")] = 8000,
) -> None:
    """Run the REST API (docs at /docs)."""
    import uvicorn

    from pipeline.api.app import create_app

    uvicorn.run(create_app(get_settings()), host=host, port=port)


@app.command()
def bot() -> None:
    """Run the Telegram bot (polling mode)."""
    settings = get_settings()
    if not settings.telegram_bot_token:
        typer.echo("TELEGRAM_BOT_TOKEN is not set.")
        raise typer.Exit(1)
    if not settings.telegram_allowed_user_ids:
        typer.echo(
            "Warning: TELEGRAM_ALLOWED_USER_IDS is empty, so the bot refuses everyone. "
            "Message the bot once to see your user id."
        )
    from pipeline.bot.app import build_application

    configure_logging()
    typer.echo("Bot is running (polling). Press Ctrl+C to stop.")
    build_application(settings).run_polling()


@app.command()
def schedule(
    run_now: bool = typer.Option(False, "--run-now", help="Run one scrape right away first."),
) -> None:
    """Scrape every day at SCHEDULE_HOUR and send Telegram alerts for changes."""
    configure_logging()
    start_scheduler(get_settings(), run_now=run_now)
