"""The daily scrape job and its Telegram alert."""

import logging
from collections.abc import Callable, Sequence
from datetime import datetime
from urllib.parse import urljoin
from zoneinfo import ZoneInfo

from apscheduler.schedulers.blocking import BlockingScheduler
from apscheduler.triggers.cron import CronTrigger
from sqlalchemy.orm import Session, sessionmaker

from pipeline.bot.format import format_changes
from pipeline.bot.notifier import TelegramNotifier, notifier_from_settings
from pipeline.catalog.changes import ChangeRecord
from pipeline.catalog.store import RunResult, apply_run, looks_complete
from pipeline.config import Settings
from pipeline.db.session import open_db
from pipeline.scraping.books import scrape_books
from pipeline.scraping.fetch import Fetcher, PoliteFetcher

log = logging.getLogger(__name__)

SCRAPE_SOURCE = "books.toscrape.com"


def notify_changes(
    notifier: TelegramNotifier | None,
    changes: Sequence[ChangeRecord],
    header: str | None = None,
) -> bool:
    """Send one alert when there is something to say. A failed send is logged, not raised."""
    if notifier is None or not changes:
        return False
    try:
        notifier.send(format_changes(changes, header=header))
    except Exception:
        log.exception("Could not send the Telegram alert")
        return False
    return True


def run_scrape_job(
    session_factory: sessionmaker[Session],
    fetcher: Fetcher,
    start_url: str,
    notifier: TelegramNotifier | None,
    max_pages: int | None = None,
    progress: Callable[[int], None] | None = None,
) -> RunResult:
    result = scrape_books(fetcher, start_url, max_pages=max_pages, progress=progress)
    with session_factory() as session:
        complete = result.complete and looks_complete(session, len(result.records))
        run = apply_run(session, result.records, SCRAPE_SOURCE, complete)
    run.errors = result.errors
    if result.complete and not complete:
        run.note = (
            f"Only {run.items} books found, far fewer than the last full scan, so this run "
            "is stored as partial and nothing is reported as removed."
        )
    notify_changes(notifier, run.changes)
    return run


def start_url(settings: Settings) -> str:
    return urljoin(settings.scrape_base_url, "catalogue/page-1.html")


def build_scheduler(settings: Settings, job: Callable[[], None]) -> BlockingScheduler:
    scheduler = BlockingScheduler(timezone=settings.schedule_timezone)
    trigger = CronTrigger(
        hour=settings.schedule_hour, minute=0, timezone=settings.schedule_timezone
    )
    scheduler.add_job(
        job, trigger, id="daily-scrape", max_instances=1, coalesce=True, misfire_grace_time=3600
    )
    return scheduler


def start_scheduler(settings: Settings, run_now: bool = False) -> None:
    """Scrape every day at schedule_hour and alert on changes. Blocks until stopped."""
    sessions = open_db(settings)
    notifier = notifier_from_settings(settings)

    def job() -> None:
        fetcher = PoliteFetcher(settings.scrape_user_agent, settings.scrape_delay_seconds)
        try:
            run = run_scrape_job(sessions, fetcher, start_url(settings), notifier)
        except Exception:
            log.exception("Scheduled scrape failed")
            return
        status = "complete" if run.complete else "partial"
        log.info(
            "Run #%s: %s books (%s), %s changes", run.run_id, run.items, status, len(run.changes)
        )
        if run.note:
            log.warning(run.note)

    if run_now:
        job()
    scheduler = build_scheduler(settings, job)
    trigger = scheduler.get_jobs()[0].trigger
    now = datetime.now(ZoneInfo(settings.schedule_timezone))
    log.info("Next scrape at %s", trigger.get_next_fire_time(None, now))
    if notifier is None:
        log.info("Telegram alerts are off (set TELEGRAM_BOT_TOKEN and TELEGRAM_ALERT_CHAT_ID).")
    scheduler.start()
