"""Manual proposals: an agent proposes, only the user's confirmation changes the Manual."""

from collections.abc import Iterator
from typing import Any

import pytest

from app.common.errors import ManualError
from app.common.settings import ROOT
from app.db.manager import DatabaseManager
from app.db.queries import Queries
from app.manual.model import load_template
from app.manual.service import ManualService

URL = "https://example.org/source"
CHANGE = {"path": "profile.skills", "value": ["rust"], "reason": "seen", "source_ref": URL}
KNOWN = {"url": URL, "zone": "Eindhoven", "checked_on": "2026-12-15", "reading_allowed": True}
DECISION = {"on": "2026-12-15", "text": "skip agencies", "source_ref": URL}
WEIGHTS = {
    "weights": {"sector": 25, "size": 10, "technical_fit": 30, "need_signals": 20, "remote": 15},
    "source_ref": URL,
}


@pytest.fixture
def service(db: DatabaseManager, queries: Queries) -> Iterator[ManualService]:
    template = load_template(ROOT / "reference" / "manual_template.json")
    svc = ManualService(db, queries, lambda: "2026-12-15T10:00:00Z", template)
    svc.create_from_template("user")
    yield svc


def snapshot(service: ManualService, queries: Queries) -> tuple[Any, int]:
    current = service.current()
    assert current is not None
    return current.model_dump(), queries.count("manual_versions")


def test_16_proposal_changes_nothing_until_confirmed(
    service: ManualService, queries: Queries
) -> None:
    """Contract test 16: a proposal or a rejection leaves the Manual untouched."""
    before = snapshot(service, queries)
    ids = [
        service.propose("manual_change", CHANGE),
        service.propose("known_source", KNOWN),
        service.propose("decision", DECISION),
        service.propose("weights", WEIGHTS),
    ]
    assert snapshot(service, queries) == before
    assert len(service.pending_proposals()) == len(ids)
    for proposal_id in ids:
        service.reject_proposal(proposal_id)
    assert snapshot(service, queries) == before
    assert service.pending_proposals() == []


def test_16_confirm_makes_exactly_one_user_version(
    service: ManualService, queries: Queries
) -> None:
    """Contract test 16: confirming applies the change as one version by the user."""
    _, versions = snapshot(service, queries)
    proposal_id = service.propose("manual_change", CHANGE)
    manual = service.confirm_proposal(proposal_id)
    assert queries.count("manual_versions") == versions + 1
    assert manual.created_by == "user"
    assert manual.sections["profile"].fields["skills"] == ["rust"]
    last = manual.sections["profile"].sources[-1]
    assert last.ref == URL
    assert str(proposal_id) in last.note
    assert queries.proposal(proposal_id)["status"] == "confirmed"  # type: ignore[index]


def test_16_other_types_apply_to_their_section(service: ManualService) -> None:
    service.confirm_proposal(service.propose("known_source", KNOWN))
    service.confirm_proposal(service.propose("decision", DECISION))
    manual = service.confirm_proposal(service.propose("weights", WEIGHTS))
    assert manual.sections["known_sources"].fields["items"] == [KNOWN]
    assert manual.sections["decisions"].fields["items"] == [
        {"on": "2026-12-15", "text": "skip agencies"}
    ]
    assert manual.sections["criteria"].fields["weights"] == WEIGHTS["weights"]


def test_16_decided_proposals_cannot_be_decided_again(
    service: ManualService, queries: Queries
) -> None:
    """Contract test 16: double confirm and confirm after reject are refused."""
    confirmed = service.propose("manual_change", CHANGE)
    service.confirm_proposal(confirmed)
    versions = queries.count("manual_versions")
    with pytest.raises(ManualError):
        service.confirm_proposal(confirmed)
    with pytest.raises(ManualError):
        service.reject_proposal(confirmed)
    rejected = service.propose("decision", DECISION)
    service.reject_proposal(rejected)
    with pytest.raises(ManualError):
        service.confirm_proposal(rejected)
    with pytest.raises(ManualError):
        service.confirm_proposal(999)
    assert queries.count("manual_versions") == versions


def test_16_invalid_proposals_are_refused(service: ManualService, queries: Queries) -> None:
    """Contract test 16: unknown path, rules, bad weights, no source: nothing is stored."""
    bad_weights = {**WEIGHTS, "weights": {"sector": 1}}
    cases: list[tuple[str, dict[str, Any]]] = [
        ("manual_change", {**CHANGE, "path": "profile.nope"}),
        ("manual_change", {**CHANGE, "path": "rules.text"}),
        ("manual_change", {**CHANGE, "value": "not a list"}),
        ("manual_change", {**CHANGE, "source_ref": ""}),
        ("manual_change", {**CHANGE, "extra": 1}),
        ("weights", bad_weights),
        ("known_source", {**KNOWN, "url": "ftp://x"}),
        ("unknown", CHANGE),
    ]
    for type_name, payload in cases:
        with pytest.raises(ManualError):
            service.propose(type_name, payload)
    assert queries.count("proposals") == 0


def test_16_failing_application_leaves_proposal_pending(
    service: ManualService, db: DatabaseManager, queries: Queries
) -> None:
    """Contract test 16: a proposal invalid at confirm time stays pending."""
    proposal_id = db.add_proposal("manual_change", {**CHANGE, "path": "profile.nope"})
    _, versions = snapshot(service, queries)
    with pytest.raises(ManualError):
        service.confirm_proposal(proposal_id)
    assert queries.proposal(proposal_id)["status"] == "pending"  # type: ignore[index]
    assert queries.count("manual_versions") == versions


def test_16_proposals_are_never_deleted(service: ManualService, queries: Queries) -> None:
    """Contract test 16 and 1: proposal rows only grow."""
    counts = []
    for payload in (CHANGE, CHANGE):
        proposal_id = service.propose("manual_change", payload)
        counts.append(queries.count("proposals"))
        service.reject_proposal(proposal_id)
        counts.append(queries.count("proposals"))
    assert counts == sorted(counts) and counts[-1] == 2  # noqa: PLR2004


def test_16_propose_never_saves(service: ManualService, monkeypatch: pytest.MonkeyPatch) -> None:
    """Contract test 16: propose and reject never reach _save or any Manual writer."""

    def boom(*_args: Any, **_kwargs: Any) -> None:
        raise AssertionError("the Manual was written")

    monkeypatch.setattr(service, "_save", boom)
    monkeypatch.setattr(service._db, "add_manual_version", boom)
    for type_name, payload in (
        ("manual_change", CHANGE),
        ("known_source", KNOWN),
        ("decision", DECISION),
        ("weights", WEIGHTS),
    ):
        service.reject_proposal(service.propose(type_name, payload))


# --- review fixes -------------------------------------------------------------------------------
def test_16_confirm_is_atomic_when_saving_fails(
    service: ManualService, queries: Queries, db: DatabaseManager, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Contract test 16: a failure while saving leaves the proposal pending and no version."""
    proposal_id = service.propose("manual_change", CHANGE)
    before = snapshot(service, queries)

    def boom(*_args: Any) -> int:
        raise RuntimeError("disk full")

    monkeypatch.setattr(db, "_insert_version", boom)
    with pytest.raises(RuntimeError):
        service.confirm_proposal(proposal_id)
    assert snapshot(service, queries) == before
    assert queries.proposal(proposal_id)["status"] == "pending"  # type: ignore[index]


def test_16_two_services_confirming_the_same_proposal_make_one_version(
    service: ManualService, queries: Queries, db: DatabaseManager
) -> None:
    other = ManualService(db, queries, lambda: "2026-12-15T10:00:00Z", service.template)
    proposal_id = service.propose("decision", DECISION)
    _, versions = snapshot(service, queries)
    service.confirm_proposal(proposal_id)
    with pytest.raises(ManualError):
        other.confirm_proposal(proposal_id)
    assert queries.count("manual_versions") == versions + 1
    assert len(service.current().sections["decisions"].fields["items"]) == 1  # type: ignore[union-attr]


def test_16_stale_confirm_is_refused_without_marking(
    service: ManualService, queries: Queries, db: DatabaseManager
) -> None:
    proposal_id = service.propose("manual_change", CHANGE)
    manual = service.current()
    assert manual is not None
    # the Manual moves on after the base version was read but before the save
    db.add_manual_version({"sections": {}}, "user")
    from app.db.manager import VersionConflict

    with pytest.raises(VersionConflict):
        db.confirm_proposal_with_version(proposal_id, {"sections": {}}, "user", manual.version)
    assert queries.proposal(proposal_id)["status"] == "pending"  # type: ignore[index]


def test_16_proposal_that_changes_nothing_stays_pending(service: ManualService) -> None:
    service.update_field("profile.skills", ["rust"], URL, "user")
    proposal_id = service.propose("manual_change", CHANGE)  # same value, source already known
    with pytest.raises(ManualError, match="nulla"):
        service.confirm_proposal(proposal_id)
    assert [p["id"] for p in service.pending_proposals()] == [proposal_id]


def test_item_lists_change_only_through_their_own_proposals(service: ManualService) -> None:
    for path in ("known_sources.items", "decisions.items"):
        bad = {"path": path, "value": [{"x": 1}], "reason": "r", "source_ref": URL}
        with pytest.raises(ManualError):
            service.propose("manual_change", bad)


@pytest.mark.parametrize(
    "payload",
    [
        {**CHANGE, "source_ref": "http://"},
        {**CHANGE, "source_ref": "https://exa mple.org/x"},
        {**CHANGE, "source_ref": "javascript:alert(1)"},
        {**CHANGE, "source_ref": "https://example.org/" + "a" * 3000},
        {**CHANGE, "reason": "x" * 5000},
        {**CHANGE, "value": ["a" * 100] * 100},
    ],
)
def test_oversized_or_malformed_payloads_are_refused(
    service: ManualService, payload: dict[str, Any]
) -> None:
    with pytest.raises(ManualError):
        service.propose("manual_change", payload)


def test_dates_are_checked(service: ManualService) -> None:
    with pytest.raises(ManualError):
        service.propose("decision", {**DECISION, "on": "ieri"})
    with pytest.raises(ManualError):
        service.propose("known_source", {**KNOWN, "checked_on": "2026-13-45"})
