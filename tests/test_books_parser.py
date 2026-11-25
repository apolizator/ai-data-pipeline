from decimal import Decimal

from pipeline.scraping.books import parse_detail, parse_listing, scrape_books
from tests.helpers import FakeFetcher, make_detail_html, make_listing_html, read_fixture

BASE = "https://books.toscrape.com/catalogue/"
URL = BASE + "a-light-in-the-attic_1000/index.html"


def site_pages() -> dict[str, str]:
    """page-1 links books a and b and has a next page; page-2 links book c and is the last."""
    return {
        BASE + "page-1.html": make_listing_html(
            ["book-a/index.html", "book-b/index.html"], "page-2.html"
        ),
        BASE + "page-2.html": make_listing_html(["book-c/index.html"], None),
        BASE + "book-a/index.html": make_detail_html("a", "Book A"),
        BASE + "book-b/index.html": make_detail_html("b", "Book B"),
        BASE + "book-c/index.html": make_detail_html("c", "Book C"),
    }


def test_parse_listing_first_page():
    page = parse_listing(read_fixture("page-1.html"), BASE + "page-1.html")
    assert len(page.detail_urls) == 20
    assert page.detail_urls[0] == BASE + "a-light-in-the-attic_1000/index.html"
    assert page.next_url == BASE + "page-2.html"


def test_parse_listing_last_page_has_no_next():
    assert parse_listing(read_fixture("page-50.html"), BASE + "page-50.html").next_url is None


def test_parse_detail_light_in_the_attic():
    b = parse_detail(read_fixture("detail-light-in-the-attic.html"), URL)
    assert (b.upc, b.title, b.category, b.rating) == (
        "a897fe39b1053632",
        "A Light in the Attic",
        "Poetry",
        3,
    )
    assert b.price == Decimal("51.77") and b.stock_count == 22 and b.in_stock
    assert b.description.startswith("It's hard to imagine a world without A Light in the Attic")
    assert b.url == URL


def test_price_with_mojibake_pound_sign():
    html = read_fixture("detail-light-in-the-attic.html").replace("£51.77", "Â£51.77")
    assert parse_detail(html, URL).price == Decimal("51.77")


def test_missing_description_gives_empty_string():
    html = make_detail_html("x1", "No Desc", description=False)
    assert parse_detail(html, URL).description == ""


def test_out_of_stock():
    b = parse_detail(make_detail_html("x2", "Gone", stock=0), URL)
    assert b.stock_count == 0 and not b.in_stock


def test_scrape_follows_next_and_respects_max_pages():
    full = scrape_books(FakeFetcher(site_pages()), BASE + "page-1.html")
    assert len(full.records) == 3 and full.complete
    limited = scrape_books(FakeFetcher(site_pages()), BASE + "page-1.html", max_pages=1)
    assert len(limited.records) == 2 and not limited.complete


def test_failed_detail_page_is_recorded_and_run_is_incomplete():
    pages = site_pages()
    del pages[BASE + "book-b/index.html"]
    r = scrape_books(FakeFetcher(pages), BASE + "page-1.html")
    assert len(r.records) == 2 and not r.complete and len(r.errors) == 1
