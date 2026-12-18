"""Zones in the database: proposed by the Hubs agent, chosen by the user (no network)."""

import pytest

from app.common.models import SourceLink, Zone
from app.common.urls import is_web_url
from app.db.manager import DatabaseManager
from app.db.queries import Queries

GOOD = "https://example.org/hubs"


def _zone(
    name: str = "Eindhoven", country: str = "NL", *urls: str, reason: str = "cluster"
) -> Zone:
    links = [SourceLink(url=u, title="t") for u in (urls or (GOOD,))]
    return Zone(name=name, country=country, reason=reason, sources=links)


@pytest.fixture
def search_id(db: DatabaseManager) -> int:
    db.add_manual_version({}, "user")
    return db.create_search(1, "62", "50-249")


def _tables(queries: Queries) -> dict[str, int]:
    return {t: queries.count(t) for t in ("zones", "search_zones", "searches", "manual_versions")}


def test_is_web_url() -> None:
    assert is_web_url("https://a.example/x?y=1") and is_web_url("http://a.example")
    for bad in ("", "javascript:alert(1)", "ftp://x.example", "https://", "https://u:p@x.example/",
                "https://a b.example", "/relative", "https://x.example:99999/",
                "https://a.example/" + "x" * 2000):  # fmt: skip
        assert not is_web_url(bad), bad


def test_saved_zones_always_have_a_source_link(
    db: DatabaseManager, queries: Queries, search_id: int
) -> None:
    """Contract test 19 (zone half): no zone without a valid source link is saved."""
    ids = db.save_proposed_zones(search_id, [_zone(), _zone("Lyon", "FR", GOOD, GOOD, "ftp://x")])
    zones = queries.search_zones(search_id)
    assert len(ids) == 2 and all(z["sources"] for z in zones)
    assert [s["url"] for s in zones[1]["sources"]] == [GOOD]  # deduped, invalid dropped
    before = _tables(queries)
    for bad in ([], ["javascript:alert(1)"], ["ftp://x"], ["https://u:p@x.example/"], ["https://"]):
        with pytest.raises(ValueError, match="zone without a valid source link: Torino"):
            db.save_proposed_zones(
                search_id,
                [_zone("Milano", "IT"), _zone("Torino", "IT", *bad)]
                if bad
                else [_zone("Milano", "IT"), _bare("Torino")],
            )
        assert _tables(queries) == before


def _bare(name: str) -> Zone:
    return Zone.model_construct(name=name, country="IT", reason="r", sources=[],
                                estimated_companies=None)  # fmt: skip


def test_unknown_search_raises(db: DatabaseManager, queries: Queries) -> None:
    with pytest.raises(KeyError):
        db.save_proposed_zones(99, [_zone()])
    assert queries.count("zones") == 0


def test_zones_are_unique_by_name_and_country_across_searches(
    db: DatabaseManager, queries: Queries, search_id: int
) -> None:
    other = db.create_search(1, "62", "50-249")
    first = db.save_proposed_zones(search_id, [_zone(reason="")])
    second = db.save_proposed_zones(
        other, [_zone(" eindhoven ", "nl", "https://b.example/", GOOD, reason="new reason")]
    )
    assert first == second and queries.count("zones") == 1 and queries.count("search_zones") == 2
    zone = queries.search_zones(other)[0]
    assert [s["url"] for s in zone["sources"]] == [GOOD, "https://b.example/"]
    assert zone["name"] == "Eindhoven" and zone["country"] == "NL"
    assert zone["reason"] == "new reason"  # existing reason was empty
    db.save_proposed_zones(other, [_zone(reason="ignored")])
    assert queries.search_zones(other)[0]["reason"] == "new reason"


def test_select_zones(db: DatabaseManager, queries: Queries, search_id: int) -> None:
    a, b, c = db.save_proposed_zones(search_id, [_zone("A"), _zone("B"), _zone("C")])
    db.select_zones(search_id, [a, b])
    status = lambda: {z["id"]: z["status"] for z in queries.search_zones(search_id)}  # noqa: E731
    assert status() == {a: "selected", b: "selected", c: "proposed"}
    db.select_zones(search_id, [c])
    assert status() == {a: "proposed", b: "proposed", c: "selected"}
    db.save_proposed_zones(search_id, [_zone("A")])  # linked zone keeps its status
    assert status()[c] == "selected"


def test_select_zones_refusals_write_nothing(
    db: DatabaseManager, queries: Queries, search_id: int
) -> None:
    other = db.create_search(1, "62", "50-249")
    a, b = db.save_proposed_zones(search_id, [_zone("A"), _zone("B")])
    (foreign,) = db.save_proposed_zones(other, [_zone("Z")])
    db.select_zones(search_id, [a])
    db._write("UPDATE search_zones SET status = 'done' WHERE zone_id = ?", (b,))
    before = queries.search_zones(search_id)
    for ids in ([], [999], [a, foreign], [a, b]):
        with pytest.raises(ValueError):
            db.select_zones(search_id, ids)
        assert queries.search_zones(search_id) == before
    with pytest.raises(KeyError):
        db.select_zones(99, [a])
    # a zone in another status is left alone when the selection changes
    (c,) = db.save_proposed_zones(search_id, [_zone("C")])
    db.select_zones(search_id, [c])
    states = {z["id"]: z["status"] for z in queries.search_zones(search_id)}
    assert states == {a: "proposed", b: "done", c: "selected"}


def test_no_row_count_decreases(db: DatabaseManager, queries: Queries, search_id: int) -> None:
    """Contract test 1 flavour: saving and selecting zones never removes rows."""
    counts = _tables(queries)
    ids = db.save_proposed_zones(search_id, [_zone("A"), _zone("B")])
    for step in (lambda: db.select_zones(search_id, ids[:1]),
                 lambda: db.select_zones(search_id, ids[1:]),
                 lambda: db.save_proposed_zones(search_id, [_zone("A", "NL", "https://c.example/")])
                 ):  # fmt: skip
        step()
        now = _tables(queries)
        assert all(now[t] >= counts[t] for t in counts)
        counts = now


def test_search_zones_order_is_stable(
    db: DatabaseManager, queries: Queries, search_id: int
) -> None:
    db.save_proposed_zones(
        search_id, [_zone("b", "NL"), _zone("A", "NL"), _zone("a", "DE"), _zone("C", "FR")]
    )
    order = [(z["name"], z["country"]) for z in queries.search_zones(search_id)]
    assert order == [("a", "DE"), ("A", "NL"), ("b", "NL"), ("C", "FR")]
    assert queries.search(search_id)["sector"] == "62" and queries.search(99) is None  # type: ignore[index]


def test_zone_without_name_or_country_is_refused(
    db: DatabaseManager, queries: Queries, search_id: int
) -> None:
    search = search_id
    link = SourceLink(url="https://a.example/x")
    for name, country in (("  ", "NL"), ("Eindhoven", " ")):
        zone = Zone.model_construct(
            name=name, country=country, reason="r", sources=[link], estimated_companies=None
        )
        with pytest.raises(ValueError):
            db.save_proposed_zones(search, [zone])
    assert queries.count("zones") == 0
