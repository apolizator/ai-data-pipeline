import pytest
from langchain_core.messages import AIMessage
from pydantic import BaseModel

from pipeline.llm.base import ConfigError, LLMUnavailableError
from pipeline.llm.factory import get_embeddings, get_llm, provider_label
from pipeline.llm.fake import FakeLLM
from pipeline.llm.langchain_client import LangChainLLM


class Named(BaseModel):
    name: str


class StubChatModel:
    """Just enough of a LangChain chat model for LangChainLLM."""

    def __init__(self, structured=None, reply=None):
        self.structured = structured
        self.reply = reply
        self.messages = None

    def with_structured_output(self, schema):
        stub = self

        class Runnable:
            def invoke(self, messages):
                stub.messages = messages
                return stub.structured

        return Runnable()

    def invoke(self, messages):
        self.messages = messages
        return self.reply


def test_fake_is_default(settings):
    assert isinstance(get_llm(settings), FakeLLM) and get_embeddings(settings) is None
    assert provider_label(settings) == "fake"


def test_fake_raises_unavailable():
    with pytest.raises(LLMUnavailableError):
        FakeLLM().complete("s", "u")
    with pytest.raises(LLMUnavailableError):
        FakeLLM().extract("t", Named, "i")


@pytest.mark.parametrize(
    "provider,var",
    [
        ("gemini", "GEMINI_API_KEY"),
        ("openai", "OPENAI_API_KEY"),
        ("anthropic", "ANTHROPIC_API_KEY"),
    ],
)
def test_missing_key_is_a_clear_config_error(settings, provider, var):
    with pytest.raises(ConfigError, match=var):
        get_llm(settings.model_copy(update={"llm_provider": provider}))


def test_gemini_with_key_builds_without_network(settings):
    s = settings.model_copy(update={"llm_provider": "gemini", "gemini_api_key": "test"})
    assert get_llm(s).supports_generation and provider_label(s) == "gemini:gemini-2.5-flash"
    assert get_embeddings(s) is not None


def test_anthropic_has_no_embeddings(settings):
    s = settings.model_copy(update={"llm_provider": "anthropic", "anthropic_api_key": "test"})
    assert get_llm(s).supports_generation and get_embeddings(s) is None


def test_langchain_extract_validates_dict():
    stub = StubChatModel(structured={"name": "x"})
    assert LangChainLLM(stub).extract("t", Named, "i") == Named(name="x")
    assert stub.messages == [("system", "i"), ("human", "t")]


def test_langchain_complete_joins_content_parts():
    parts = [{"type": "text", "text": "a"}, {"type": "text", "text": "b"}]
    stub = StubChatModel(reply=AIMessage(content=parts))
    assert LangChainLLM(stub).complete("s", "u") == "ab"


def test_langchain_complete_plain_string():
    assert LangChainLLM(StubChatModel(reply=AIMessage(content="hi"))).complete("s", "u") == "hi"


def test_langchain_provider_errors_become_llm_errors():
    from pipeline.llm.base import LLMError

    class Broken(StubChatModel):
        def invoke(self, messages):
            raise RuntimeError("quota exceeded")

    with pytest.raises(LLMError, match="quota exceeded"):
        LangChainLLM(Broken()).complete("s", "u")


def test_langchain_unusable_structured_output_becomes_llm_error():
    from pipeline.llm.base import LLMError

    with pytest.raises(LLMError):
        LangChainLLM(StubChatModel(structured={"name": None})).extract("t", Named, "i")
    with pytest.raises(LLMError):
        LangChainLLM(StubChatModel(structured=None)).extract("t", Named, "i")
