"""Read the text layer of a PDF."""

import io

import pdfplumber


class InvalidPDFError(ValueError):
    """The bytes are not a readable PDF."""


class NoTextLayerError(ValueError):
    """The PDF has no text, e.g. a scan."""


NOT_A_PDF = "The file is not a readable PDF."
NO_TEXT = (
    "No text found in this PDF (it may be scanned). Scanned PDFs are not supported in this demo."
)


def pdf_to_text(data: bytes) -> str:
    if data[:5] != b"%PDF-":
        raise InvalidPDFError(NOT_A_PDF)
    try:
        with pdfplumber.open(io.BytesIO(data)) as pdf:
            text = "\n\n".join(page.extract_text() or "" for page in pdf.pages)
    except Exception as exc:  # pdfminer raises many different errors for broken files
        raise InvalidPDFError(NOT_A_PDF) from exc
    if not text.strip():
        raise NoTextLayerError(NO_TEXT)
    return text
