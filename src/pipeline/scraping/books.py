"""Parsers and the crawler for books.toscrape.com, a site built for scraping practice."""

import re
from collections.abc import Callable
from dataclasses import dataclass, field
from decimal import Decimal
from urllib.parse import urljoin

from bs4 import BeautifulSoup

from pipeline.scraping.fetch import Fetcher, FetchError

RATINGS = {"One": 1, "Two": 2, "Three": 3, "Four": 4, "Five": 5}
PRICE_RE = re.compile(r"\d+(?:\.\d+)?")
STOCK_RE = re.compile(r"\((\d+) available\)")


@dataclass(frozen=True)
class BookRecord:
    upc: str
    title: str
    category: str
    rating: int
    price: Decimal
    stock_count: int
    in_stock: bool
    description: str
    url: str


@dataclass(frozen=True)
class ListingPage:
    detail_urls: list[str]
    next_url: str | None


@dataclass
class ScrapeResult:
    records: list[BookRecord]
    complete: bool
    errors: list[str] = field(default_factory=list)


def parse_listing(html: str, page_url: str) -> ListingPage:
    soup = BeautifulSoup(html, "lxml")
    detail_urls = [urljoin(page_url, a["href"]) for a in soup.select("article.product_pod h3 a")]
    next_link = soup.select_one("li.next a")
    next_url = urljoin(page_url, next_link["href"]) if next_link else None
    return ListingPage(detail_urls, next_url)


def parse_detail(html: str, url: str) -> BookRecord:
    soup = BeautifulSoup(html, "lxml")
    main = soup.select_one("div.product_main")
    availability = main.select_one("p.availability").get_text(" ", strip=True)
    stock = STOCK_RE.search(availability)
    rating_classes = main.select_one("p.star-rating")["class"]
    crumbs = soup.select("ul.breadcrumb a")
    return BookRecord(
        upc=_table_value(soup, "UPC"),
        title=main.h1.get_text(strip=True),
        category=crumbs[2].get_text(strip=True) if len(crumbs) > 2 else "",
        rating=next((RATINGS[c] for c in rating_classes if c in RATINGS), 0),
        price=Decimal(PRICE_RE.search(main.select_one("p.price_color").get_text()).group()),
        stock_count=int(stock.group(1)) if stock else 0,
        in_stock=availability.lower().startswith("in stock"),
        description=_description(soup),
        url=url,
    )


def _table_value(soup: BeautifulSoup, header: str) -> str:
    for row in soup.select("table tr"):
        if row.th and row.th.get_text(strip=True) == header and row.td:
            return row.td.get_text(strip=True)
    return ""


def _description(soup: BeautifulSoup) -> str:
    anchor = soup.select_one("#product_description")
    paragraph = anchor.find_next_sibling("p") if anchor else None
    return paragraph.get_text(strip=True) if paragraph else ""


def scrape_books(
    fetcher: Fetcher,
    start_url: str,
    max_pages: int | None = None,
    progress: Callable[[int], None] | None = None,
) -> ScrapeResult:
    """Crawl listing pages from start_url, then every book's detail page."""
    records: list[BookRecord] = []
    errors: list[str] = []
    url: str | None = start_url
    pages_read = 0
    while url is not None and (max_pages is None or pages_read < max_pages):
        listing = parse_listing(fetcher.get(url), url)
        pages_read += 1
        for detail_url in listing.detail_urls:
            try:
                records.append(parse_detail(fetcher.get(detail_url), detail_url))
            except FetchError as exc:
                errors.append(f"{detail_url}: {exc}")
            if progress:
                progress(len(records) + len(errors))
        url = listing.next_url
    return ScrapeResult(records, complete=url is None and not errors, errors=errors)
