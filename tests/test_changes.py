import pytest

from pipeline.catalog.changes import Snap, diff_snapshots, perturb_records
from tests.helpers import rec


def snaps(records) -> dict[str, Snap]:
    return {r.upc: Snap(r.upc, r.title, r.price, r.stock_count) for r in records}


def test_no_previous_snapshot_gives_no_changes():
    assert diff_snapshots(None, snaps([rec("a"), rec("b")]), complete=True) == []


def test_removed_only_reported_for_complete_snapshots():
    previous = snaps([rec("a"), rec("b")])
    assert diff_snapshots(previous, snaps([rec("a")]), complete=False) == []
    removed = diff_snapshots(previous, snaps([rec("a")]), complete=True)
    assert [(c.upc, c.kind, c.old_value, c.new_value) for c in removed] == [
        ("b", "removed", None, None)
    ]


def test_new_books_can_be_left_out_without_a_baseline():
    previous = snaps([rec("a")])
    assert diff_snapshots(previous, snaps([rec("a"), rec("b")]), True, report_new=False) == []


def test_perturb_changes_exactly_count_books():
    recs = [rec(str(i)) for i in range(20)]
    out = perturb_records(recs, 5, seed=1)
    assert len(diff_snapshots(snaps(recs), snaps(out), True)) == 5
    assert out == perturb_records(recs, 5, seed=1)


def test_perturb_restocks_books_that_were_out_of_stock():
    out = perturb_records([rec("a", stock=0), rec("b", stock=0)], 2, seed=3)
    assert sorted(r.stock_count for r in out) == [0, 5]
    assert all(r.in_stock == (r.stock_count > 0) for r in out)


def test_perturb_more_books_than_available_raises():
    with pytest.raises(ValueError):
        perturb_records([rec("a")], 2)
