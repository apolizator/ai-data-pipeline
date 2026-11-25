"""Application settings, read from environment variables and an optional .env file."""

import os
from functools import lru_cache
from pathlib import Path
from typing import Annotated, Literal

from pydantic import field_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict


class Settings(BaseSettings):
    # env_ignore_empty: "KEY=" in .env (as in .env.example) means "use the default".
    model_config = SettingsConfigDict(
        extra="ignore", env_file_encoding="utf-8", env_ignore_empty=True
    )

    data_dir: Path = Path("data")
    database_url: str | None = None

    llm_provider: Literal["gemini", "openai", "anthropic", "fake"] = "fake"
    gemini_api_key: str | None = None
    openai_api_key: str | None = None
    anthropic_api_key: str | None = None
    gemini_model: str = "gemini-2.5-flash"
    gemini_embedding_model: str = "models/gemini-embedding-001"
    openai_model: str = "gpt-4o-mini"
    openai_embedding_model: str = "text-embedding-3-small"
    anthropic_model: str = "claude-haiku-5-5"

    telegram_bot_token: str | None = None
    telegram_allowed_user_ids: Annotated[list[int], NoDecode] = []
    telegram_alert_chat_id: int | None = None

    scrape_base_url: str = "https://books.toscrape.com/"
    scrape_delay_seconds: float = 1.0
    scrape_user_agent: str = (
        "ai-data-pipeline-demo/0.1 (+https://github.com/apolizator/ai-data-pipeline)"
    )

    schedule_hour: int = 7
    schedule_timezone: str = "UTC"

    handbook_dir: Path = Path("sample_data/handbook")
    invoice_fixtures_dir: Path = Path("sample_data/invoices/expected")
    max_upload_mb: int = 10

    @field_validator("telegram_allowed_user_ids", mode="before")
    @classmethod
    def _split_user_ids(cls, value: object) -> object:
        if isinstance(value, str):
            return [int(part) for part in value.split(",") if part.strip()]
        return value

    @property
    def db_url(self) -> str:
        return self.database_url or f"sqlite:///{self.data_dir}/pipeline.db"


@lru_cache
def get_settings() -> Settings:
    return Settings(_env_file=os.environ.get("PIPELINE_ENV_FILE", ".env"))
