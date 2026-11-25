"""Turn a shopper's sentence into filters, then search the catalog."""

import re
from collections.abc import Sequence
from decimal import Decimal

from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from pipeline.db.models import Book
from pipeline.llm.base import LLMClient

MAX_PRICE_RE = re.compile(
    r"(?:under|below|less than|cheaper than|<)\s*£?\s*(\d+(?:\.\d+)?)", re.IGNORECASE
)
MIN_PRICE_RE = re.compile(r"(?:over|above|more than|>)\s*£?\s*(\d+(?:\.\d+)?)", re.IGNORECASE)
RATING_DIGIT_RE = re.compile(r"([1-5])\s*\+?\s*-?\s*stars?", re.IGNORECASE)
RATING_WORD_RE = re.compile(r"\b(one|two|three|four|five)[\s-]*stars?\b", re.IGNORECASE)
RATING_WORDS = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5}


class SearchFilters(BaseModel):
    category: str | None = Field(default=None, description="Book category, or null.")
    min_price: float | None = Field(default=None, description="Lowest price in GBP, or null.")
    max_price: float | None = Field(default=None, description="Highest price in GBP, or null.")
    min_rating: int | None = Field(
        default=None, ge=1, le=5, description="Minimum star rating from 1 to 5, or null."
    )
    in_stock: bool | None = Field(
        default=None, description="True if the shopper wants books in stock, otherwise null."
    )


def list_categories(session: Session) -> list[str]:
    return list(session.scalars(select(Book.category).distinct().order_by(Book.category)))


def normalize_category(value: str | None, categories: Sequence[str]) -> str | None:
    if not value:
        return None
    wanted = value.strip().lower()
    return next((c for c in categories if c.lower() == wanted), None)


def _category_forms(name: str) -> list[str]:
    lower = name.lower()
    forms = [lower, lower + "s"]
    if lower.endswith("y"):
        forms.append(lower[:-1] + "ies")
    return forms


def _find_category(query: str, categories: Sequence[str]) -> str | None:
    for name in sorted(categories, key=len, reverse=True):
        forms = "|".join(re.escape(form) for form in _category_forms(name))
        if re.search(rf"\b(?:{forms})\b", query, re.IGNORECASE):
            return name
    return None


def parse_query_keywords(query: str, categories: Sequence[str]) -> SearchFilters:
    """The offline parser: a few patterns cover the common ways people ask."""
    max_price = MAX_PRICE_RE.search(query)
    min_price = MIN_PRICE_RE.search(query)
    rating_digit = RATING_DIGIT_RE.search(query)
    rating_word = RATING_WORD_RE.search(query)
    if rating_digit:
        min_rating = int(rating_digit.group(1))
    elif rating_word:
        min_rating = RATING_WORDS[rating_word.group(1).lower()]
    else:
        min_rating = None
    return SearchFilters(
        category=_find_category(query, categories),
        min_price=float(min_price.group(1)) if min_price else None,
        max_price=float(max_price.group(1)) if max_price else None,
        min_rating=min_rating,
        in_stock=True if re.search(r"\bin stock\b", query, re.IGNORECASE) else None,
    )


def parse_query(query: str, llm: LLMClient, categories: Sequence[str]) -> SearchFilters:
    if not llm.supports_generation:
        return parse_query_keywords(query, categories)
    instructions = (
        "Convert the shopper's request into search filters. "
        f"Known categories: {', '.join(categories)}. Use null for anything not mentioned."
    )
    filters = llm.extract(query, SearchFilters, instructions)
    return filters.model_copy(update={"category": normalize_category(filters.category, categories)})


def search_books(session: Session, filters: SearchFilters, limit: int | None = 20) -> list[Book]:
    stmt = select(Book)
    if filters.category is not None:
        stmt = stmt.where(Book.category == filters.category)
    if filters.min_price is not None:
        stmt = stmt.where(Book.price >= Decimal(str(filters.min_price)))
    if filters.max_price is not None:
        stmt = stmt.where(Book.price <= Decimal(str(filters.max_price)))
    if filters.min_rating is not None:
        stmt = stmt.where(Book.rating >= filters.min_rating)
    if filters.in_stock is not None:
        stmt = stmt.where(Book.in_stock == filters.in_stock)
    stmt = stmt.order_by(Book.price, Book.title)
    if limit is not None:
        stmt = stmt.limit(limit)
    return list(session.scalars(stmt))
