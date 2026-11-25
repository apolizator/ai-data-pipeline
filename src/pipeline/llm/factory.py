"""Build the configured LLM and embeddings. Provider packages are imported lazily."""

from langchain_core.embeddings import Embeddings

from pipeline.config import Settings
from pipeline.llm.base import ConfigError, LLMClient
from pipeline.llm.fake import FakeLLM
from pipeline.llm.langchain_client import LangChainLLM

KEY_VARS = {
    "gemini": "GEMINI_API_KEY",
    "openai": "OPENAI_API_KEY",
    "anthropic": "ANTHROPIC_API_KEY",
}


def _api_key(settings: Settings) -> str:
    provider = settings.llm_provider
    key = getattr(settings, f"{provider}_api_key")
    if not key:
        raise ConfigError(
            f"{KEY_VARS[provider]} is not set. Add it to .env or use LLM_PROVIDER=fake."
        )
    return key


def get_llm(settings: Settings) -> LLMClient:
    provider = settings.llm_provider
    if provider == "fake":
        return FakeLLM()
    key = _api_key(settings)
    if provider == "gemini":
        from langchain_google_genai import ChatGoogleGenerativeAI

        model = ChatGoogleGenerativeAI(
            model=settings.gemini_model, google_api_key=key, temperature=0, max_retries=3
        )
    elif provider == "openai":
        from langchain_openai import ChatOpenAI

        model = ChatOpenAI(model=settings.openai_model, api_key=key, temperature=0, max_retries=3)
    else:
        from langchain_anthropic import ChatAnthropic

        model = ChatAnthropic(
            model=settings.anthropic_model, api_key=key, temperature=0, max_retries=3
        )
    return LangChainLLM(model)


def get_embeddings(settings: Settings) -> Embeddings | None:
    """Embeddings for the vector index, or None when the keyword index is used."""
    provider = settings.llm_provider
    if provider in ("fake", "anthropic"):
        return None
    key = _api_key(settings)
    if provider == "gemini":
        from langchain_google_genai import GoogleGenerativeAIEmbeddings

        return GoogleGenerativeAIEmbeddings(
            model=settings.gemini_embedding_model, google_api_key=key
        )
    from langchain_openai import OpenAIEmbeddings

    return OpenAIEmbeddings(model=settings.openai_embedding_model, api_key=key)


def provider_label(settings: Settings) -> str:
    provider = settings.llm_provider
    if provider == "fake":
        return "fake"
    return f"{provider}:{getattr(settings, f'{provider}_model')}"
