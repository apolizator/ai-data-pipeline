"""The LLMClient protocol every feature talks to, and its errors."""

from typing import Protocol, TypeVar

from pydantic import BaseModel

M = TypeVar("M", bound=BaseModel)


class ConfigError(RuntimeError):
    """The selected provider is missing a setting, such as its API key."""


class LLMUnavailableError(RuntimeError):
    """No real LLM is configured, so this feature can't run."""


class LLMError(RuntimeError):
    """The model call failed (network, quota, bad key) or returned unusable output."""


class LLMClient(Protocol):
    supports_generation: bool

    def extract(self, text: str, schema: type[M], instructions: str) -> M:
        """Return `schema` filled in from `text`."""
        ...

    def complete(self, system: str, user: str) -> str:
        """Return the model's text answer."""
        ...
