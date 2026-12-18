"""Job runner: evaluation of the companies (contract tests 7, 8, 9, 12 and 17, costs 20)."""

import dataclasses
import re
from collections.abc import Callable, Iterator
from typing import Any

import pytest

from app.agents.evaluator import EvaluatorAgent
from app.agents.prompts import EVALUATOR_SYSTEM
from app.common.models import CompanyStatus
from app.db.manager import DatabaseManager
from app.db.queries import Queries
from app.gateway.gateway import Gateway
from app.gateway.types import BackendRequest
from app.jobs.runner import SearchRunner
from app.reader.reader import PageReader
from tests.helpers import Env
from tests.test_job_runner import Setup, co

CRITERIA = ("sector", "size", "technical_fit", "need_signals", "remote")


def scores(value: int) -> dict[str, Any]:
    return {
        "criteria": [{"name": n, "value": value} for n in CRITERIA],
        "rationale": "Motivazione di prova.",
    }


class EvalSetup(Setup):
    """The runner setup with an Evaluator whose answers the test decides, by company name."""

    def __init__(
        self, env: Env, answers: dict[str, Any], parallel: int = 1, cap: int | None = None
    ) -> None:
        over: dict[str, Any] = {"max_parallel": parallel}
        if cap is not None:
            over["max_per_search"] = cap
        env.settings = dataclasses.replace(
            env.settings, evaluator=dataclasses.replace(env.settings.evaluator, **over)
        )
        self.eval_calls: list[str] = []
        self.eval_requests: dict[str, BackendRequest] = {}
        self.on_evaluate: Callable[[str], None] = lambda name: None
        self.eval_answer: Callable[[str], Any] = lambda name: scores(80)
        super().__init__(env, answers)

    def make_runner(self, db: Any, reader: PageReader) -> SearchRunner:
        agent = self.env.companies_agent(self.backend)
        gateway = Gateway(self.backend, self.env.settings, self.env.db)
        return SearchRunner(
            db,
            self.env.queries,
            agent,
            reader,
            self.env.settings,
            self.env.service,
            EvaluatorAgent(gateway, self.env.settings),
        )

    def _handler(self, request: BackendRequest) -> Any:
        if EVALUATOR_SYSTEM not in request.system:
            return super()._handler(request)
        match = re.search(r"^company: (.*)$", request.user, re.MULTILINE)
        assert match
        name = match.group(1)
        with self._lock:
            self.eval_calls.append(name)
            self.eval_requests[name] = request
        self.on_evaluate(name)
        return self.eval_answer(name)

    def evaluated(self) -> dict[str, dict[str, Any]]:
        rows = self.companies()
        found = {n: self.env.queries.evaluation(r["id"]) for n, r in rows.items()}
        return {n: e for n, e in found.items() if e is not None}


@pytest.fixture
def env(db: DatabaseManager, queries: Queries) -> Iterator[Env]:
    yield Env(db, queries)


def four(setup_hosts: tuple[str, ...] = ("a", "b", "c", "d")) -> dict[str, Any]:
    return {"Eindhoven": [co(f"{h.upper()} BV", f"{h}.example") for h in setup_hosts]}


def test_every_company_is_evaluated_after_reading_also_without_a_readable_site(env: Env) -> None:
    setup = EvalSetup(
        env, {"Eindhoven": [co("Open BV", "open.example"), co("Closed BV", "closed.example")]}
    )
    setup.site("open.example")
    setup.web.add_robots("https://closed.example", "User-agent: *\nDisallow: /")
    setup.web.add("https://closed.example/", "<html><body>never read</body></html>")
    setup.runner.run_sync(setup.search_id)
    assert setup.status() == ("done", "companies_done")
    assert set(setup.evaluated()) == {"Open BV", "Closed BV"}
    rows = setup.companies()
    assert rows["Open BV"]["status"] == "to_evaluate"
    assert rows["Closed BV"]["status"] == "contact_missing"  # evaluated all the same
    assert "site: not read" in setup.eval_requests["Closed BV"].user  # scored on the list data
    assert "site: read" in setup.eval_requests["Open BV"].user
    evaluation = setup.evaluated()["Open BV"]
    assert evaluation["score"] == 80 and evaluation["band"] == "high"
    assert evaluation["model"] == env.settings.evaluator.model and evaluation["llm_cost"] > 0
    cost = env.queries.search_cost(setup.search_id)
    evaluator_cost = sum(c["cost_usd"] for c in env.calls() if c["agent"] == "evaluator")
    assert evaluator_cost == pytest.approx(sum(e["llm_cost"] for e in setup.evaluated().values()))
    assert cost["cost_usd"] >= evaluator_cost > 0  # contract test 20
    assert env.queries.search_progress(setup.search_id)["evaluated"] == 2


def test_7_a_low_score_is_saved_in_the_minimal_band_and_the_company_is_kept(env: Env) -> None:
    """Contract test 7."""
    setup = EvalSetup(env, four(("a", "b")))
    for host in ("a", "b"):
        setup.site(host + ".example")
    setup.eval_answer = lambda name: scores(0 if name == "A BV" else 24)
    setup.runner.run_sync(setup.search_id)
    found = setup.evaluated()
    assert {n: (e["score"], e["band"]) for n, e in found.items()} == {
        "A BV": (0, "minimal"),
        "B BV": (24, "minimal"),
    }
    assert len(setup.companies()) == 2


def test_8_a_cancelled_search_keeps_what_it_evaluated_and_leaves_the_rest_to_evaluate(
    env: Env,
) -> None:
    """Contract test 8."""
    setup = EvalSetup(env, four())
    for host in "abcd":
        setup.site(host + ".example")
    setup.on_evaluate = lambda name: setup.runner.cancel(setup.search_id)  # during the 1st call
    setup.runner.run_sync(setup.search_id)
    assert setup.status() == ("cancelled", "companies")
    assert len(setup.eval_calls) == 1
    assert set(setup.evaluated()) == set(setup.eval_calls)
    left = {n for n, r in setup.companies().items() if r["status"] == "to_evaluate"}
    assert len(left) == 4  # nobody was discarded: the status of the others did not change
    assert env.queries.count("evaluations") == 1


def test_9_a_paused_search_resumes_without_evaluating_again(env: Env) -> None:
    """Contract test 9, for the evaluations."""
    setup = EvalSetup(env, four())
    for host in "abcd":
        setup.site(host + ".example")
    setup.on_evaluate = lambda name: setup.runner.pause(setup.search_id)
    setup.runner.run_sync(setup.search_id)
    assert setup.status() == ("paused", "companies")
    first = list(setup.eval_calls)
    assert len(first) == 1
    setup.on_evaluate = lambda name: None
    setup.runner.run_sync(setup.search_id, resume=True)
    assert setup.status() == ("done", "companies_done")
    assert sorted(setup.eval_calls) == ["A BV", "B BV", "C BV", "D BV"]  # no company twice
    assert len(setup.evaluated()) == 4
    assert setup.agent_calls == ["Eindhoven"]  # the zone was not asked to the agent again


def test_the_cap_leaves_the_companies_beyond_it_to_evaluate(env: Env) -> None:
    setup = EvalSetup(env, four(), cap=2)
    for host in "abcd":
        setup.site(host + ".example")
    setup.runner.run_sync(setup.search_id)
    assert setup.status() == ("done", "companies_done")
    assert len(setup.eval_calls) == 2 and len(setup.evaluated()) == 2
    assert {r["status"] for r in setup.companies().values()} == {"to_evaluate"}


def test_12_archived_and_excluded_companies_are_not_evaluated(env: Env) -> None:
    """Contract test 12: a company archived while the search runs costs no call."""
    setup = EvalSetup(env, four())
    for host in "abcd":
        setup.site(host + ".example")

    def archive_the_others(name: str) -> None:
        rows = setup.companies()
        env.db.set_company_status(rows["B BV"]["id"], CompanyStatus.ARCHIVED)
        env.db.set_company_status(rows["C BV"]["id"], CompanyStatus.EXCLUDED)
        setup.on_evaluate = lambda n: None

    setup.on_evaluate = archive_the_others
    setup.runner.run_sync(setup.search_id)
    assert sorted(setup.eval_calls) == ["A BV", "D BV"]
    assert set(setup.evaluated()) == {"A BV", "D BV"}
    rows = setup.companies()
    assert rows["B BV"]["status"] == "archived" and rows["C BV"]["status"] == "excluded"


def test_17_an_answer_out_of_schema_is_an_error_and_the_run_goes_on(env: Env) -> None:
    """Contract test 17: no evaluation from a bad answer; it is retried when resumed."""
    setup = EvalSetup(env, four(("a", "b")))
    for host in "ab":
        setup.site(host + ".example")
    setup.eval_answer = lambda name: {"score": 100} if name == "A BV" else scores(60)
    setup.runner.run_sync(setup.search_id)
    assert setup.status() == ("done", "companies_partial")
    assert set(setup.evaluated()) == {"B BV"}
    statuses = [c["status"] for c in env.calls() if c["agent"] == "evaluator"]
    assert sorted(statuses) == ["ok", "out_of_schema"]
    setup.eval_answer = lambda name: scores(60)
    setup.runner.run_sync(setup.search_id, resume=True)
    assert setup.status() == ("done", "companies_done")
    assert set(setup.evaluated()) == {"A BV", "B BV"}
    assert setup.eval_calls.count("B BV") == 1  # the good one was not paid twice


def test_a_search_without_an_evaluator_still_works(env: Env) -> None:
    setup = Setup(env, four(("a",)))
    setup.site("a.example")
    setup.runner.run_sync(setup.search_id)
    assert setup.status() == ("done", "companies_done")
    assert env.queries.count("evaluations") == 0


def _backlog(setup: EvalSetup) -> None:
    setup.runner.begin_backlog()
    setup.runner.join(0, 20)


def test_the_saved_companies_never_evaluated_are_evaluated_on_request(env: Env) -> None:
    setup = EvalSetup(env, four(), cap=2)  # the search evaluated two of four
    for host in "abcd":
        setup.site(host + ".example")
    setup.runner.run_sync(setup.search_id)
    assert len(setup.evaluated()) == 2
    first = list(setup.eval_calls)
    _backlog(setup)
    assert len(setup.evaluated()) == 4
    assert sorted(setup.eval_calls) == ["A BV", "B BV", "C BV", "D BV"]  # no company twice
    assert not set(first) & set(setup.eval_calls[2:])
    assert setup.runner.backlog_status() == {"running": False, "done": 0, "failed": 0}
    calls = [c for c in env.calls() if c["agent"] == "evaluator"]
    assert {c["search_id"] for c in calls} == {setup.search_id}  # the cost goes to its search
    _backlog(setup)  # nothing left: no call
    assert len(setup.eval_calls) == 4


def test_12_the_backlog_skips_archived_companies_and_can_be_stopped(env: Env) -> None:
    setup = EvalSetup(env, four(), cap=1)
    for host in "abcd":
        setup.site(host + ".example")
    setup.runner.run_sync(setup.search_id)  # evaluates A only
    rows = setup.companies()
    env.db.set_company_status(rows["B BV"]["id"], CompanyStatus.ARCHIVED)
    setup.on_evaluate = lambda name: setup.runner.stop_backlog()  # stop during the 1st call
    _backlog(setup)
    assert setup.eval_calls == ["A BV", "C BV"]  # B is archived; the stop spared D
    assert set(setup.evaluated()) == {"A BV", "C BV"}
    assert setup.companies()["D BV"]["status"] == "to_evaluate"


def test_the_backlog_is_refused_while_a_run_is_active_and_without_an_evaluator(env: Env) -> None:
    import threading

    from app.common.errors import SearchError

    setup = EvalSetup(env, four(("a",)))
    setup.site("a.example")
    inside, release = threading.Event(), threading.Event()

    def hold(name: str) -> None:
        inside.set()
        assert release.wait(10)

    setup.on_evaluate = hold
    setup.runner.begin(setup.search_id)
    assert inside.wait(10)
    with pytest.raises(SearchError):
        setup.runner.begin_backlog()
    release.set()
    setup.runner.join(setup.search_id, 20)
    plain = Setup(env, four(("a",)))
    with pytest.raises(SearchError):
        plain.runner.begin_backlog()
