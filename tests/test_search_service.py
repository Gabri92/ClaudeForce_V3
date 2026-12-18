"""Search service: start, find zones, selection (contract tests 1, 10, 16, 19, 20; constraint 8)."""

from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from app.agents.hubs import HubsAgent
from app.common.errors import GatewayError, ManualIncomplete, SchemaViolation, SearchError
from app.common.models import Zone
from app.common.settings import ROOT, Settings, load_settings
from app.db.manager import DatabaseManager
from app.db.queries import Queries
from app.gateway.fake import FakeBackend
from app.gateway.gateway import Gateway
from app.manual.model import load_template
from app.manual.service import FieldChange, ManualService
from app.reader.blocklist import BlockedSites
from app.search.service import SearchService

COMPLETE = {
    "profile.skills": ["Python"],
    "offer.services": ["API development"],
    "ideal_client.sectors": ["software"],
    "ideal_client.size": "50-249",
    "zones.countries": ["NL", "DE"],
}
TABLES = ("searches", "zones", "search_zones", "llm_calls", "manual_versions")


def zone(name: str, country: str = "NL", sources: Any = None) -> dict[str, Any]:
    src = [{"url": f"https://cluster.example/{name}", "title": name}]
    return {
        "name": name,
        "country": country,
        "reason": "A hub.",
        "sources": src if sources is None else sources,
    }


class Env:
    def __init__(self, db: DatabaseManager, queries: Queries) -> None:
        self.db, self.queries = db, queries
        self.settings: Settings = load_settings(ROOT / "config.toml", Path("missing.env"))
        template = load_template(ROOT / "reference" / "manual_template.json")
        self.manual = ManualService(db, queries, lambda: "2026-12-15T10:00:00Z", template)

    def complete_manual(self) -> None:
        self.manual.create_from_template("user")
        changes = [FieldChange(path=p, value=v, ref="user") for p, v in COMPLETE.items()]
        self.manual.update_fields(changes, "user")

    def service(self, backend: FakeBackend | None) -> SearchService:
        hubs = None
        if backend is not None:
            blocklist = BlockedSites.load(ROOT / self.settings.reader.blocked_sites_file)
            hubs = HubsAgent(Gateway(backend, self.settings, self.db), blocklist, self.settings)
        return SearchService(self.manual, hubs, self.db, self.queries)

    def counts(self) -> dict[str, int]:
        return {t: self.queries.count(t) for t in TABLES}

    def status(self, search_id: int) -> tuple[str, str]:
        row = self.queries.search(search_id)
        assert row is not None
        return row["status"], row["phase"]


@pytest.fixture
def env(db: DatabaseManager, queries: Queries) -> Env:
    return Env(db, queries)


def test_10_start_refuses_an_incomplete_manual_and_creates_nothing(env: Env) -> None:
    service = env.service(None)
    with pytest.raises(ManualIncomplete):
        service.start("software", "50-249")  # no Manual at all
    env.manual.create_from_template("user")
    with pytest.raises(ManualIncomplete):
        service.start("software", "50-249")  # template only
    assert env.queries.count("searches") == 0


def test_start_creates_a_search_in_the_zones_phase(env: Env) -> None:
    env.complete_manual()
    search_id = env.service(None).start("software", "50-249")
    assert env.status(search_id) == ("created", "zones")


def test_19_20_find_zones_saves_proposed_zones_with_sources_and_cost(env: Env) -> None:
    env.complete_manual()
    backend = FakeBackend([{"zones": [zone("Eindhoven"), zone("Berlin", "DE")]}], web_searches=2)
    service = env.service(backend)
    search_id = service.start("software", "50-249")
    result = service.find_zones(search_id)
    assert env.status(search_id) == ("created", "zones_proposed")
    assert len(result["zones"]) == 2
    for saved in result["zones"]:
        assert saved["sources"] and saved["sources"][0]["url"].startswith("https://")
        assert saved["status"] == "proposed"  # constraint 11: nothing chosen by the AI
    assert result["cost"]["cost_usd"] > 0 and result["cost"]["web_searches"] == 2
    row = env.queries.llm_calls(search_id)[0]
    assert row["search_id"] == search_id and row["agent"] == "hubs" and row["web_searches"] == 2
    assert service.zones(search_id) == result


def test_a_second_find_on_the_same_search_is_refused(env: Env) -> None:
    env.complete_manual()
    service = env.service(FakeBackend([{"zones": [zone("A")]}, {"zones": [zone("B")]}]))
    search_id = service.start("software", "50-249")
    service.find_zones(search_id)
    with pytest.raises(SearchError, match="già state cercate"):
        service.find_zones(search_id)
    assert len(service.zones(search_id)["zones"]) == 1


@pytest.mark.parametrize(
    ("reply", "error", "call_status"),
    [
        ("not json", SchemaViolation, "out_of_schema"),
        (RuntimeError("down"), GatewayError, "error"),
    ],
)
def test_8_failure_marks_the_search_failed_and_a_new_one_works(
    env: Env, reply: Any, error: type[Exception], call_status: str
) -> None:
    env.complete_manual()
    calls = {"n": 0}

    def handler(request: Any) -> Any:
        calls["n"] += 1
        if calls["n"] == 1:
            if isinstance(reply, Exception):
                raise reply
            return reply
        return {"zones": [zone("A")]}

    service = env.service(FakeBackend(handler=handler))
    first = service.start("software", "50-249")
    with pytest.raises(error):
        service.find_zones(first)
    assert env.status(first) == ("failed", "zones_failed")
    assert env.queries.count("zones") == 0
    assert [c["status"] for c in env.queries.llm_calls(first)] == [call_status]
    second = service.start("software", "50-249")
    assert len(service.find_zones(second)["zones"]) == 1


def test_empty_result_fails_the_search_with_a_clear_message(env: Env) -> None:
    env.complete_manual()
    service = env.service(FakeBackend([{"zones": []}]))
    search_id = service.start("software", "50-249")
    with pytest.raises(SearchError, match="Non ho trovato zone"):
        service.find_zones(search_id)
    assert env.status(search_id) == ("failed", "no_zones")


def test_zones_without_a_valid_source_are_all_dropped_and_search_fails(env: Env) -> None:
    env.complete_manual()
    service = env.service(FakeBackend([{"zones": [zone("A", sources=[])]}]))
    search_id = service.start("software", "50-249")
    with pytest.raises(SearchError):
        service.find_zones(search_id)
    assert env.queries.count("zones") == 0


def test_find_without_an_agent_is_a_503_error(env: Env) -> None:
    env.complete_manual()
    service = env.service(None)
    search_id = service.start("software", "50-249")
    with pytest.raises(SearchError, match="chiave di Claude") as info:
        service.find_zones(search_id)
    assert info.value.kind == "unavailable"
    assert env.status(search_id) == ("created", "zones")


def test_16_select_only_by_the_user_and_only_proposed_zones(env: Env) -> None:
    env.complete_manual()
    service = env.service(FakeBackend([{"zones": [zone("A"), zone("B")]}]))
    search_id = service.start("software", "50-249")
    found = service.find_zones(search_id)
    assert {z["status"] for z in found["zones"]} == {"proposed"}
    a, b = (z["id"] for z in found["zones"])
    before = env.counts()
    for bad in ([], [9999]):
        with pytest.raises(SearchError) as info:
            service.select(search_id, bad)
        assert info.value.kind == "bad_choice"
    assert env.counts() == before
    assert {z["status"] for z in service.zones(search_id)["zones"]} == {"proposed"}
    chosen = service.select(search_id, [b])
    assert {z["id"]: z["status"] for z in chosen["zones"]} == {a: "proposed", b: "selected"}
    assert chosen["search"]["phase"] == "zones_selected"


def test_unknown_search_is_a_404_error(env: Env) -> None:
    service = env.service(None)
    for call in (service.zones, service.find_zones, lambda i: service.select(i, [1])):
        with pytest.raises(SearchError) as info:
            call(42)
        assert info.value.kind == "not_found"


def test_1_row_counts_never_decrease_across_the_flow(env: Env) -> None:
    env.complete_manual()
    service = env.service(FakeBackend([{"zones": [zone("A")]}, "garbage", {"zones": []}]))
    last = env.counts()

    def check() -> None:
        nonlocal last
        now = env.counts()
        assert all(now[t] >= last[t] for t in TABLES)
        last = now

    ids = [service.start("software", "50-249") for _ in range(3)]
    check()
    zone_id = service.find_zones(ids[0])["zones"][0]["id"]
    check()
    service.select(ids[0], [zone_id])
    check()
    for search_id in ids[1:]:
        with pytest.raises((SchemaViolation, SearchError)):
            service.find_zones(search_id)
        check()


class StubHubs:
    """A Hubs agent that raises or returns what it is given, without any Gateway."""

    def __init__(self, outcome: BaseException | Any) -> None:
        self.outcome = outcome

    def find_zones(self, *args: Any, **kwargs: Any) -> Any:
        if isinstance(self.outcome, BaseException):
            raise self.outcome
        return self.outcome


def stub_service(env: Env, outcome: Any) -> SearchService:
    return SearchService(env.manual, StubHubs(outcome), env.db, env.queries)  # type: ignore[arg-type]


def test_any_exception_during_find_leaves_the_search_failed_not_running(env: Env) -> None:
    env.complete_manual()
    # A non-Gateway error from the backend is wrapped by the Gateway; a stub raises it raw.
    service = env.service(FakeBackend(handler=lambda request: 1 / 0))
    first = service.start("software", "50-249")
    with pytest.raises(GatewayError):
        service.find_zones(first)
    assert env.status(first) == ("failed", "zones_failed")
    for error in (RuntimeError("boom"), KeyboardInterrupt()):
        stub = stub_service(env, error)
        search_id = stub.start("software", "50-249")
        with pytest.raises(type(error)):
            stub.find_zones(search_id)
        assert env.status(search_id) == ("failed", "zones_failed")


def test_zones_that_the_database_refuses_become_a_clean_search_error(env: Env) -> None:
    env.complete_manual()
    bad = Zone.model_construct(
        name="A", country="NL", reason="", sources=[], estimated_companies=None
    )
    service = stub_service(env, SimpleNamespace(zones=[bad]))
    search_id = service.start("software", "50-249")
    with pytest.raises(SearchError) as info:
        service.find_zones(search_id)
    assert info.value.kind == "upstream" and "non sono valide" in str(info.value)
    assert env.status(search_id) == ("failed", "zones_failed")
    assert env.queries.count("zones") == 0


def test_recover_interrupted_fails_stuck_searches_and_is_idempotent(env: Env) -> None:
    env.complete_manual()
    service = env.service(None)
    stuck, fine = service.start("software", "50-249"), service.start("software", "50-249")
    env.db.set_search_status(stuck, "running", "finding_zones")
    assert service.recover_interrupted() == 1
    assert env.status(stuck) == ("failed", "interrupted")
    assert env.status(fine) == ("created", "zones")
    assert service.recover_interrupted() == 0


def test_find_and_select_are_refused_while_running_or_after_failure(env: Env) -> None:
    env.complete_manual()
    service = env.service(FakeBackend([{"zones": [zone("A")]}]))
    search_id = service.start("software", "50-249")
    zone_id = service.find_zones(search_id)["zones"][0]["id"]
    env.db.set_search_status(search_id, "running", "finding_zones")
    for call in (service.find_zones, lambda i: service.select(i, [zone_id])):
        with pytest.raises(SearchError, match="ancora in corso") as info:
            call(search_id)
        assert info.value.kind == "conflict"
    env.db.set_search_status(search_id, "failed", "zones_failed")
    for call in (service.find_zones, lambda i: service.select(i, [zone_id])):
        with pytest.raises(SearchError, match="è fallita") as info:
            call(search_id)
        assert info.value.kind == "conflict"
    assert {z["status"] for z in service.zones(search_id)["zones"]} == {"proposed"}


def test_select_on_a_search_without_zones_is_a_bad_choice(env: Env) -> None:
    env.complete_manual()
    service = env.service(None)
    search_id = service.start("software", "50-249")
    with pytest.raises(SearchError) as info:
        service.select(search_id, [1])
    assert info.value.kind == "bad_choice"


def test_a_zone_of_another_search_cannot_be_selected(env: Env) -> None:
    env.complete_manual()
    service = env.service(FakeBackend([{"zones": [zone("A")]}, {"zones": [zone("B", "DE")]}]))
    first, second = service.start("software", "50-249"), service.start("software", "50-249")
    service.find_zones(first)
    other = service.find_zones(second)["zones"][0]["id"]
    before = env.counts()
    with pytest.raises(SearchError) as info:
        service.select(first, [other])
    assert info.value.kind == "bad_choice" and env.counts() == before
    assert {z["status"] for z in service.zones(first)["zones"]} == {"proposed"}
    assert {z["status"] for z in service.zones(second)["zones"]} == {"proposed"}
