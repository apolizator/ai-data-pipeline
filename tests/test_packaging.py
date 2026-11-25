import yaml

from pipeline.config import Settings
from tests.helpers import ROOT


def load(path: str) -> dict:
    return yaml.safe_load((ROOT / path).read_text())


def test_compose_services_and_profiles():
    services = load("docker-compose.yml")["services"]
    assert {"postgres", "api", "scheduler", "bot"} <= set(services)
    assert services["bot"]["profiles"] == ["telegram"]
    assert services["scheduler"]["command"] == "pipeline schedule --run-now"
    assert "postgresql+psycopg://" in services["api"]["environment"]["DATABASE_URL"]


def test_ci_runs_tests_and_docker_build():
    jobs = str(load(".github/workflows/ci.yml")["jobs"])
    assert "uv run pytest" in jobs and "docker build" in jobs
    assert "ruff format --check" in jobs


def test_dockerfile_runs_the_api_as_non_root():
    text = (ROOT / "Dockerfile").read_text()
    assert text.startswith("FROM python:3.12-slim") and "\nUSER " in text
    assert 'CMD ["pipeline", "serve", "--host", "0.0.0.0", "--port", "8000"]' in text


def test_env_example_lists_every_setting():
    text = (ROOT / ".env.example").read_text()
    assert all(name.upper() in text for name in Settings.model_fields)


def test_api_port_is_only_published_on_localhost():
    assert load("docker-compose.yml")["services"]["api"]["ports"] == ["127.0.0.1:8000:8000"]
