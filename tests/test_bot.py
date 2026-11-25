import asyncio
import json
from datetime import date
from decimal import Decimal
from types import SimpleNamespace

import httpx
import pytest
from typer.testing import CliRunner

from pipeline.bot.app import Handlers, build_application
from pipeline.bot.format import (
    format_answer,
    format_changes,
    format_invoice,
    is_authorized,
    truncate,
    unauthorized_message,
)
from pipeline.bot.notifier import TelegramNotifier, notifier_from_settings
from pipeline.catalog.changes import ChangeRecord
from pipeline.catalog.store import apply_run
from pipeline.cli import app
from pipeline.db.models import Invoice
from pipeline.llm.fake import FakeLLM
from pipeline.rag.answer import NO_ANSWER_TEXT, Answer, SourceRef
from tests.helpers import EXPECTED, HANDBOOK, rec


def test_large_change_set_fits_one_message():  # Review Focus 5
    changes = [
        ChangeRecord(f"u{i}", "A very long book title " * 3, "price", "10.00", "9.00")
        for i in range(300)
    ]
    msg = format_changes(changes)
    assert len(msg) <= 4096 and msg.startswith("300 changes:") and msg.endswith("…and 285 more")


def test_huge_titles_still_keep_the_more_line():  # Review Focus 5
    changes = [ChangeRecord(f"u{i}", "T" * 1000, "new", None, None) for i in range(20)]
    msg = format_changes(changes)
    assert len(msg) <= 4096 and msg.endswith("more")


def test_truncate_hard_limit():
    assert len(truncate("x" * 5000)) == 4096 and truncate("short") == "short"


def test_change_lines():
    def line(kind, old, new):
        return format_changes([ChangeRecord("u", "Book", kind, old, new)]).splitlines()[1]

    assert line("price", "10.00", "9.00") == "📉 Book: £10.00 → £9.00"
    assert line("price", "9.00", "10.00") == "📈 Book: £9.00 → £10.00"
    assert line("stock", "5", "0") == "📦 Book: stock 5 → 0"
    assert line("new", None, None) == "🆕 Book"
    assert line("removed", None, None) == "❌ Book (removed)"


def test_authorization():
    assert is_authorized(1, [1]) and not is_authorized(2, [1])
    assert not is_authorized(1, []) and not is_authorized(None, [1])


def test_unauthorized_message_shows_id():
    assert "123" in unauthorized_message(123)


def test_answer_lists_sources():
    a = Answer("30 days", [SourceRef("returns-policy.pdf", 1, "...")], "extractive")
    assert format_answer(a) == "30 days\n\nSources:\n📄 returns-policy.pdf p.1"
    assert format_answer(Answer(NO_ANSWER_TEXT, [], "no_answer")) == NO_ANSWER_TEXT


def test_format_invoice():
    invoice = Invoice(
        vendor_name="Inkwell Stationery Co",
        invoice_number="INV-2026-0102",
        invoice_date=date(2026, 1, 19),
        currency="GBP",
        total=Decimal("60.60"),
        review_reasons=[],
        needs_review=False,
    )
    assert format_invoice(invoice, duplicate=False) == (
        "Inkwell Stationery Co · INV-2026-0102 · 2026-01-19\nTotal: GBP 60.60\n✅ Checks passed"
    )
    invoice.needs_review, invoice.review_reasons = True, ["Bad total"]
    assert format_invoice(invoice, duplicate=True).startswith("Already imported.\n")
    assert format_invoice(invoice, duplicate=True).endswith("⚠️ Needs review:\n- Bad total")


def test_notifier_posts_message():
    seen = []

    def handler(request):
        seen.append((request.url.path, json.loads(request.content)))
        return httpx.Response(200, json={"ok": True})

    client = httpx.Client(transport=httpx.MockTransport(handler))
    TelegramNotifier("token", 42, client=client).send("hi")
    assert seen == [
        ("/bottoken/sendMessage", {"chat_id": 42, "text": "hi", "disable_web_page_preview": True})
    ]


def test_notifier_error_does_not_leak_the_token():
    def handler(request):
        return httpx.Response(401, json={"ok": False, "description": "Unauthorized"})

    client = httpx.Client(transport=httpx.MockTransport(handler))
    with pytest.raises(RuntimeError) as error:
        TelegramNotifier("secret-token", 42, client=client).send("hi")
    assert "401" in str(error.value) and "secret-token" not in str(error.value)


def test_notifier_from_settings_needs_token_and_chat(settings):
    assert notifier_from_settings(settings) is None
    assert notifier_from_settings(settings.model_copy(update={"telegram_bot_token": "t"})) is None
    both = settings.model_copy(update={"telegram_bot_token": "t", "telegram_alert_chat_id": 7})
    assert isinstance(notifier_from_settings(both), TelegramNotifier)


def test_build_application_registers_handlers(settings):
    application = build_application(settings.model_copy(update={"telegram_bot_token": "123:abc"}))
    assert len(application.handlers[0]) >= 6


class StubMessage:
    def __init__(self, text="", document=None):
        self.text = text
        self.document = document
        self.replies: list[str] = []

    async def reply_text(self, text, **kwargs):
        self.replies.append(text)


def make_update(user_id, text=""):
    message = StubMessage(text)
    return SimpleNamespace(
        effective_user=SimpleNamespace(id=user_id),
        effective_message=message,
        message=message,
    )


@pytest.fixture
def handlers(settings, session):
    apply_run(session, [rec("p1", "12.00", category="Poetry")], "test", True)
    s = settings.model_copy(
        update={
            "telegram_allowed_user_ids": [1],
            "handbook_dir": HANDBOOK,
            "invoice_fixtures_dir": EXPECTED,
        }
    )
    return Handlers(s, llm=FakeLLM())


def test_unauthorized_user_is_refused(handlers):
    update = make_update(99, "/search poetry")
    asyncio.run(handlers.search(update, SimpleNamespace(args=["poetry"])))
    assert update.message.replies == [unauthorized_message(99)]


def test_search_and_question_handlers(handlers):
    search = make_update(1)
    asyncio.run(handlers.search(search, SimpleNamespace(args=["poetry", "under", "20"])))
    assert "Book p1 (Poetry)" in search.message.replies[0]
    question = make_update(1, "How many days do I have to return a book?")
    asyncio.run(handlers.text(question, SimpleNamespace(args=None)))
    assert "📄 returns-policy.pdf p.1" in question.message.replies[0]


def test_changes_handler_without_changes(handlers):
    update = make_update(1)
    asyncio.run(handlers.changes(update, SimpleNamespace(args=[])))
    assert update.message.replies[0].startswith("No changes recorded yet.")


def test_cli_bot_needs_token(cli_env):
    result = CliRunner().invoke(app, ["bot"])
    assert result.exit_code == 1 and "TELEGRAM_BOT_TOKEN is not set." in result.output


def test_logging_setup_hides_request_urls_with_the_token():
    import logging

    from pipeline.cli import configure_logging

    configure_logging()
    assert logging.getLogger("httpx").getEffectiveLevel() >= logging.WARNING


SORRY = "Sorry, something went wrong. Please try again."


def test_unexpected_errors_get_a_polite_reply(handlers):
    class BrokenRetriever:
        def retrieve(self, question, k=4):
            raise RuntimeError("index corrupted")

    h = Handlers(handlers.settings, llm=FakeLLM(), retriever=BrokenRetriever())
    update = make_update(1, "How many days do I have to return a book?")
    asyncio.run(h.text(update, SimpleNamespace(args=None)))
    assert update.message.replies == [SORRY]


def test_document_download_failure_gets_a_reply(handlers):
    class Document:
        file_size = 10
        file_name = "x.pdf"

        async def get_file(self):
            raise RuntimeError("network down")

    update = make_update(1)
    update.message.document = Document()
    asyncio.run(handlers.document(update, SimpleNamespace(args=None)))
    assert update.message.replies == [SORRY]


def test_bot_changes_mark_simulated_ones(handlers, session):
    apply_run(session, [rec("p1", "9.00", category="Poetry")], "simulated", False)
    update = make_update(1)
    asyncio.run(handlers.changes(update, SimpleNamespace(args=[])))
    assert "📉 Book p1: £12.00 → £9.00 (simulated)" in update.message.replies[0]
