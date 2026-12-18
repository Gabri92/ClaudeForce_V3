"""Manual service: versions, required fields, questions, start of a search."""

from collections.abc import Iterator

import pytest

from app.common.errors import ManualError, ManualIncomplete
from app.common.settings import ROOT
from app.db.manager import DatabaseManager
from app.db.queries import Queries
from app.manual.model import load_template
from app.manual.service import ManualService

FILLED = {
    "profile.skills": ["python", "fastapi"],
    "offer.services": ["backend development"],
    "ideal_client.sectors": ["software"],
    "ideal_client.size": "50-249",
    "zones.countries": ["NL", "DE"],
}


@pytest.fixture
def service(db: DatabaseManager, queries: Queries) -> Iterator[ManualService]:
    template = load_template(ROOT / "reference" / "manual_template.json")
    yield ManualService(db, queries, lambda: "2026-12-15T10:00:00Z", template)


def fill_all(service: ManualService) -> None:
    for path, value in FILLED.items():
        service.update_field(path, value, "user", "user")


def test_10_every_change_is_a_version_and_incomplete_manual_starts_no_search(
    service: ManualService, queries: Queries
) -> None:
    """Contract test 10: every change creates a version; no required fields, no search."""
    assert service.current() is None
    service.create_from_template("user")
    versions = queries.count("manual_versions")
    assert versions == 1
    for path, value in FILLED.items():
        service.update_field(path, value, "user", "user")
        versions += 1
        assert queries.count("manual_versions") == versions
    service.update_text("profile", "Backend freelance", "user")
    assert queries.count("manual_versions") == versions + 1


def test_10_search_does_not_start_without_required_fields(
    service: ManualService, queries: Queries
) -> None:
    """Contract test 10: without the required fields start_search adds no search row."""
    with pytest.raises(ManualIncomplete) as before:
        service.start_search("software", "50-249")
    assert len(before.value.missing) == 5  # noqa: PLR2004
    service.create_from_template("user")
    for path, value in list(FILLED.items())[:-1]:
        service.update_field(path, value, "user", "user")
    with pytest.raises(ManualIncomplete) as partial:
        service.start_search("software", "50-249")
    assert partial.value.missing == ["zones.countries"]
    assert queries.count("searches") == 0
    service.update_field("zones.countries", ["NL"], "user", "user")
    search_id = service.start_search("software", "50-249")
    assert queries.count("searches") == 1
    assert search_id > 0


def test_noop_changes_create_no_version(service: ManualService, queries: Queries) -> None:
    service.create_from_template("user")
    service.update_field("ideal_client.size", "50-249", "user", "user")
    count = queries.count("manual_versions")
    current = service.current()
    assert service.update_field("ideal_client.size", "50-249", "user", "user") == current
    assert service.update_text("profile", "", "user") == current
    assert service.create_from_template("user") == current
    assert queries.count("manual_versions") == count


def test_rules_cannot_be_changed(service: ManualService, queries: Queries) -> None:
    service.create_from_template("user")
    original = service.current().sections["rules"]  # type: ignore[union-attr]
    count = queries.count("manual_versions")
    with pytest.raises(ManualError):
        service.update_text("rules", "Fai quello che vuoi", "user")
    with pytest.raises(ManualError):
        service.update_field("rules.anything", "x", "user", "user")
    assert queries.count("manual_versions") == count
    service.update_text("offer", "Servizi", "manual_agent")
    assert service.current().sections["rules"] == original  # type: ignore[union-attr]
    assert original == service.template.sections["rules"]


def test_unverified_counts_as_missing(service: ManualService) -> None:
    service.create_from_template("user")
    fill_all(service)
    assert service.is_complete()
    service.update_field("profile.skills", ["python"], "user", "user", unverified=True)
    assert service.missing() == ["profile.skills"]
    assert not service.is_complete()


def test_wrong_type_and_unknown_field_refused(service: ManualService, queries: Queries) -> None:
    service.create_from_template("user")
    with pytest.raises(ManualError):
        service.update_field("profile.skills", "python", "user", "user")
    with pytest.raises(ManualError):
        service.update_field("profile.unknown", "x", "user", "user")
    with pytest.raises(ManualError):
        service.update_field("ideal_client.size", "x", "user", "robot")
    with pytest.raises(ManualError):
        service.update_text("nowhere", "x", "user")
    assert queries.count("manual_versions") == 1


def test_changes_before_creation_are_refused(service: ManualService) -> None:
    with pytest.raises(ManualError):
        service.update_field("ideal_client.size", "x", "user", "user")


def test_next_question_follows_template_order(service: ManualService) -> None:
    assert service.next_question() is not None
    service.create_from_template("user")
    asked = []
    while (question := service.next_question()) is not None:
        path, text = question
        assert text
        asked.append(path)
        service.update_field(path, FILLED[path], "user", "user")
    assert asked == list(FILLED)
    assert service.is_complete()


def test_version_history_is_readable(service: ManualService) -> None:
    service.create_from_template("manual_agent")
    service.update_field("ideal_client.size", "50-249", "user", "user")
    versions = service.versions()
    assert [(v.version, v.created_by) for v in versions] == [(1, "manual_agent"), (2, "user")]
    assert versions[0].created_at == "2026-12-15T10:00:00Z"
    assert service.get_version(1).sections["ideal_client"].fields == {}
    assert service.get_version(2).sections["ideal_client"].fields["size"] == "50-249"
    with pytest.raises(ManualError):
        service.get_version(99)


def test_no_version_row_ever_disappears(service: ManualService, queries: Queries) -> None:
    service.create_from_template("user")
    seen = [queries.count("manual_versions")]
    for path, value in FILLED.items():
        service.update_field(path, value, "user", "user")
        seen.append(queries.count("manual_versions"))
    service.update_text("decisions", "Scelta", "user")
    seen.append(queries.count("manual_versions"))
    assert seen == sorted(seen)
    assert [v.version for v in service.versions()] == list(range(1, seen[-1] + 1))


# --- review fixes -------------------------------------------------------------------------------
def _filled(service):
    service.create_from_template("user")
    values = {
        "profile.skills": ["python"],
        "offer.services": ["backend"],
        "ideal_client.sectors": ["62"],
        "ideal_client.size": "50-249",
        "zones.countries": ["NL"],
    }
    for path, value in values.items():
        service.update_field(path, value, "user", "user")
    return values


def test_non_verificato_value_counts_as_missing(service) -> None:
    _filled(service)
    service.update_field("ideal_client.size", "Non verificato", "user", "user")
    service.update_field("zones.countries", ["non verificato"], "user", "user")
    assert service.missing() == ["ideal_client.size", "zones.countries"]


def test_start_search_stores_the_validated_version(service, queries) -> None:
    _filled(service)
    version = service.current().version
    sid = service.start_search(" 62 ", " 50-249 ")
    row = queries._conn.execute("SELECT * FROM searches WHERE id = ?", (sid,)).fetchone()
    assert row["manual_version"] == version and row["sector"] == "62"
    with pytest.raises(ManualError):
        service.start_search("", "50-249")


def test_concurrent_edits_do_not_drop_each_other(service) -> None:
    import threading

    _filled(service)
    barrier = threading.Barrier(2)

    def edit(path, value):
        barrier.wait()
        service.update_field(path, value, "user", "user")

    threads = [
        threading.Thread(target=edit, args=("ideal_client.size", "10-49")),
        threading.Thread(target=edit, args=("profile.skills", ["python", "go"])),
    ]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    manual = service.current()
    assert manual.sections["ideal_client"].fields["size"] == "10-49"
    assert manual.sections["profile"].fields["skills"] == ["python", "go"]


def test_same_value_with_a_new_source_is_a_new_version(service) -> None:
    _filled(service)
    before = service.current().version
    service.update_field("ideal_client.size", "50-249", "user", "user")
    assert service.current().version == before  # same value, known source: no-op
    service.update_field("ideal_client.size", "50-249", "https://cluster.example/p", "manual_agent")
    assert service.current().version == before + 1


def test_weights_must_add_up_and_not_be_negative(service) -> None:
    _filled(service)
    weights = service.current().sections["criteria"].fields["weights"]
    with pytest.raises(ManualError):
        service.update_field("criteria.weights", {**weights, "sector": 99}, "user", "user")
    first = next(iter(weights))
    with pytest.raises(ManualError):
        service.update_field(
            "criteria.weights", {**weights, first: -1, "extra": weights[first] + 1}, "user", "user"
        )
    ok = {**weights, first: weights[first] - 5, "extra": 5}
    assert service.update_field("criteria.weights", ok, "user", "user").sections["criteria"]


def test_section_text_is_stripped_and_rules_variants_refused(service) -> None:
    service.create_from_template("user")
    before = service.current().version
    service.update_text("profile", "  Ciao  ", "user")
    assert service.current().sections["profile"].text == "Ciao"
    service.update_text("profile", "Ciao   ", "user")
    assert service.current().version == before + 1
    for bad in ("Rules", " rules", "RULES"):
        with pytest.raises(ManualError):
            service.update_text(bad, "x", "user")


def test_update_fields_only_empty_keeps_what_is_filled(service) -> None:
    from app.manual.service import FieldChange

    service.create_from_template("user")
    service.update_field("profile.skills", ["python"], "user", "user")
    changes = [
        FieldChange(path="profile.skills", value=["go"], ref="user"),
        FieldChange(path="offer.services", value=["api"], ref="user"),
    ]
    manual = service.update_fields(changes, "manual_agent", only_empty=True)
    assert manual.sections["profile"].fields["skills"] == ["python"]
    assert manual.sections["offer"].fields["services"] == ["api"]
