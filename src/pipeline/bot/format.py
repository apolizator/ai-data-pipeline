"""Plain-text messages for Telegram (no parse_mode, so nothing needs escaping)."""

from collections.abc import Collection, Sequence
from decimal import Decimal

from pipeline.catalog.changes import ChangeRecord
from pipeline.db.models import Book, Change, Invoice
from pipeline.rag.answer import Answer

MAX_MESSAGE = 4096


def truncate(text: str, limit: int = MAX_MESSAGE) -> str:
    return text if len(text) <= limit else text[: limit - 1] + "…"


def format_books(books: Sequence[Book]) -> str:
    if not books:
        return "No books match."
    lines = [f"£{b.price}  {'★' * b.rating}  {b.title} ({b.category})" for b in books]
    return truncate("\n".join(lines))


def _change_line(change: ChangeRecord | Change) -> str:
    if change.kind == "price":
        arrow = "📉" if Decimal(change.new_value) < Decimal(change.old_value) else "📈"
        return f"{arrow} {change.title}: £{change.old_value} → £{change.new_value}"
    if change.kind == "stock":
        return f"📦 {change.title}: stock {change.old_value} → {change.new_value}"
    if change.kind == "new":
        return f"🆕 {change.title}"
    return f"❌ {change.title} (removed)"


def format_changes(
    changes: Sequence[ChangeRecord | Change], limit: int = 15, header: str | None = None
) -> str:
    """One message, whatever the number of changes: lines are dropped, never the count."""
    total = len(changes)
    lines = [
        _change_line(change) + (" (simulated)" if getattr(change, "simulated", False) else "")
        for change in changes[:limit]
    ]
    while True:
        hidden = total - len(lines)
        parts = [*([header] if header else []), f"{total} changes:", *lines]
        if hidden:
            parts.append(f"…and {hidden} more")
        text = "\n".join(parts)
        if len(text) <= MAX_MESSAGE or not lines:
            return truncate(text)
        lines.pop()


def format_answer(answer: Answer) -> str:
    if answer.mode == "no_answer" or not answer.sources:
        return truncate(answer.answer)
    sources = "\n".join(f"📄 {s.source} p.{s.page}" for s in answer.sources)
    return truncate(f"{answer.answer}\n\nSources:\n{sources}")


def format_invoice(invoice: Invoice, duplicate: bool) -> str:
    text = (
        f"{invoice.vendor_name} · {invoice.invoice_number} · {invoice.invoice_date}\n"
        f"Total: {invoice.currency} {invoice.total}"
    )
    if invoice.needs_review:
        text += "\n⚠️ Needs review:\n- " + "\n- ".join(invoice.review_reasons)
    else:
        text += "\n✅ Checks passed"
    if duplicate:
        text = "Already imported.\n" + text
    return truncate(text)


def is_authorized(user_id: int | None, allowed: Collection[int]) -> bool:
    """An empty allow-list lets nobody in."""
    return user_id is not None and user_id in allowed


def unauthorized_message(user_id: int | None) -> str:
    return (
        f"Not authorized. Your Telegram user id is {user_id}. "
        "Add it to TELEGRAM_ALLOWED_USER_IDS to use this bot."
    )
