"""Two ways to find relevant chunks: BM25 keywords (offline) or Chroma vectors."""

import re
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

from langchain_core.embeddings import Embeddings
from rank_bm25 import BM25Okapi

from pipeline.config import Settings
from pipeline.llm.factory import get_embeddings
from pipeline.rag.chunks import Chunk, load_chunks

STOPWORDS = frozenset(
    (  # noqa: SIM905 - one readable string is easier to edit than a 60-item list
        "a an the is are was were be to of in on for and or what which who how do does did i "
        "you we my our your it this that with can have has many much any there at by from as "
        "if about when where why me get"
    ).split()
)


@dataclass(frozen=True)
class ScoredChunk:
    chunk: Chunk
    score: float


class Retriever(Protocol):
    def retrieve(self, question: str, k: int = 4) -> list[ScoredChunk]: ...


def _stem(token: str) -> str:
    if len(token) <= 3:
        return token
    for suffix in ("ing", "ed"):
        if token.endswith(suffix):
            stem = token[: -len(suffix)]
            if len(stem) >= 3 and stem[-1] == stem[-2] and stem[-1] not in "lsz":
                stem = stem[:-1]  # shipping -> shipp -> ship
            return stem
    if token.endswith("s") and not token.endswith("ss"):
        return token[:-1]
    return token


def tokenize(text: str) -> list[str]:
    words = re.findall(r"[a-z0-9]+", text.lower())
    return [_stem(word) for word in words if word not in STOPWORDS]


class KeywordRetriever:
    """BM25 over the chunks. Only chunks that share a word with the question count."""

    def __init__(self, chunks: Sequence[Chunk]):
        self.chunks = list(chunks)
        self.tokens = [tokenize(chunk.text) for chunk in self.chunks]
        self.bm25 = BM25Okapi(self.tokens) if self.chunks else None

    def retrieve(self, question: str, k: int = 4) -> list[ScoredChunk]:
        query = tokenize(question)
        if not query or self.bm25 is None:
            return []
        wanted = set(query)
        scores = self.bm25.get_scores(query)
        hits = [
            ScoredChunk(chunk, float(score))
            for chunk, tokens, score in zip(self.chunks, self.tokens, scores, strict=True)
            if score > 0 and wanted & set(tokens)
        ]
        hits.sort(key=lambda hit: hit.score, reverse=True)
        return hits[:k]


class VectorRetriever:
    """Chroma on disk, with Chroma's usage telemetry turned off."""

    def __init__(self, embeddings: Embeddings, persist_dir: Path, collection: str):
        import chromadb
        from langchain_chroma import Chroma

        self.store = Chroma(
            collection_name=collection,
            embedding_function=embeddings,
            persist_directory=str(persist_dir),
            collection_metadata={"hnsw:space": "cosine"},
            client_settings=chromadb.config.Settings(
                anonymized_telemetry=False, is_persistent=True
            ),
        )

    def index(self, chunks: Sequence[Chunk]) -> int:
        """Replace the collection's contents with these chunks."""
        self.store.reset_collection()
        if chunks:
            self.store.add_texts(
                [chunk.text for chunk in chunks],
                metadatas=[
                    {"source": c.source, "page": c.page, "chunk_id": c.chunk_id} for c in chunks
                ],
                ids=[chunk.chunk_id for chunk in chunks],
            )
        return len(chunks)

    def count(self) -> int:
        return len(self.store.get(include=[])["ids"])

    def retrieve(self, question: str, k: int = 4) -> list[ScoredChunk]:
        results = self.store.similarity_search_with_relevance_scores(question, k=k)
        return [
            ScoredChunk(
                Chunk(
                    chunk_id=doc.metadata["chunk_id"],
                    text=doc.page_content,
                    source=doc.metadata["source"],
                    page=int(doc.metadata["page"]),
                ),
                float(score),
            )
            for doc, score in results
        ]


def collection_name(settings: Settings) -> str:
    """One collection per provider and embedding model, so vectors never get mixed."""
    model = {
        "gemini": settings.gemini_embedding_model,
        "openai": settings.openai_embedding_model,
    }.get(settings.llm_provider, "keyword")
    name = re.sub(r"[^a-z0-9._-]", "-", f"handbook-{settings.llm_provider}-{model}".lower())
    return name[:63].rstrip("-._")


def build_retriever(settings: Settings) -> Retriever:
    embeddings = get_embeddings(settings)
    if embeddings is None:
        return KeywordRetriever(load_chunks(settings.handbook_dir))
    retriever = VectorRetriever(embeddings, settings.data_dir / "chroma", collection_name(settings))
    if retriever.count() == 0:
        retriever.index(load_chunks(settings.handbook_dir))
    return retriever
