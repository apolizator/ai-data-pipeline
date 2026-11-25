import json
from decimal import Decimal

from tests.helpers import EXPECTED, HANDBOOK, INVOICES, pdf_text


def flat(text: str) -> str:
    """Collapse line breaks so phrases wrapped across lines still match."""
    return " ".join(text.split())


def load_all_expected() -> dict[str, dict]:
    return {f.stem: json.loads(f.read_text()) for f in sorted(EXPECTED.glob("*.json"))}


def test_four_invoices_each_match_their_json():
    expected = load_all_expected()
    assert list(expected) == ["INV-2026-0101", "INV-2026-0102", "INV-2026-0103", "INV-2026-0104"]
    for number, d in expected.items():
        assert d["invoice_number"] == number
        text = flat(pdf_text(INVOICES / f"{number}.pdf"))
        assert d["invoice_number"] in text and d["vendor_name"] in text and "SAMPLE" in text
        assert "Harbor Lane Books" in text


def test_expected_totals():
    expected = load_all_expected()
    for number, d in expected.items():
        lines = sum(Decimal(str(line["amount"])) for line in d["line_items"])
        subtotal, tax, total = (Decimal(str(d[k])) for k in ("subtotal", "tax", "total"))
        assert abs(lines - subtotal) <= Decimal("0.01"), number
        if number == "INV-2026-0104":
            assert total == subtotal + tax + Decimal("1.00")
        else:
            assert abs(subtotal + tax - total) <= Decimal("0.01"), number


def test_handbook_pdfs_with_key_facts():
    texts = {p.name: flat(pdf_text(p)) for p in HANDBOOK.glob("*.pdf")}
    assert set(texts) == {"returns-policy.pdf", "shipping-guide.pdf", "supplier-terms.pdf"}
    assert "within 30 days of delivery" in texts["returns-policy.pdf"]
    assert texts["returns-policy.pdf"].lower().count("return") >= 3
    assert "2-4 working days" in texts["shipping-guide.pdf"]
    assert "£3.99" in texts["shipping-guide.pdf"]
    assert "30 days from the invoice date" in texts["supplier-terms.pdf"]
    assert not any(w in t for t in texts.values() for w in ("capital", "France"))
    assert all("SAMPLE DOCUMENT" in t for t in texts.values())
