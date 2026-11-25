"""Split the handbook PDFs into chunks that remember their file and page."""

from dataclasses import dataclass
from pathlib import Path

import pdfplumber
from langchain_text_splitters import RecursiveCharacterTextSplitter


@dataclass(frozen=True)
class Chunk:
    chunk_id: str
    text: str
    source: str
    page: int


def load_chunks(docs_dir: Path, chunk_size: int = 800, chunk_overlap: int = 120) -> list[Chunk]:
    splitter = RecursiveCharacterTextSplitter(chunk_size=chunk_size, chunk_overlap=chunk_overlap)
    chunks = []
    for path in sorted(Path(docs_dir).glob("*.pdf")):
        with pdfplumber.open(path) as pdf:
            for page_number, page in enumerate(pdf.pages, start=1):
                text = page.extract_text() or ""
                for i, piece in enumerate(splitter.split_text(text)):
                    chunk_id = f"{path.name}:{page_number}:{i}"
                    chunks.append(Chunk(chunk_id, piece, path.name, page_number))
    return chunks
