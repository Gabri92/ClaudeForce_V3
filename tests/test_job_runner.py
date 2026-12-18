"""Job runner: company search of the selected zones (contract tests 2, 6, 8, 9, 18)."""

import dataclasses
import threading
from collections.abc import Callable, Iterator
from typing import Any

import pytest

from app.agents.prompts import SOURCES_SYSTEM
from app.common.errors import GatewayError, SearchError
from app.common.models import CompanyStatus, FoundCompany, SourceLink, Zone
from app.common.settings import JobsSettings
from app.db.manager import DatabaseManager
from app.db.queries import Queries
from app.gateway.fake import FakeBackend
from app.gateway.types import BackendRequest
from app.jobs import runner as runner_module
from app.jobs.runner import SearchRunner
from app.reader.reader import PageReader
from tests.fakes.web import FakeClock, FakeWeb
from tests.helpers import Env, build_manual

SRC = "https://cluster.example/members"
TABLES = ("searches", "zones", "search_zones", "companies", "company_sources", "contacts",
          "status_history", "llm_calls", "page_reads")  # fmt: skip
MAIL_PAGE = "<html><body><a href='mailto:info@{host}'>mail</a></body></html>"
EMPTY_PAGE = "<html><body><p>Nothing to see</p></body></html>"


def co(name: str, host: str, **over: Any) -> dict[str, Any]:
    data: dict[str, Any] = {
        "name": name,
        "website": f"https://{host}/",
        "city": "Somewhere",
        "country": "NL",
        "source_url": SRC,
    }
    data.update(over)
    return data


class Setup:
    """One environment: a search with its selected zones, a fake web and a runner."""

    def __init__(self, env: Env, answers: dict[str, Any], jobs: int = 3) -> None:
        self.env = env
        env.settings = dataclasses.replace(env.settings, jobs=JobsSettings(max_parallel_zones=jobs))
        self.answers = answers  # zone name -> list of raw companies, or an Exception
        self.agent_calls: list[str] = []
        self.on_call: Callable[[str], None] = lambda zone: None
        self._lock = threading.Lock()
        self.web = FakeWeb()
        manual = build_manual(
            env,
            {
                "profile.skills": ["Python"],
                "offer.services": ["API development"],
                "ideal_client.sectors": ["software"],
                "ideal_client.size": "50-249",
                "zones.countries": ["NL", "DE"],
            },
        )
        self.manual = manual
        self.search_id = env.service.start_search("software", "50-249")
        env.db.set_search_status(self.search_id, "created", "zones")
        self.zone_ids = env.db.save_proposed_zones(
            self.search_id,
            [
                Zone(name=n, country="NL", reason="r", sources=[SourceLink(url=SRC)])
                for n in answers
            ],
        )
        env.db.select_zones(self.search_id, self.zone_ids)
        env.db.set_search_status(self.search_id, "created", "zones_selected")
        self.backend = FakeBackend(handler=self._handler)
        clock = FakeClock()
        reader = PageReader(
            env.settings,
            env.db,
            self.web.client(),
            clock=clock.now,
            sleep=clock.sleep,
            resolver=lambda host: ["93.184.216.34"],
        )
        self.runner = self.make_runner(env.db, reader)

    def make_runner(self, db: Any, reader: PageReader) -> SearchRunner:
        agent = self.env.companies_agent(self.backend)
        return SearchRunner(
            db, self.env.queries, agent, reader, self.env.settings, self.env.service
        )

    def _handler(self, request: BackendRequest) -> dict[str, Any]:
        if SOURCES_SYSTEM in request.system:  # step 1 of the zone: no sources, only step 2 counts
            return {"sources": []}
        zone = next(n for n in self.answers if f"zone: {n}\n" in request.user)
        with self._lock:
            self.agent_calls.append(zone)
        self.on_call(zone)
        answer = self.answers[zone]
        if isinstance(answer, Exception):
            raise answer
        return {"companies": answer}

    def track(self, meet: int = 0) -> list[int]:
        """Count the agent calls in flight. With `meet`, each call waits for `meet` calls to be
        in flight together (a barrier, no timing). Returns [peak]."""
        peak, running, lock = [0], [0], threading.Lock()
        barrier = threading.Barrier(meet, timeout=10) if meet else None

        def hook(zone: str) -> None:
            with lock:
                running[0] += 1
                peak[0] = max(peak[0], running[0])
            if barrier:
                barrier.wait()
            with lock:
                running[0] -= 1

        self.on_call = hook
        return peak

    def add_search(self, zone: str, companies: list[Any]) -> int:
        """A second search with one selected zone."""
        sid = self.env.service.start_search("software", "50-249")
        self.answers[zone] = companies
        ids = self.env.db.save_proposed_zones(
            sid, [Zone(name=zone, country="NL", reason="r", sources=[SourceLink(url=SRC)])]
        )
        self.env.db.select_zones(sid, ids)
        self.env.db.set_search_status(sid, "created", "zones_selected")
        return sid

    def site(self, host: str, page: str | None = None) -> None:
        self.web.add(f"https://{host}/", MAIL_PAGE.format(host=host) if page is None else page)

    def status(self) -> tuple[str, str]:
        row = self.env.queries.search(self.search_id)
        assert row is not None
        return row["status"], row["phase"]

    def zone_status(self) -> dict[str, str]:
        return {z["name"]: z["status"] for z in self.env.queries.search_zones(self.search_id)}

    def companies(self, status: str | None = None) -> dict[str, dict[str, Any]]:
        rows = self.env.queries.companies(self.search_id, status=status)
        return {r["name"]: r for r in rows}

    def counts(self) -> dict[str, int]:
        return {t: self.env.queries.count(t) for t in TABLES}


@pytest.fixture
def env(db: DatabaseManager, queries: Queries) -> Iterator[Env]:
    yield Env(db, queries)


def test_18_zones_in_parallel_keep_their_companies_and_dedup(env: Env) -> None:
    setup = Setup(
        env,
        {
            "Eindhoven": [co("Acme BV", "acme.example"), co("Beta BV", "beta.example")],
            "Delft": [
                co("Acme Group", "acme.example", source_url="https://other.example/list"),
                co("Gamma BV", "gamma.example"),
            ],
        },
    )
    for host in ("acme.example", "beta.example", "gamma.example"):
        setup.site(host)
    peak = setup.track(meet=2)  # both zone calls must be in flight together
    setup.runner.run_sync(setup.search_id)
    assert peak == [2]
    assert setup.status() == ("done", "companies_done")
    assert setup.zone_status() == {"Eindhoven": "done", "Delft": "done"}
    rows = setup.companies()
    zones = {z["name"]: z["id"] for z in env.queries.search_zones(setup.search_id)}
    assert rows["Beta BV"]["zone_id"] == zones["Eindhoven"]
    assert rows["Gamma BV"]["zone_id"] == zones["Delft"]
    assert len(rows) == 3  # the same domain in two zones is one row ("Acme BV" or "Acme Group")
    (acme,) = [r for r in rows.values() if "acme.example" in r["website"]]
    assert acme["sources"] == sorted([SRC, "https://other.example/list"])
    owners = env.queries._conn.execute(
        "SELECT zone_id FROM company_sources WHERE company_id = ? ORDER BY rowid", (acme["id"],)
    ).fetchall()
    assert sorted(r[0] for r in owners) == sorted(zones.values())  # one source per zone
    assert acme["zone_id"] == owners[0][0]  # the zone that saved it first owns it
    assert sorted(setup.agent_calls) == ["Delft", "Eindhoven"]  # one call per zone
    assert {r["status"] for r in rows.values()} == {"to_evaluate"}


def test_2_every_company_has_a_contact_or_contact_missing(env: Env) -> None:
    setup = Setup(
        env,
        {
            "Eindhoven": [
                co("With Mail", "mail.example"),
                co("No Contact", "empty.example"),
                co("Not Found", "gone.example"),
                co("No Website", "x.example", website=""),
            ]
        },
    )
    setup.site("mail.example")
    setup.site("empty.example", EMPTY_PAGE)
    setup.runner.run_sync(setup.search_id)
    rows = setup.companies()
    assert len(rows) == 4
    for row in rows.values():
        assert row["contacts"] or row["status"] == "contact_missing"
    assert rows["With Mail"]["status"] == "to_evaluate"
    assert {n: r["status"] for n, r in rows.items() if n != "With Mail"} == {
        "No Contact": "contact_missing",
        "Not Found": "contact_missing",
        "No Website": "contact_missing",
    }


def test_robots_blocked_site_keeps_source_data_and_is_contact_missing(env: Env) -> None:
    setup = Setup(env, {"Eindhoven": [co("Closed BV", "closed.example")]})
    setup.web.add_robots("https://closed.example", "User-agent: *\nDisallow: /")
    setup.web.add("https://closed.example/", MAIL_PAGE.format(host="closed.example"))
    setup.runner.run_sync(setup.search_id)
    row = setup.companies()["Closed BV"]
    assert row["status"] == "contact_missing" and row["contacts"] == []
    assert row["sources"] == [SRC] and row["website"] == "https://closed.example/"
    assert not setup.web.requested("https://closed.example/")


def test_one_zone_failing_leaves_the_other_done_and_the_search_partial(env: Env) -> None:
    setup = Setup(
        env, {"Eindhoven": GatewayError("boom"), "Delft": [co("Gamma BV", "gamma.example")]}
    )
    setup.site("gamma.example")
    setup.runner.run_sync(setup.search_id)
    assert setup.zone_status() == {"Eindhoven": "error", "Delft": "done"}
    assert setup.status() == ("done", "companies_partial")
    assert list(setup.companies()) == ["Gamma BV"]


def test_all_zones_failing_fails_the_search(env: Env) -> None:
    setup = Setup(env, {"Eindhoven": RuntimeError("x"), "Delft": RuntimeError("y")})
    setup.runner.run_sync(setup.search_id)
    assert setup.zone_status() == {"Eindhoven": "error", "Delft": "error"}
    assert setup.status() == ("failed", "companies_failed")


def test_a_company_that_raises_does_not_stop_the_others(env: Env) -> None:
    setup = Setup(env, {"Eindhoven": [co("Bad BV", "bad.example"), co("Good BV", "good.example")]})
    setup.site("bad.example")
    setup.site("good.example")
    real = env.db

    class Flaky:
        """The real manager, but saving the contacts of one company fails."""

        def __getattr__(self, name: str) -> Any:
            return getattr(real, name)

        def add_contacts(self, company_id: int, contacts: Any) -> int:
            if (
                real._conn.execute(
                    "SELECT name FROM companies WHERE id = ?", (company_id,)
                ).fetchone()[0]
                == "Bad BV"
            ):
                raise RuntimeError("disk")
            return real.add_contacts(company_id, contacts)

    runner = setup.make_runner(Flaky(), setup.runner._reader)
    runner.run_sync(setup.search_id)
    rows = setup.companies()
    assert rows["Bad BV"]["status"] == "new" and rows["Good BV"]["status"] == "to_evaluate"
    assert setup.status() == ("done", "companies_partial")
    # resume: only the 'new' company is read, no agent call
    calls = len(setup.agent_calls)
    setup.runner.run_sync(setup.search_id, resume=True)
    assert len(setup.agent_calls) == calls
    assert setup.companies()["Bad BV"]["status"] == "to_evaluate"
    assert setup.status() == ("done", "companies_done")


def test_8_cancel_keeps_what_was_saved_and_later_zones_are_not_searched(env: Env) -> None:
    setup = Setup(
        env,
        {"Eindhoven": [co("Acme BV", "acme.example")], "Delft": [co("Beta BV", "beta.example")]},
        jobs=1,
    )
    setup.site("acme.example")
    setup.site("beta.example")
    setup.on_call = lambda zone: setup.runner.cancel(setup.search_id)
    before = setup.counts()
    setup.runner.run_sync(setup.search_id)
    assert len(setup.agent_calls) == 1
    assert setup.status() == ("cancelled", "companies")
    statuses = setup.zone_status()
    assert sorted(statuses.values()) == ["searching", "selected"]
    # The company of the first zone was saved and stays 'new' (the run stopped before reading).
    assert len(setup.companies()) == 1 and len(setup.companies("new")) == 1
    after = setup.counts()
    assert all(after[t] >= before[t] for t in TABLES)


def test_pause_then_resume_does_not_redo_finished_zones(env: Env) -> None:
    setup = Setup(
        env,
        {
            "Eindhoven": [co("Acme BV", "acme.example"), co("Beta BV", "beta.example")],
            "Delft": [co("Gamma BV", "gamma.example")],
        },
        jobs=1,
    )
    for host in ("acme.example", "beta.example", "gamma.example"):
        setup.site(host)
    calls_seen = 0

    def pause_during_first_zone(zone: str) -> None:
        nonlocal calls_seen
        calls_seen += 1
        if calls_seen == 1:
            setup.runner.pause(setup.search_id)

    setup.on_call = pause_during_first_zone
    before = setup.counts()
    setup.runner.run_sync(setup.search_id)
    assert setup.status() == ("paused", "companies")
    assert len(setup.agent_calls) == 1
    first_zone = setup.agent_calls[0]
    assert setup.zone_status()[first_zone] == "searching"
    assert len(setup.companies("new")) == len(setup.companies())  # nothing was read yet
    mid = setup.counts()
    assert all(mid[t] >= before[t] for t in TABLES)

    setup.on_call = lambda zone: None
    setup.runner.run_sync(setup.search_id, resume=True)
    assert setup.status() == ("done", "companies_done")
    assert sorted(setup.agent_calls) == ["Delft", "Eindhoven"]  # first zone not asked again
    assert len(setup.companies()) == 3
    assert {r["status"] for r in setup.companies().values()} == {"to_evaluate"}
    end = setup.counts()
    assert all(end[t] >= mid[t] for t in TABLES)


def test_9_interrupted_search_resumes_without_redoing_what_is_done(env: Env) -> None:
    setup = Setup(env, {"Eindhoven": [co("Never Asked", "never.example")]})
    setup.site("done.example")
    setup.site("todo.example")
    db, sid = env.db, setup.search_id
    zone_id = setup.zone_ids[0]
    db.set_search_zone_status(sid, zone_id, "searching")

    def saved(name: str, host: str) -> int:
        found = FoundCompany(
            name=name, website=f"https://{host}/", city="", country="NL", zone="Eindhoven",
            source_url=SRC,
        )  # fmt: skip
        return db.save_company(found, sid, zone_id).id

    done_id = saved("Done BV", "done.example")
    db.set_company_status(done_id, CompanyStatus.TO_EVALUATE)
    todo_id = saved("Todo BV", "todo.example")
    db.set_search_status(sid, "running", "companies")  # the program died here

    assert setup.runner.mark_interrupted() == 1
    assert setup.status() == ("paused", "interrupted")
    assert setup.agent_calls == []  # never automatic
    setup.runner.run_sync(sid, resume=True)

    assert setup.agent_calls == []  # the zone already had companies
    rows = setup.companies()
    assert rows["Todo BV"]["status"] == "to_evaluate" and rows["Todo BV"]["id"] == todo_id
    assert rows["Done BV"]["status"] == "to_evaluate"
    assert not setup.web.requested("https://done.example/")  # already done: not read again
    assert setup.zone_status() == {"Eindhoven": "done"}
    assert setup.status() == ("done", "companies_done")


def test_mark_interrupted_ignores_other_phases(env: Env) -> None:
    setup = Setup(env, {"Eindhoven": []})
    env.db.set_search_status(setup.search_id, "running", "finding_zones")
    assert setup.runner.mark_interrupted() == 0
    assert setup.status() == ("running", "finding_zones")


def test_begin_refused_for_a_wrong_state_and_unknown_search(env: Env) -> None:
    setup = Setup(env, {"Eindhoven": []})
    with pytest.raises(SearchError) as unknown:
        setup.runner.begin(999)
    assert unknown.value.kind == "not_found"
    env.db.set_search_status(setup.search_id, "created", "zones_proposed")
    with pytest.raises(SearchError) as wrong:
        setup.runner.begin(setup.search_id)
    assert wrong.value.kind == "conflict"
    with pytest.raises(SearchError) as not_paused:
        setup.runner.resume(setup.search_id)
    assert not_paused.value.kind == "conflict"
    with pytest.raises(SearchError) as not_running:
        setup.runner.pause(setup.search_id)
    assert not_running.value.kind == "conflict"
    with pytest.raises(SearchError) as not_cancellable:
        setup.runner.cancel(setup.search_id)
    assert not_cancellable.value.kind == "conflict"
    assert setup.agent_calls == []


def test_two_searches_at_once_are_refused_and_the_second_runs_later(env: Env) -> None:
    first = Setup(env, {"Eindhoven": [co("Acme BV", "acme.example")]})
    first.site("acme.example")
    first.site("beta.example")
    second_id = first.add_search("Delft", [co("Beta BV", "beta.example")])
    gate, entered = threading.Event(), threading.Event()

    def hold(zone: str) -> None:
        entered.set()
        assert gate.wait(10)

    first.on_call = hold
    first.runner.begin(first.search_id)
    assert entered.wait(10)
    with pytest.raises(SearchError, match="già una ricerca") as busy:
        first.runner.begin(second_id)
    assert busy.value.kind == "conflict"
    with pytest.raises(SearchError):
        first.runner.begin(first.search_id)  # the same search again
    gate.set()
    first.runner.join(first.search_id, 20)
    assert first.status() == ("done", "companies_done")
    assert list(first.companies()) == ["Acme BV"]
    first.runner.begin(second_id)  # free again
    first.runner.join(second_id, 20)
    row = env.queries.search(second_id)
    assert row is not None and (row["status"], row["phase"]) == ("done", "companies_done")
    assert [c["name"] for c in env.queries.companies(second_id)] == ["Beta BV"]


def test_two_threads_calling_begin_at_once_only_one_wins(env: Env) -> None:
    first = Setup(env, {"Eindhoven": [co("Acme BV", "acme.example")]})
    first.site("acme.example")
    first.site("beta.example")
    second_id = first.add_search("Delft", [co("Beta BV", "beta.example")])
    start = threading.Barrier(2, timeout=10)
    gate = threading.Event()
    first.on_call = lambda zone: gate.wait(10)
    results: dict[int, Exception | None] = {}

    def attempt(search_id: int) -> None:
        start.wait()
        try:
            first.runner.begin(search_id)
            results[search_id] = None
        except SearchError as exc:
            results[search_id] = exc

    threads = [threading.Thread(target=attempt, args=(i,)) for i in (first.search_id, second_id)]
    for th in threads:
        th.start()
    for th in threads:
        th.join(20)
    gate.set()
    assert sorted(r is None for r in results.values()) == [False, True]
    for sid in (first.search_id, second_id):
        first.runner.join(sid, 20)


def test_pause_and_cancel_of_a_paused_search_in_background(env: Env) -> None:
    setup = Setup(env, {"Eindhoven": [co("Acme BV", "acme.example")]})
    setup.site("acme.example")
    gate, entered = threading.Event(), threading.Event()

    def hold(zone: str) -> None:
        entered.set()
        assert gate.wait(10)

    setup.on_call = hold
    setup.runner.begin(setup.search_id)
    assert entered.wait(10)
    setup.runner.pause(setup.search_id)
    gate.set()
    setup.runner.join(setup.search_id, 20)
    assert setup.status() == ("paused", "companies")
    setup.runner.cancel(setup.search_id)  # a paused search is cancelled at once
    assert setup.status() == ("cancelled", "companies")
    assert len(setup.companies()) == 1  # nothing deleted


@pytest.mark.parametrize(("jobs", "zones", "expected_peak"), [(2, 4, 2), (1, 3, 1)])
def test_parallel_limit_is_respected(env: Env, jobs: int, zones: int, expected_peak: int) -> None:
    names = [f"Zone{i}" for i in range(zones)]
    setup = Setup(env, {n: [co(f"Firm {n}", f"{n.lower()}.example")] for n in names}, jobs=jobs)
    for n in names:
        setup.site(f"{n.lower()}.example")
    # With jobs=2 each pair of calls must be in flight together (barrier): peak is exactly 2.
    peak = setup.track(meet=2 if jobs == 2 else 0)
    setup.runner.run_sync(setup.search_id)
    assert peak == [expected_peak]
    assert len(setup.agent_calls) == zones and len(setup.companies()) == zones
    assert setup.status() == ("done", "companies_done")


def test_agent_cost_is_recorded_per_zone_call(env: Env) -> None:
    setup = Setup(env, {"Eindhoven": [], "Delft": []})
    setup.runner.run_sync(setup.search_id)
    calls = env.queries.llm_calls(setup.search_id)
    assert sorted(c["agent"] for c in calls) == ["companies", "companies"] + 2 * [
        "companies_sources"
    ]
    assert setup.status() == ("done", "companies_done")  # zones with no company are done


def test_1_a_failing_batch_leaves_nothing_and_resume_asks_the_agent_again(
    env: Env, monkeypatch: pytest.MonkeyPatch
) -> None:
    setup = Setup(
        env,
        {
            "Eindhoven": [co("Good BV", "good.example"), co("Bad BV", "bad.example")],
            "Delft": [co("Gamma BV", "gamma.example")],
        },
        jobs=1,
    )
    for host in ("good.example", "bad.example", "gamma.example"):
        setup.site(host)
    real = env.db._save_company_tx

    def flaky(company: FoundCompany, search_id: int, zone_id: int) -> Any:
        if company.name == "Bad BV":
            raise RuntimeError("disk")
        return real(company, search_id, zone_id)

    monkeypatch.setattr(env.db, "_save_company_tx", flaky)
    setup.runner.run_sync(setup.search_id)
    assert setup.zone_status() == {"Eindhoven": "error", "Delft": "done"}
    assert setup.status() == ("done", "companies_partial")
    assert list(setup.companies()) == ["Gamma BV"]  # the first company was rolled back
    zone_ids = {z["name"]: z["id"] for z in env.queries.search_zones(setup.search_id)}
    assert not env.queries.zone_has_sources(setup.search_id, zone_ids["Eindhoven"])

    monkeypatch.undo()
    setup.runner.run_sync(setup.search_id, resume=True)
    assert sorted(setup.agent_calls) == ["Delft", "Eindhoven", "Eindhoven"]
    assert sorted(setup.companies()) == ["Bad BV", "Gamma BV", "Good BV"]
    assert setup.status() == ("done", "companies_done")


def test_save_companies_skips_a_refused_company_and_keeps_the_batch(env: Env) -> None:
    setup = Setup(env, {"Eindhoven": []})
    good = FoundCompany(
        name="Good BV", website="https://good.example/", city="", country="NL",
        zone="Eindhoven", source_url=SRC,
    )  # fmt: skip
    bad = good.model_copy(update={"name": "Bad BV", "source_url": "not a url"})
    saved = env.db.save_companies([bad, good], setup.search_id, setup.zone_ids[0])
    assert len(saved) == 1 and list(setup.companies()) == ["Good BV"]


def test_2_a_failing_status_write_still_frees_the_runner(
    env: Env, monkeypatch: pytest.MonkeyPatch
) -> None:
    setup = Setup(env, {"Eindhoven": [co("Acme BV", "acme.example")]})
    setup.site("acme.example")
    setup.site("beta.example")
    second_id = setup.add_search("Delft", [co("Beta BV", "beta.example")])
    real = env.db.set_search_status

    def broken(search_id: int, status: str, phase: str = "") -> None:
        if status in ("done", "failed"):
            raise RuntimeError("disk")
        real(search_id, status, phase)

    setup.on_call = lambda zone: monkeypatch.setattr(env.db, "set_search_status", broken)
    with pytest.raises(RuntimeError):
        setup.runner.run_sync(setup.search_id)
    monkeypatch.undo()
    assert setup.runner._runs == {}
    setup.on_call = lambda zone: None
    setup.runner.run_sync(second_id)  # a later search can start
    row = env.queries.search(second_id)
    assert row is not None and row["status"] == "done"


def test_2_thread_start_failure_marks_the_search_failed_and_frees_the_runner(
    env: Env, monkeypatch: pytest.MonkeyPatch
) -> None:
    setup = Setup(env, {"Eindhoven": []})

    class NoThread:
        def __init__(self, *args: Any, **kwargs: Any) -> None:
            pass

        def start(self) -> None:
            raise RuntimeError("can't start new thread")

    monkeypatch.setattr(runner_module.threading, "Thread", NoThread)
    with pytest.raises(RuntimeError):
        setup.runner.begin(setup.search_id)
    monkeypatch.undo()
    assert setup.status() == ("failed", "companies_error")
    assert setup.runner._runs == {}
    setup.runner.run_sync(setup.search_id, resume=True)  # failed by error: resumable
    assert setup.status() == ("done", "companies_done")


def test_4_cancel_wins_over_a_pending_pause_in_either_order(env: Env) -> None:
    for order in (("pause", "cancel"), ("cancel", "pause")):
        setup = Setup(env, {"Eindhoven": [co("Acme BV", "acme.example")]})
        setup.site("acme.example")

        def hook(zone: str, setup: Setup = setup, order: tuple[str, str] = order) -> None:
            for action in order:
                getattr(setup.runner, action)(setup.search_id)

        setup.on_call = hook
        setup.runner.run_sync(setup.search_id)
        assert setup.status() == ("cancelled", "companies")


def test_5_stop_set_while_the_zone_status_is_written_makes_no_agent_call(
    env: Env, monkeypatch: pytest.MonkeyPatch
) -> None:
    setup = Setup(env, {"Eindhoven": [co("Acme BV", "acme.example")]})
    real = env.db.set_search_zone_status

    def cancelling(search_id: int, zone_id: int, status: str) -> None:
        real(search_id, zone_id, status)
        if status == "searching":
            setup.runner.cancel(search_id)

    monkeypatch.setattr(env.db, "set_search_zone_status", cancelling)
    setup.runner.run_sync(setup.search_id)
    assert setup.agent_calls == []
    assert setup.status() == ("cancelled", "companies")


def test_6_a_bookkeeping_failure_stops_the_other_zones(
    env: Env, monkeypatch: pytest.MonkeyPatch
) -> None:
    setup = Setup(
        env,
        {"Aaa": RuntimeError("agent"), "Bbb": [], "Ccc": []},
        jobs=1,
    )
    real = env.db.set_search_zone_status

    def broken(search_id: int, zone_id: int, status: str) -> None:
        if status == "error":
            raise RuntimeError("disk")
        real(search_id, zone_id, status)

    monkeypatch.setattr(env.db, "set_search_zone_status", broken)
    with pytest.raises(RuntimeError):
        setup.runner.run_sync(setup.search_id)
    monkeypatch.undo()
    assert len(setup.agent_calls) == 1  # the other zones were never searched
    assert setup.status() == ("failed", "companies_error")
    assert setup.runner._runs == {}


def test_7_resume_is_refused_for_other_states(env: Env) -> None:
    setup = Setup(env, {"Eindhoven": []})
    sid = setup.search_id
    cases = [
        ("created", "zones_selected"),
        ("cancelled", "companies"),
        ("done", "companies_done"),
        ("failed", "companies_failed"),
        ("paused", "other"),
        ("running", "companies"),
    ]
    for status, phase in cases:
        env.db.set_search_status(sid, status, phase)
        with pytest.raises(SearchError) as refused:
            setup.runner.resume(sid)
        assert refused.value.kind == "conflict"
    assert setup.agent_calls == []


def test_8_final_sweep_reads_new_companies_left_by_an_errored_zone(env: Env) -> None:
    setup = Setup(env, {"Eindhoven": [], "Delft": []})
    sid = setup.search_id
    ids = {z["name"]: z["id"] for z in env.queries.search_zones(sid)}
    setup.site("orphan.example")
    found = FoundCompany(
        name="Orphan BV", website="https://orphan.example/", city="", country="NL",
        zone="Eindhoven", source_url=SRC,
    )  # fmt: skip
    env.db.save_company(found, sid, ids["Eindhoven"])  # stays 'new'
    env.db.set_search_zone_status(sid, ids["Eindhoven"], "error")  # its zone is not searched
    setup.runner.run_sync(sid)
    assert setup.zone_status() == {"Eindhoven": "error", "Delft": "done"}
    assert setup.companies()["Orphan BV"]["status"] == "to_evaluate"
    assert setup.status() == ("done", "companies_partial")


@pytest.mark.parametrize("action", ["pause", "cancel"])
def test_stop_between_companies(env: Env, monkeypatch: pytest.MonkeyPatch, action: str) -> None:
    setup = Setup(
        env,
        {"Eindhoven": [co(n, f"{n.lower()}.example") for n in ("Aaa", "Bbb", "Ccc")]},
    )
    for n in ("aaa", "bbb", "ccc"):
        setup.site(f"{n}.example")
    real = env.db.set_company_status
    done: list[int] = []

    def stopping(company_id: int, status: CompanyStatus, *a: Any, **kw: Any) -> None:
        real(company_id, status, *a, **kw)
        done.append(company_id)
        if len(done) == 1:
            getattr(setup.runner, action)(setup.search_id)

    monkeypatch.setattr(env.db, "set_company_status", stopping)
    setup.runner.run_sync(setup.search_id)
    expected = "paused" if action == "pause" else "cancelled"
    assert setup.status() == (expected, "companies")
    assert len(done) == 1 and len(setup.companies("to_evaluate")) == 1
    assert len(setup.companies("new")) == 2 and setup.zone_status() == {"Eindhoven": "searching"}
    if action == "pause":
        monkeypatch.undo()
        setup.runner.run_sync(setup.search_id, resume=True)
        assert len(setup.agent_calls) == 1 and len(setup.companies("to_evaluate")) == 3
        assert setup.status() == ("done", "companies_done")


def test_a_company_found_later_with_a_website_is_read_in_the_new_search(env: Env) -> None:
    setup = Setup(env, {"Eindhoven": [co("Late Site BV", "late.example", website="")]})
    setup.runner.run_sync(setup.search_id)
    first = setup.companies()["Late Site BV"]
    assert first["status"] == "contact_missing" and first["website"] == ""
    second_id = setup.add_search("Delft", [co("Late Site BV", "late.example")])
    setup.site("late.example")
    before = setup.counts()
    setup.runner.run_sync(second_id)
    row = env.queries.company(first["id"])
    assert row is not None and row["status"] == "to_evaluate"
    assert [c["value"] for c in row["contacts"]] == ["info@late.example"]
    assert setup.web.requested("https://late.example/")
    after = setup.counts()
    assert all(after[t] >= before[t] for t in TABLES)


def test_cancel_during_a_zone_passes_should_stop_and_makes_no_further_calls(env: Env) -> None:
    from app.agents.companies import CompaniesResult

    setup = Setup(env, {"Eindhoven": [], "Delft": []}, jobs=1)
    calls: list[str] = []
    holder: list[SearchRunner] = []

    class StoppableAgent:
        def find_companies(self, manual: Any, zone: str, *args: Any, **kw: Any) -> Any:
            calls.append(zone)
            holder[0].cancel(setup.search_id)
            assert kw["should_stop"]()  # the runner's stop flag, now set
            return CompaniesResult(companies=[], dropped=0, cost_usd=0.0, web_searches=0, calls=0)

    runner = SearchRunner(
        env.db, env.queries, StoppableAgent(), setup.runner._reader, env.settings, env.service
    )
    holder.append(runner)
    before = setup.counts()
    runner.run_sync(setup.search_id)
    assert len(calls) == 1
    assert setup.status() == ("cancelled", "companies")
    after = setup.counts()
    assert all(after[t] >= before[t] for t in TABLES)
