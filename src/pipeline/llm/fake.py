"""The offline default: no model, so every feature uses its non-LLM path."""

from pipeline.llm.base import LLMUnavailableError

UNAVAILABLE = "No LLM configured. Set LLM_PROVIDER and its API key in .env."


class FakeLLM:
    supports_generation = False

    def extract(self, text, schema, instructions):
        raise LLMUnavailableError(UNAVAILABLE)

    def complete(self, system, user):
        raise LLMUnavailableError(UNAVAILABLE)
