import pytest

from pipeline.config import Settings, get_settings
from pipeline.db.session import init_db, make_engine, make_session_factory

SETTINGS_ENV_VARS = [name.upper() for name in Settings.model_fields]


@pytest.fixture(autouse=True)
def isolated_env(monkeypatch, tmp_path):
    """Keep every test away from the developer's .env and shell variables."""
    monkeypatch.setenv("PIPELINE_ENV_FILE", str(tmp_path / "no-such.env"))
    for name in SETTINGS_ENV_VARS:
        monkeypatch.delenv(name, raising=False)
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


@pytest.fixture
def settings(tmp_path):
    return Settings(_env_file=None, data_dir=tmp_path)


@pytest.fixture
def session_factory(settings):
    engine = make_engine(settings.db_url)
    init_db(engine)
    yield make_session_factory(engine)
    engine.dispose()


@pytest.fixture
def session(session_factory):
    with session_factory() as s:
        yield s


@pytest.fixture
def cli_env(monkeypatch, tmp_path):
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    return tmp_path


class StubLLM:
    """An LLMClient that returns canned answers and records every call."""

    supports_generation = True

    def __init__(self, extract_result=None, complete_result=""):
        self.extract_result = extract_result
        self.complete_result = complete_result
        self.calls: list[dict] = []

    def extract(self, text, schema, instructions):
        self.calls.append({"text": text, "schema": schema, "instructions": instructions})
        return self.extract_result

    def complete(self, system, user):
        self.calls.append({"system": system, "user": user})
        return self.complete_result
