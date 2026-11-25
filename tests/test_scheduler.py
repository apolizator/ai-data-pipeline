from typer.testing import CliRunner

from pipeline.catalog.changes import ChangeRecord
from pipeline.catalog.store import apply_run
from pipeline.cli import app
from pipeline.scheduler import build_scheduler, notify_changes, run_scrape_job
from tests.helpers import FakeFetcher, make_detail_html, make_listing_html, rec

BASE = "https://books.toscrape.com/catalogue/"
START = BASE + "page-1.html"


def site(price_a="51.77") -> dict[str, str]:
    """Two listing pages and three books."""
    return {
        BASE + "page-1.html": make_listing_html(["a/index.html", "b/index.html"], "page-2.html"),
        BASE + "page-2.html": make_listing_html(["c/index.html"], None),
        BASE + "a/index.html": make_detail_html("a", "Book A", price=price_a),
        BASE + "b/index.html": make_detail_html("b", "Book B"),
        BASE + "c/index.html": make_detail_html("c", "Book C"),
    }


site_v1 = site()
site_v2 = site(price_a="40.00")


class RecordingNotifier:
    def __init__(self, fail=False):
        self.sent: list[str] = []
        self.fail = fail

    def send(self, text):
        if self.fail:
            raise RuntimeError("Telegram is down")
        self.sent.append(text)


def test_first_job_sends_nothing(session_factory):
    n = RecordingNotifier()
    run = run_scrape_job(session_factory, FakeFetcher(site_v1), START, n)
    assert n.sent == [] and run.items == 3 and run.complete


def test_price_change_sends_one_alert(session_factory):
    n = RecordingNotifier()
    run_scrape_job(session_factory, FakeFetcher(site_v1), START, n)
    run_scrape_job(session_factory, FakeFetcher(site_v2), START, n)
    assert len(n.sent) == 1 and "📉 Book A: £51.77 → £40.00" in n.sent[0]


def test_partial_job_after_full_sends_nothing(session_factory):  # Review Focus 1
    n = RecordingNotifier()
    run_scrape_job(session_factory, FakeFetcher(site_v1), START, n)
    run_scrape_job(session_factory, FakeFetcher(site_v1), START, n, max_pages=1)
    assert n.sent == []


def test_full_job_after_partial_job_sends_nothing(session_factory):  # Review Focus 1
    n = RecordingNotifier()
    run_scrape_job(session_factory, FakeFetcher(site_v1), START, n)
    run_scrape_job(session_factory, FakeFetcher(site_v1), START, n, max_pages=1)
    run_scrape_job(session_factory, FakeFetcher(site_v1), START, n)
    assert n.sent == []


def test_notify_changes_rules():
    change = ChangeRecord("a", "Book A", "stock", "5", "0")
    assert notify_changes(None, [change]) is False
    assert notify_changes(RecordingNotifier(), []) is False
    assert notify_changes(RecordingNotifier(), [change]) is True
    assert notify_changes(RecordingNotifier(fail=True), [change]) is False


def test_scheduler_runs_daily_at_the_configured_hour(settings):
    scheduler = build_scheduler(settings.model_copy(update={"schedule_hour": 6}), job=lambda: None)
    (job,) = scheduler.get_jobs()
    fields = {f.name: str(f) for f in job.trigger.fields}
    assert fields["hour"] == "6" and fields["minute"] == "0"
    assert str(job.trigger.timezone) == "UTC"


def test_cli_simulate_notify_without_telegram_warns(cli_env, session):
    apply_run(session, [rec(str(i)) for i in range(5)], "test", True)
    r = CliRunner().invoke(app, ["simulate-changes", "--count", "2", "--notify"])
    assert r.exit_code == 0 and "Telegram not configured; skipping alert" in r.output


def test_cli_scrape_uses_the_job_and_notify_flag(cli_env, monkeypatch):
    monkeypatch.setattr("pipeline.cli.PoliteFetcher", lambda *args, **kwargs: FakeFetcher(site_v1))
    r = CliRunner().invoke(app, ["scrape", "--notify"])
    assert r.exit_code == 0, r.output
    assert "Run #1: 3 books (complete), 0 changes" in r.output
    assert "Telegram not configured; skipping alert" in r.output


def test_simulation_after_a_partial_scrape_does_not_flood_new(cli_env, monkeypatch):  # RF 1
    monkeypatch.setattr("pipeline.cli.PoliteFetcher", lambda *args, **kwargs: FakeFetcher(site_v1))
    runner = CliRunner()
    assert runner.invoke(app, ["scrape", "--max-pages", "1"]).exit_code == 0
    assert (
        "2 changes"
        in runner.invoke(app, ["simulate-changes", "--count", "2", "--seed", "1"]).output
    )
    full = runner.invoke(app, ["scrape"])
    assert "Run #3: 3 books (complete), 2 changes" in full.output, full.output


def test_empty_crawl_after_full_run_is_partial_and_sends_nothing(session_factory):  # RF 1
    n = RecordingNotifier()
    run_scrape_job(session_factory, FakeFetcher(site_v1), START, n)
    run = run_scrape_job(
        session_factory, FakeFetcher({START: make_listing_html([], None)}), START, n
    )
    assert not run.complete and run.note and n.sent == []
    run_scrape_job(session_factory, FakeFetcher(site_v1), START, n)
    assert n.sent == []


def test_much_smaller_crawl_is_treated_as_partial(session_factory):  # RF 1
    n = RecordingNotifier()
    run_scrape_job(session_factory, FakeFetcher(site_v1), START, n)
    smaller = site_v1 | {START: make_listing_html(["a/index.html", "b/index.html"], None)}
    run = run_scrape_job(session_factory, FakeFetcher(smaller), START, n)
    assert not run.complete and n.sent == []


def test_simulated_alert_is_labelled(cli_env, session, monkeypatch):
    apply_run(session, [rec(str(i)) for i in range(5)], "test", True)
    n = RecordingNotifier()
    monkeypatch.setattr("pipeline.cli.notifier_from_settings", lambda settings: n)
    r = CliRunner().invoke(app, ["simulate-changes", "--count", "2", "--seed", "1", "--notify"])
    assert r.exit_code == 0 and n.sent[0].startswith("🧪 Simulation, not real price data")
