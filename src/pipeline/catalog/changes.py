"""Compare two catalog snapshots, and make a simulated snapshot for demos."""

import random
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from decimal import ROUND_HALF_UP, Decimal
from typing import Literal

from pipeline.scraping.books import BookRecord

ChangeKind = Literal["price", "stock", "new", "removed"]


@dataclass(frozen=True)
class Snap:
    upc: str
    title: str
    price: Decimal
    stock_count: int


@dataclass(frozen=True)
class ChangeRecord:
    upc: str
    title: str
    kind: ChangeKind
    old_value: str | None
    new_value: str | None


def diff_snapshots(
    previous: Mapping[str, Snap] | None,
    current: Mapping[str, Snap],
    complete: bool,
    report_new: bool = True,
) -> list[ChangeRecord]:
    """Changes from previous to current.

    No previous snapshot means a first run: nothing is reported. Removals are only
    reported for a complete snapshot, because a partial one simply didn't look.
    """
    if previous is None:
        return []
    changes: list[ChangeRecord] = []
    for upc, now in current.items():
        before = previous.get(upc)
        if before is None:
            if report_new:
                changes.append(ChangeRecord(upc, now.title, "new", None, None))
            continue
        if now.price != before.price:
            changes.append(ChangeRecord(upc, now.title, "price", str(before.price), str(now.price)))
        if now.stock_count != before.stock_count:
            changes.append(
                ChangeRecord(upc, now.title, "stock", str(before.stock_count), str(now.stock_count))
            )
    if complete:
        for upc in sorted(set(previous) - set(current)):
            changes.append(ChangeRecord(upc, previous[upc].title, "removed", None, None))
    return changes


def perturb_records(
    records: Sequence[BookRecord], count: int, seed: int | None = None
) -> list[BookRecord]:
    """Copy of records where `count` books get a price cut or a stock change."""
    if count > len(records):
        raise ValueError(f"cannot change {count} books, only {len(records)} available")
    rng = random.Random(seed)
    out = list(records)
    for position, index in enumerate(rng.sample(range(len(records)), count)):
        book = out[index]
        if position % 2 == 0:
            new_price = (book.price * Decimal("0.85")).quantize(Decimal("0.01"), ROUND_HALF_UP)
            out[index] = replace(book, price=new_price)
        elif book.stock_count == 0:
            out[index] = replace(book, stock_count=5, in_stock=True)
        else:
            out[index] = replace(book, stock_count=0, in_stock=False)
    return out
