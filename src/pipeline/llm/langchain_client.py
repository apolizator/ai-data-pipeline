"""LLMClient backed by any LangChain chat model."""

from langchain_core.language_models.chat_models import BaseChatModel

from pipeline.llm.base import LLMError


def _failed(exc: Exception) -> LLMError:
    return LLMError(f"The language model request failed: {str(exc)[:300]}")


class LangChainLLM:
    supports_generation = True

    def __init__(self, model: BaseChatModel):
        self.model = model

    def extract(self, text, schema, instructions):
        try:
            result = self.model.with_structured_output(schema).invoke(
                [("system", instructions), ("human", text)]
            )
            if isinstance(result, dict):
                result = schema.model_validate(result)
        except Exception as exc:  # provider errors and output that fails the schema
            raise _failed(exc) from exc
        if result is None:
            raise LLMError("The language model returned no structured output.")
        return result

    def complete(self, system, user):
        try:
            message = self.model.invoke([("system", system), ("human", user)])
        except Exception as exc:
            raise _failed(exc) from exc
        content = message.content
        if isinstance(content, str):
            return content
        return "".join(
            part if isinstance(part, str) else part.get("text", "")
            for part in content
            if isinstance(part, str) or part.get("type") == "text"
        )
