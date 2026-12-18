"""Quality set of the Hubs agent: known zones appear, forbidden sources never survive.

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


@pytest.fixture
def env(db: DatabaseManager, queries: Queries) -> Env:
    return Env(db, queries)


SET = json.loads((Path(__file__).parent / "hubs_set.json").read_text(encoding="utf-8"))


def test_set_has_a_source_and_a_date() -> None:
    assert SET["source"] and SET["date"] == "2026-12-15"


@pytest.mark.parametrize("case", SET["cases"], ids=lambda c: c["name"])
def test_hubs_quality_case(env: Env, case: dict) -> None:
    manual = build_manual(env, SET["manual"])
    result = env.run(manual, case["sector"], case["size"], case["answer"])
    found = {(z.name, z.country) for z in result.zones}
    for name, country in case["expected_zones"]:
        assert (name, country) in found
    for name, country in case["absent_zones"]:
        assert (name, country) not in found
    for zone in result.zones:
        assert zone.sources and zone.reason
        for source in zone.sources:
            host = (urlsplit(source.url).hostname or "").lower()
            for bad in case["forbidden_hosts"]:
                assert host != bad and not host.endswith("." + bad)
