"""Save a catalog run (books, snapshots, changes) and read the catalog back."""

from collections.abc import Sequence
from dataclasses import dataclass, field

from sqlalchemy import select
from sqlalchemy.orm import Session

from pipeline.catalog.changes import ChangeRecord, Snap, diff_snapshots
from pipeline.db.models import Book, BookSnapshot, Change, ScrapeRun, utcnow
from pipeline.scraping.books import BookRecord


@dataclass
class RunResult:
    run_id: int
    items: int
    complete: bool
    changes: list[ChangeRecord]
    errors: list[str] = field(default_factory=list)  # detail pages that failed to load
    note: str | None = None  # why a crawl that looked complete was stored as partial


def _snap(record: BookRecord) -> Snap:
    return Snap(record.upc, record.title, record.price, record.stock_count)


def _previous_state(session: Session) -> tuple[dict[str, Snap] | None, bool]:
    """What the catalog looked like before this run, and whether a full run backs it.

    The state starts at the latest complete run and is updated by any partial runs
    after it, so a partial run never makes the next full run report false "new" books.
    """
    runs = session.scalars(select(ScrapeRun).order_by(ScrapeRun.id)).all()
    if not runs:
        return None, False
    complete_ids = [run.id for run in runs if run.complete]
    start_id = complete_ids[-1] if complete_ids else runs[0].id
    rows = session.execute(
        select(BookSnapshot, Book.title)
        .join(Book, Book.upc == BookSnapshot.upc)
        .where(BookSnapshot.run_id >= start_id)
        .order_by(BookSnapshot.run_id, BookSnapshot.id)
    ).all()
    state = {snap.upc: Snap(snap.upc, title, snap.price, snap.stock_count) for snap, title in rows}
    return state, bool(complete_ids)


SHRINK_LIMIT = 0.9


def looks_complete(session: Session, items: int) -> bool:
    """A "complete" crawl with no books, or far fewer than the last complete run, is far
    more likely a broken page than a catalog that really shrank."""
    if items == 0:
        return False
    last = session.scalar(
        select(ScrapeRun.items_count)
        .where(ScrapeRun.complete)
        .order_by(ScrapeRun.id.desc())
        .limit(1)
    )
    return last is None or items >= SHRINK_LIMIT * last


def _upsert_books(session: Session, records: Sequence[BookRecord]) -> None:
    existing = {book.upc: book for book in session.scalars(select(Book))}
    now = utcnow()
    for r in records:
        values = dict(
            title=r.title,
            category=r.category,
            rating=r.rating,
            price=r.price,
            stock_count=r.stock_count,
            in_stock=r.in_stock,
            description=r.description,
            url=r.url,
        )
        book = existing.get(r.upc)
        if book is None:
            book = Book(upc=r.upc, first_seen_at=now, updated_at=now, **values)
            session.add(book)
            existing[r.upc] = book
        else:
            for key, value in values.items():
                setattr(book, key, value)
            book.updated_at = now


def apply_run(
    session: Session, records: Sequence[BookRecord], source: str, complete: bool
) -> RunResult:
    """Store one run and return the changes it found."""
    unique = list({r.upc: r for r in records}.values())
    previous, has_full_baseline = _previous_state(session)
    current = {r.upc: _snap(r) for r in unique}
    changes = diff_snapshots(previous, current, complete, report_new=has_full_baseline)

    _upsert_books(session, unique)
    now = utcnow()
    run = ScrapeRun(
        source=source, started_at=now, finished_at=now, complete=complete, items_count=len(unique)
    )
    session.add(run)
    session.flush()
    session.add_all(
        BookSnapshot(
            run_id=run.id, upc=r.upc, price=r.price, stock_count=r.stock_count, in_stock=r.in_stock
        )
        for r in unique
    )
    session.add_all(
        Change(
            run_id=run.id,
            upc=c.upc,
            title=c.title,
            kind=c.kind,
            old_value=c.old_value,
            new_value=c.new_value,
            created_at=now,
        )
        for c in changes
    )
    session.commit()
    return RunResult(run.id, len(unique), complete, changes)


def load_current_records(session: Session) -> list[BookRecord]:
    books = session.scalars(select(Book).order_by(Book.upc))
    return [
        BookRecord(
            upc=b.upc,
            title=b.title,
            category=b.category,
            rating=b.rating,
            price=b.price,
            stock_count=b.stock_count,
            in_stock=b.in_stock,
            description=b.description,
            url=b.url,
        )
        for b in books
    ]


def latest_changes(session: Session, limit: int = 50) -> list[Change]:
    return list(session.scalars(select(Change).order_by(Change.id.desc()).limit(limit)))
