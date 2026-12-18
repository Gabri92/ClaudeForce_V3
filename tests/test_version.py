"""The version is a valid semantic version and matches the README."""

import re
from pathlib import Path

from app.version import VERSION


def test_version_format() -> None:
    assert re.fullmatch(r"\d+\.\d+\.\d+", VERSION)


def test_readme_shows_current_version() -> None:
    readme = (Path(__file__).resolve().parent.parent / "README.md").read_text(encoding="utf-8")
    assert f"**{VERSION}**" in readme
