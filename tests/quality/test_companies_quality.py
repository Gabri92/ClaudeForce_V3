"""Quality set of the Companies agent: known companies appear, forbidden hosts never survive.

Runs with the fake backend and recorded answers: no network, no key. A real measure with
Claude is done only on request or at the end of a phase (docs/SVILUPPO.md).
"""

import json
from pathlib import Path
from urllib.parse import urlsplit

import pytest

from app.db.manager import DatabaseManager
from app.db.queries import Queries
from tests.helpers import Env, build_manual
from tests.test_companies_agent import agent_for

SET = json.loads((Path(__file__).parent / "companies_set.json").read_text(encoding="utf-8"))


@pytest.fixture
def env(db: DatabaseManager, queries: Queries) -> Env:
    return Env(db, queries)


def _blocked(url: str, forbidden: list[str]) -> bool:
    host = (urlsplit(url).hostname or "").lower()
    return any(host == bad or host.endswith("." + bad) for bad in forbidden)


def test_set_has_a_source_and_a_date() -> None:
    assert SET["source"] and SET["date"] == "2026-12-15"


@pytest.mark.parametrize("case", SET["cases"], ids=lambda c: c["name"])
def test_companies_quality_case(env: Env, case: dict) -> None:
    manual = build_manual(env, SET["manual"])
    agent = agent_for(env, [case["answer"]])
    result = agent.find_companies(
        manual, case["zone"], case["country"], case["sector"], case["size"]
    )
    names = {c.name for c in result.companies}
    for name in case["expected_companies"]:
        assert name in names
    for name in case["absent_companies"]:
        assert name not in names
    for company in result.companies:
        assert company.source_url and company.zone == case["zone"]
        assert not _blocked(company.source_url, case["forbidden_hosts"])
        assert not _blocked(company.website, case["forbidden_hosts"])
