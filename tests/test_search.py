import pytest
from typer.testing import CliRunner

from pipeline.catalog.search import (
    SearchFilters,
    list_categories,
    normalize_category,
    parse_query,
    parse_query_keywords,
    search_books,
)
from pipeline.catalog.store import apply_run
from pipeline.cli import app
from pipeline.llm.fake import FakeLLM
from tests.conftest import StubLLM
from tests.helpers import rec

CATS = ["Mystery", "Poetry", "Science", "Science Fiction", "History"]


@pytest.mark.parametrize(
    "q,expected",
    [
        (
            "mystery books under 20 with 5 stars",
            SearchFilters(category="Mystery", max_price=20, min_rating=5),
        ),
        ("science fiction over £50", SearchFilters(category="Science Fiction", min_price=50)),
        (
            "poetry in stock 3+ stars",
            SearchFilters(category="Poetry", min_rating=3, in_stock=True),
        ),
        ("mysteries below 15.5", SearchFilters(category="Mystery", max_price=15.5)),
        ("history with four stars", SearchFilters(category="History", min_rating=4)),
        ("something nice", SearchFilters()),
    ],
)
def test_keyword_parser(q, expected):
    assert parse_query_keywords(q, CATS) == expected


def test_normalize_category():
    assert normalize_category("science fiction", CATS) == "Science Fiction"
    assert normalize_category("Cooking", CATS) is None
    assert normalize_category(None, CATS) is None


def test_llm_path_normalizes_category():
    mystery = StubLLM(extract_result=SearchFilters(category="mystery"))
    assert parse_query("x", mystery, CATS).category == "Mystery"
    cooking = StubLLM(extract_result=SearchFilters(category="Cooking"))
    assert parse_query("x", cooking, CATS).category is None
    assert "Science Fiction" in mystery.calls[0]["instructions"]


def test_fake_llm_uses_keywords():
    assert parse_query("poetry under 10", FakeLLM(), CATS).max_price == 10


def test_rating_outside_1_to_5_is_rejected():
    with pytest.raises(ValueError):
        SearchFilters(min_rating=6)


def seed(session):
    apply_run(
        session,
        [
            rec("a", "25.00", category="Poetry", rating=5),
            rec("b", "12.00", category="Poetry", rating=5),
            rec("c", "8.00", category="History", rating=5),
            rec("d", "9.00", category="Poetry", rating=2),
            rec("e", "11.00", stock=0, category="Poetry", rating=5),
        ],
        "test",
        True,
    )


def test_search_books_filters_and_orders(session):
    seed(session)
    got = search_books(session, SearchFilters(category="Poetry", min_rating=4))
    assert [b.upc for b in got] == ["e", "b", "a"]
    in_stock = search_books(session, SearchFilters(category="Poetry", min_rating=4, in_stock=True))
    assert [b.upc for b in in_stock] == ["b", "a"]
    assert [b.upc for b in search_books(session, SearchFilters(max_price=10), limit=1)] == ["c"]
    assert len(search_books(session, SearchFilters(), limit=None)) == 5


def test_list_categories(session):
    seed(session)
    assert list_categories(session) == ["History", "Poetry"]


def test_cli_search(cli_env, session):
    seed(session)
    result = CliRunner().invoke(app, ["search", "poetry under 20 with 5 stars"])
    assert result.exit_code == 0, result.output
    assert "£12.00  ★★★★★  Book b (Poetry)" in result.output
    assert "Book a" not in result.output and "Filters:" in result.output
