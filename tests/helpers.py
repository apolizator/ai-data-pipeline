"""Shared test helpers: saved HTML fixtures, a fake fetcher and HTML builders."""

import re
from decimal import Decimal
from pathlib import Path

import pdfplumber

from pipeline.scraping.books import BookRecord
from pipeline.scraping.fetch import FetchError

ROOT = Path(__file__).parent.parent
FIXTURES = Path(__file__).parent / "fixtures" / "books"
EXPECTED = ROOT / "sample_data" / "invoices" / "expected"
INVOICES = ROOT / "sample_data" / "invoices"
HANDBOOK = ROOT / "sample_data" / "handbook"


def read_fixture(name: str) -> str:
    return (FIXTURES / name).read_text(encoding="utf-8")


def pdf_text(path: Path) -> str:
    with pdfplumber.open(path) as pdf:
        return "\n".join(page.extract_text() or "" for page in pdf.pages)


def make_text_pdf(text: str) -> bytes:
    from fpdf import FPDF

    pdf = FPDF()
    pdf.add_page()
    pdf.set_font("Helvetica", size=12)
    pdf.multi_cell(0, 8, text)
    return bytes(pdf.output())


def make_blank_pdf() -> bytes:
    from fpdf import FPDF

    pdf = FPDF()
    pdf.add_page()
    return bytes(pdf.output())


def read_pdf(invoice_number: str) -> bytes:
    return (INVOICES / f"{invoice_number}.pdf").read_bytes()


def load_expected(invoice_number: str):
    from pipeline.extraction.schemas import InvoiceData

    return InvoiceData.model_validate_json((EXPECTED / f"{invoice_number}.json").read_text())


def rec(upc, price="10.00", stock=5, title=None, category="Poetry", rating=3) -> BookRecord:
    return BookRecord(
        upc=upc,
        title=title or f"Book {upc}",
        category=category,
        rating=rating,
        price=Decimal(price),
        stock_count=stock,
        in_stock=stock > 0,
        description="",
        url=f"https://books.toscrape.com/catalogue/{upc}/index.html",
    )


class FakeFetcher:
    """Serves pages from a dict; unknown URLs raise FetchError like a 404 would."""

    def __init__(self, pages: dict[str, str]):
        self.pages = pages
        self.calls: list[str] = []

    def get(self, url: str) -> str:
        self.calls.append(url)
        if url not in self.pages:
            raise FetchError(f"404 for {url}")
        return self.pages[url]


def make_detail_html(
    upc,
    title,
    price="51.77",
    stock=22,
    rating_word="Three",
    category="Poetry",
    description=True,
) -> str:
    html = read_fixture("detail-light-in-the-attic.html")
    html = html.replace("a897fe39b1053632", upc)
    html = html.replace("A Light in the Attic", title)
    html = html.replace("£51.77", f"£{price}")
    html = html.replace("star-rating Three", f"star-rating {rating_word}")
    html = html.replace(">Poetry<", f">{category}<")
    if stock == 0:
        html = html.replace("In stock (22 available)", "Out of stock")
    else:
        html = html.replace("(22 available)", f"({stock} available)")
    if not description:
        html = re.sub(r'<div id="product_description".*?</div>\s*<p>.*?</p>', "", html, flags=re.S)
    return html


def make_listing_html(detail_hrefs: list[str], next_href: str | None) -> str:
    pods = "".join(
        f'<article class="product_pod"><h3><a href="{href}">book</a></h3></article>'
        for href in detail_hrefs
    )
    pager = f'<ul class="pager"><li class="next"><a href="{next_href}">next</a></li></ul>'
    return f"<html><body>{pods}{pager if next_href else ''}</body></html>"
