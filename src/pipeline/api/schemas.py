"""Response and request bodies. Money is Decimal, which JSON carries as a string."""

from datetime import date, datetime
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class BookOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    upc: str
    title: str
    category: str
    rating: int
    price: Decimal
    stock_count: int
    in_stock: bool
    description: str
    url: str


class ChangeOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    run_id: int
    upc: str
    title: str
    kind: str
    old_value: str | None
    new_value: str | None
    created_at: datetime
    simulated: bool


class InvoiceLineOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    description: str
    quantity: Decimal
    unit_price: Decimal
    amount: Decimal


class InvoiceOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    file_name: str
    vendor_name: str
    invoice_number: str
    invoice_date: date
    currency: str
    subtotal: Decimal
    tax: Decimal
    total: Decimal
    needs_review: bool
    review_reasons: list[str]
    extraction_source: str
    created_at: datetime
    lines: list[InvoiceLineOut]


class InvoiceUploadOut(BaseModel):
    invoice: InvoiceOut
    duplicate: bool


class AskIn(BaseModel):
    question: str = Field(min_length=3, max_length=500)


class SourceOut(BaseModel):
    source: str
    page: int
    snippet: str


class AnswerOut(BaseModel):
    answer: str
    mode: Literal["generated", "extractive", "no_answer"]
    sources: list[SourceOut]


class HealthOut(BaseModel):
    status: str
    llm: str
    books: int
    invoices: int
