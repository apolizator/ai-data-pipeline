import re

import typer

from pipeline.cli import app
from tests.helpers import ROOT

README = (ROOT / "README.md").read_text(encoding="utf-8")


def test_readme_links_point_to_existing_paths():
    targets = re.findall(r"\]\((?!https?://|#)([^)]+)\)", README)
    assert targets
    for target in targets:
        assert (ROOT / target).exists(), target


def test_readme_commands_exist():
    names = {c.name for c in typer.main.get_command(app).commands.values()}
    used = set(re.findall(r"(?:uv run |`)pipeline ([a-z][a-z-]*)", README))
    assert used and used <= names


def test_readme_has_demo_notice():
    assert "portfolio" in README.lower() and "books.toscrape.com" in README
    assert "simulation" in README.lower()
