import re

import pytest
from langchain_core.embeddings import DeterministicFakeEmbedding
from typer.testing import CliRunner

from pipeline.cli import app
from pipeline.llm.fake import FakeLLM
from pipeline.rag.answer import NO_ANSWER_TEXT, RAG_SYSTEM_PROMPT, answer_question
from pipeline.rag.chunks import load_chunks
from pipeline.rag.retrievers import (
    KeywordRetriever,
    VectorRetriever,
    build_retriever,
    collection_name,
    tokenize,
)
from tests.conftest import StubLLM
from tests.helpers import HANDBOOK

RETURN_QUESTION = "How many days do I have to return a book?"


@pytest.fixture(scope="module")
def kw():
    return KeywordRetriever(load_chunks(HANDBOOK))


def test_load_chunks_has_sources_and_pages():
    chunks = load_chunks(HANDBOOK)
    assert {c.source for c in chunks} == {
        "returns-policy.pdf",
        "shipping-guide.pdf",
        "supplier-terms.pdf",
    }
    assert all(c.page >= 1 for c in chunks)
    assert len({c.chunk_id for c in chunks}) == len(chunks)


def test_tokenize_drops_stopwords_and_stems():
    assert tokenize("How many days do I have for the returns?") == ["day", "return"]
    assert tokenize("Shipping was shipped, address") == ["ship", "ship", "address"]


def test_keyword_retriever_finds_returns_policy(kw):
    hits = kw.retrieve(RETURN_QUESTION)
    assert hits[0].chunk.source == "returns-policy.pdf"


def test_keyword_retriever_without_documents_finds_nothing(tmp_path):
    assert KeywordRetriever(load_chunks(tmp_path)).retrieve(RETURN_QUESTION) == []


def test_extractive_answer_quotes_the_policy(kw):
    a = answer_question(RETURN_QUESTION, kw, FakeLLM())
    assert a.mode == "extractive" and "30 days" in a.answer
    assert a.sources[0].source == "returns-policy.pdf" and len(a.sources[0].snippet) <= 200
    assert len(a.answer) <= 601


def test_unknown_question_keyword_path_says_dont_know(kw):  # Review Focus 4
    a = answer_question("What is the capital of France?", kw, FakeLLM())
    assert (a.mode, a.answer, a.sources) == ("no_answer", NO_ANSWER_TEXT, [])


def test_unknown_question_llm_path_says_dont_know(kw):  # Review Focus 4
    stub = StubLLM(complete_result=NO_ANSWER_TEXT)
    a = answer_question("How long is shipping?", kw, stub)
    assert a.mode == "no_answer" and a.sources == [] and a.answer == NO_ANSWER_TEXT
    assert stub.calls[0]["system"] == RAG_SYSTEM_PROMPT


def test_generated_answer_keeps_cited_sources(kw):
    stub = StubLLM(complete_result="You have 30 days [1].")
    a = answer_question(RETURN_QUESTION, kw, stub)
    assert a.mode == "generated" and len(a.sources) == 1 and "[1]" in stub.calls[0]["user"]
    assert stub.calls[0]["user"].endswith(f"Question: {RETURN_QUESTION}")


def test_generated_answer_without_citations_keeps_all_hits(kw):
    a = answer_question(RETURN_QUESTION, kw, StubLLM(complete_result="Thirty days."))
    assert a.mode == "generated" and len(a.sources) == len(kw.retrieve(RETURN_QUESTION))


def test_vector_retriever_indexes_without_duplicates(tmp_path):
    vr = VectorRetriever(DeterministicFakeEmbedding(size=32), tmp_path, "test-handbook")
    chunks = load_chunks(HANDBOOK)
    assert vr.index(chunks) == len(chunks)
    vr.index(chunks)
    assert vr.count() == len(chunks) and len(vr.retrieve("returns", k=2)) == 2


def test_collection_name_is_safe_and_per_provider(settings):
    g = collection_name(settings.model_copy(update={"llm_provider": "gemini"}))
    o = collection_name(settings.model_copy(update={"llm_provider": "openai"}))
    assert re.fullmatch(r"[a-z0-9._-]{3,63}", g) and g != o


def test_build_retriever_is_keyword_without_embeddings(settings):
    s = settings.model_copy(update={"handbook_dir": HANDBOOK})
    assert isinstance(build_retriever(s), KeywordRetriever)


def test_cli_ingest_and_ask_in_keyword_mode(cli_env, monkeypatch):
    monkeypatch.setenv("HANDBOOK_DIR", str(HANDBOOK))
    ingest = CliRunner().invoke(app, ["ingest"])
    assert ingest.exit_code == 0 and "Keyword mode (no embeddings):" in ingest.output
    ask = CliRunner().invoke(app, ["ask", RETURN_QUESTION])
    assert ask.exit_code == 0, ask.output
    assert "Sources:\n- returns-policy.pdf p.1" in ask.output and "(mode: extractive)" in ask.output


def test_offtopic_question_sharing_one_word_says_dont_know(kw):  # Review Focus 4
    a = answer_question("Can I pay with Bitcoin?", kw, FakeLLM())
    assert (a.mode, a.answer, a.sources) == ("no_answer", NO_ANSWER_TEXT, [])


def test_multi_part_question_is_answered_from_the_right_guide(kw):
    question = "How long does standard shipping take and when is it free?"
    a = answer_question(question, kw, FakeLLM())
    assert a.mode == "extractive" and a.sources[0].source == "shipping-guide.pdf"


@pytest.mark.parametrize(
    "reply",
    [
        "I don’t know based on the provided documents.",
        "I do not know based on the provided documents.",
    ],
)
def test_no_answer_variants_on_the_llm_path(kw, reply):  # Review Focus 4
    a = answer_question("How long is shipping?", kw, StubLLM(complete_result=reply))
    assert (a.mode, a.answer, a.sources) == ("no_answer", NO_ANSWER_TEXT, [])


def test_tokenize_get_is_a_stopword():
    assert tokenize("When do suppliers get paid?") == ["supplier", "paid"]
