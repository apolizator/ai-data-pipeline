"""Answer a question from retrieved chunks, citing them, or say it isn't covered."""

import re
from dataclasses import dataclass
from typing import Literal

from pipeline.llm.base import LLMClient
from pipeline.rag.retrievers import Retriever, ScoredChunk, tokenize

NO_ANSWER_TEXT = "I don't know based on the provided documents."
RAG_SYSTEM_PROMPT = (
    "You answer questions using only the numbered context passages. If the passages do not "
    "contain the answer, reply exactly: I don't know based on the provided documents. "
    "Cite the passages you used like [1]. Be concise."
)
EXTRACT_LIMIT = 600


@dataclass(frozen=True)
class SourceRef:
    source: str
    page: int
    snippet: str


@dataclass
class Answer:
    answer: str
    sources: list[SourceRef]
    mode: Literal["generated", "extractive", "no_answer"]


def _flat(text: str) -> str:
    return " ".join(text.split())


def _source(hit: ScoredChunk) -> SourceRef:
    return SourceRef(hit.chunk.source, hit.chunk.page, _flat(hit.chunk.text)[:200])


def _extract(text: str) -> str:
    """The passage itself, cut at the last full sentence before the limit."""
    text = _flat(text)
    if len(text) <= EXTRACT_LIMIT:
        return text
    window = text[:EXTRACT_LIMIT]
    end = max(window.rfind(mark) for mark in (". ", "! ", "? "))
    cut = window[: end + 1] if end > 0 else window
    return cut + "…"


def _best_covered(question: str, hits: list[ScoredChunk]) -> ScoredChunk | None:
    """Offline mode: the hit containing the most question words, if it has most of them.

    Sharing one word with a passage is not enough to call it an answer.
    """
    wanted = set(tokenize(question))

    def covered(hit: ScoredChunk) -> int:
        return len(wanted & set(tokenize(hit.chunk.text)))

    best = max(hits, key=lambda hit: (covered(hit), hit.score))
    return best if covered(best) * 2 > len(wanted) else None


def _says_no_answer(reply: str) -> bool:
    text = reply.replace("\u2019", "'").lower()
    return (
        "know based on the provided documents" in text
        or text.startswith("i don't know")
        or text.startswith("i do not know")
    )


def answer_question(question: str, retriever: Retriever, llm: LLMClient, k: int = 4) -> Answer:
    hits = retriever.retrieve(question, k=k)
    if not hits:
        return Answer(NO_ANSWER_TEXT, [], "no_answer")
    if not llm.supports_generation:
        best = _best_covered(question, hits)
        if best is None:
            return Answer(NO_ANSWER_TEXT, [], "no_answer")
        return Answer(_extract(best.chunk.text), [_source(best)], "extractive")

    passages = "\n\n".join(
        f"[{i}] ({hit.chunk.source}, page {hit.chunk.page})\n{hit.chunk.text}"
        for i, hit in enumerate(hits, start=1)
    )
    user = f"Context:\n{passages}\n\nQuestion: {question}"
    reply = llm.complete(RAG_SYSTEM_PROMPT, user).strip()
    if _says_no_answer(reply):
        return Answer(NO_ANSWER_TEXT, [], "no_answer")
    cited = []
    for number in re.findall(r"\[(\d+)\]", reply):
        index = int(number) - 1
        if 0 <= index < len(hits) and index not in cited:
            cited.append(index)
    used = [hits[i] for i in cited] if cited else hits
    return Answer(reply, [_source(hit) for hit in used], "generated")
