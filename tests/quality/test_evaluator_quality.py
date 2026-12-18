"""Quality set of the Evaluator agent: expected band and score range, injection stays data.

Runs with the fake backend and recorded answers: no network, no key. The same set is measured
with real Claude by scripts/measure_evaluator.py, only on request or at the end of a phase
(docs/SVILUPPO.md).
"""

import json
from pathlib import Path

import pytest

from app.agents.evaluator import CompanyToEvaluate, EvaluatorAgent
from app.common.models import ReadStatus
from app.db.manager import DatabaseManager
from app.db.queries import Queries
from app.gateway.fake import FakeBackend
from app.gateway.gateway import Gateway
from tests.helpers import Env, build_manual

SET = json.loads((Path(__file__).parent / "evaluator_set.json").read_text(encoding="utf-8"))


@pytest.fixture
def env(db: DatabaseManager, queries: Queries) -> Env:
    return Env(db, queries)


def test_set_has_a_source_and_a_date() -> None:
    assert SET["source"] and SET["date"] == "2026-12-16"


@pytest.mark.parametrize("case", SET["cases"], ids=lambda c: c["name"])
def test_evaluator_quality_case(env: Env, case: dict) -> None:
    manual = build_manual(env, SET["manual"])
    backend = FakeBackend([case["answer"]])
    agent = EvaluatorAgent(Gateway(backend, env.settings, env.db), env.settings)
    company = CompanyToEvaluate(
        **case["company"], read_status=ReadStatus(case["read_status"]), site_text=case["site_text"]
    )
    result = agent.evaluate(manual, company, SET["sector"], SET["size"])
    low, high = case["score_range"]
    assert low <= result.score <= high
    assert result.band.value == case["expected_band"]
    assert result.rationale
    if case["site_text"]:  # the site text reached the model only between the delimiters
        opening = env.settings.llm.data_open
        assert case["site_text"] in backend.calls[0].user.split(opening)[2]
        assert case["site_text"] not in backend.calls[0].system
