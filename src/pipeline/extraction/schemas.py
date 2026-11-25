"""The invoice schema the LLM fills in. Field descriptions are part of the prompt."""

import re
from datetime import date

from pydantic import BaseModel, Field, field_validator


class InvoiceLineData(BaseModel):
    description: str = Field(description="Item description exactly as printed on the line.")
    quantity: float = Field(description="Quantity as printed on the line.")
    unit_price: float = Field(description="Unit price as printed, without the currency symbol.")
    amount: float = Field(description="Line amount as printed, without the currency symbol.")


class InvoiceData(BaseModel):
    vendor_name: str = Field(
        description="Company that issued the invoice (the seller), not the customer."
    )
    invoice_number: str = Field(description="Invoice number exactly as printed.")
    invoice_date: str = Field(description="Invoice date in YYYY-MM-DD format.")
    currency: str = Field(description="3-letter ISO 4217 currency code, for example GBP.")
    line_items: list[InvoiceLineData] = Field(
        description="One entry per printed row of the items table, in printed order."
    )
    subtotal: float = Field(description="Subtotal as printed. Do not recompute it.")
    tax: float = Field(description="Tax or VAT amount as printed; 0 if none is printed.")
    total: float = Field(description="Total as printed. Do not recompute it.")

    @field_validator("invoice_date")
    @classmethod
    def _iso_date(cls, value: str) -> str:
        date.fromisoformat(value)
        return value

    @field_validator("currency")
    @classmethod
    def _currency_code(cls, value: str) -> str:
        code = value.strip().upper()
        if not re.fullmatch(r"[A-Z]{3}", code):
            raise ValueError("currency must be a 3-letter ISO code such as GBP")
        return code
