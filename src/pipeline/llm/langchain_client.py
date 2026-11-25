"""LLMClient backed by any LangChain chat model."""

from langchain_core.language_models.chat_models import BaseChatModel


class LangChainLLM:
    supports_generation = True

    def __init__(self, model: BaseChatModel):
        self.model = model

    def extract(self, text, schema, instructions):
        result = self.model.with_structured_output(schema).invoke(
            [("system", instructions), ("human", text)]
        )
        if isinstance(result, dict):
            result = schema.model_validate(result)
        if result is None:
            raise ValueError("The model returned no structured output.")
        return result

    def complete(self, system, user):
        message = self.model.invoke([("system", system), ("human", user)])
        content = message.content
        if isinstance(content, str):
            return content
        return "".join(
            part if isinstance(part, str) else part.get("text", "")
            for part in content
            if isinstance(part, str) or part.get("type") == "text"
        )
