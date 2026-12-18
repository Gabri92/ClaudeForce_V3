"""Actions of the user on a company: contact, archive, exclude (contract tests 1, 12, 14)."""
# ruff: noqa: F811, F401

import pytest

from app.common.models import Band, CompanyStatus, FoundCompany
from app.db.manager import StatusConflict
from tests.test_api_companies import (
    SRC,
    Data,
    client,
    evaluation,
    services,
    settings,
)

TABLES = (
    "companies", "company_sources", "contacts", "evaluations", "status_history", "feedback",
    "exclusions", "proposals", "searches", "zones", "manual_versions",
)  # fmt: skip


@pytest.fixture
def data(services) -> Data:
    data = Data(services)
    data.add("Alpha", CompanyStatus.TO_EVALUATE, evaluation(90, Band.HIGH))
    data.add("Beta", CompanyStatus.CONTACT_MISSING, evaluation(40, Band.LOW))
    return data


def post(client, company_id: int, action: str, body: dict | None = None):
    return client.post(f"/api/companies/{company_id}/{action}", json=body or {})


def history(services, company_id: int) -> list[tuple]:
    rows = services.queries.status_history(company_id)
    return [(r["from_status"], r["to_status"], r["outcome"]) for r in reversed(rows)]


def test_14_contact_moves_to_contacted_with_date_and_outcome_then_undo(
    client,
    services,
    data,
) -> None:
    alpha = data.ids["Alpha"]
    body = post(client, alpha, "contact", {"outcome": "contacted", "note": "email sent by me"})
    assert body.status_code == 200
    assert body.json()["status"] == "contacted" and body.json()["counts"]["contacted"] == 1
    (last, *_) = services.queries.status_history(alpha)
    assert (last["to_status"], last["outcome"], last["note"]) == (
        "contacted", "contacted", "email sent by me"
    )  # fmt: skip
    assert last["at"] == "2026-12-15T10:00:00Z"
    listed = client.get("/api/companies", params={"view": "contacted"}).json()["companies"]
    assert [(c["name"], c["outcome"]) for c in listed] == [("Alpha", "contacted")]

    undone = post(client, alpha, "contact/undo").json()
    assert undone["status"] == "to_evaluate" and undone["counts"]["contacted"] == 0
    assert undone["counts"]["high"] == 1  # back in its band
    assert history(services, alpha)[-1] == ("contacted", "to_evaluate", None)


def test_the_outcome_moves_on_and_undo_goes_back_to_the_status_before_the_contact(
    client,
    services,
    data,
) -> None:
    beta = data.ids["Beta"]
    post(client, beta, "contact", {"outcome": "contacted"})
    post(client, beta, "contact", {"outcome": "replied"})
    assert post(client, beta, "contact", {"outcome": "replied"}).status_code == 409
    post(client, beta, "contact", {"outcome": "client"})
    listed = client.get("/api/companies", params={"view": "contacted"}).json()["companies"]
    assert listed[0]["outcome"] == "client"
    assert post(client, beta, "contact/undo").json()["status"] == "contact_missing"


def test_contacting_an_archived_company_or_undoing_a_not_contacted_one_is_refused(
    client, data
) -> None:
    alpha = data.ids["Alpha"]
    assert post(client, alpha, "contact/undo").status_code == 409
    post(client, alpha, "archive")
    assert post(client, alpha, "contact", {"outcome": "contacted"}).status_code == 409
    assert post(client, alpha, "archive").status_code == 409


def test_a_bad_outcome_or_unknown_company_is_refused(client, data) -> None:
    alpha = data.ids["Alpha"]
    assert post(client, alpha, "contact", {"outcome": "won"}).status_code == 422
    assert post(client, alpha, "contact", {}).status_code == 422
    assert post(client, 9999, "archive").status_code == 404


def test_archive_and_restore_come_back_to_the_same_status(client, services, data) -> None:
    beta = data.ids["Beta"]
    body = post(client, beta, "archive").json()
    assert body["status"] == "archived" and body["counts"]["archived"] == 1
    assert post(client, beta, "restore").json()["status"] == "contact_missing"
    post(client, beta, "contact", {"outcome": "contacted"})
    post(client, beta, "archive")
    assert post(client, beta, "restore").json()["status"] == "contacted"
    assert post(client, beta, "contact/undo").json()["status"] == "contact_missing"
    assert post(client, beta, "restore").status_code == 409  # not archived any more


def test_12_an_excluded_company_is_never_read_again_nor_proposed(
    client,
    services,
    data,
) -> None:
    alpha = data.ids["Alpha"]
    body = post(client, alpha, "exclude", {"reason": "not for me"}).json()
    assert body["status"] == "excluded"
    assert services.queries.is_excluded_domain("alpha.example")
    assert post(client, alpha, "restore").status_code == 409  # exclusion is for ever
    assert post(client, alpha, "exclude").status_code == 409
    again = FoundCompany(
        name="Alpha", website="https://alpha.example/", city="Eindhoven", country="NL",
        zone="Eindhoven", source_url=SRC,
    )  # fmt: skip
    saved = services.db.save_company(again, data.search_id, data.zone_id)
    assert (saved.id, saved.created, saved.visible) == (0, False, False)
    assert services.queries.companies_to_evaluate() == [
        c for c in services.queries.companies_to_evaluate() if c["name"] != "Alpha"
    ]
    assert services.db.add_evaluation(alpha, data.search_id, evaluation(50, Band.MEDIUM)) is False


def test_an_archived_company_that_comes_back_is_not_new(services, data) -> None:
    alpha = data.ids["Alpha"]
    services.db.archive_company(alpha)
    again = FoundCompany(
        name="Alpha", website="https://alpha.example/", city="Eindhoven", country="NL",
        zone="Eindhoven", source_url="https://other.example/list",
    )  # fmt: skip
    saved = services.db.save_company(again, data.search_id, data.zone_id)
    assert (saved.id, saved.created, saved.visible) == (alpha, False, False)


def test_the_runner_never_overwrites_an_archived_company(services, data) -> None:
    alpha = data.ids["Alpha"]
    services.db.archive_company(alpha)
    changed = services.db.set_company_status(
        alpha, CompanyStatus.TO_EVALUATE, only_from=("new", "to_evaluate", "contact_missing")
    )
    assert changed is False
    assert services.queries.company(alpha)["status"] == "archived"


def test_a_company_without_a_domain_is_excluded_by_status_only(services, data) -> None:
    nameless = FoundCompany(
        name="No Site", website="", city="Eindhoven", country="NL", zone="Eindhoven",
        source_url=SRC,
    )  # fmt: skip
    saved = services.db.save_company(nameless, data.search_id, data.zone_id)
    services.db.exclude_company(saved.id)
    assert services.queries.company(saved.id)["status"] == "excluded"
    assert services.queries.count("exclusions") == 0
    with pytest.raises(StatusConflict):
        services.db.exclude_company(saved.id)


def test_1_no_row_count_goes_down_after_every_action(client, services, data) -> None:
    before = {t: services.queries.count(t) for t in TABLES}
    alpha, beta = data.ids["Alpha"], data.ids["Beta"]
    post(client, alpha, "contact", {"outcome": "contacted"})
    post(client, alpha, "contact/undo")
    post(client, alpha, "archive")
    post(client, alpha, "restore")
    post(client, beta, "exclude", {"reason": "no"})
    after = {t: services.queries.count(t) for t in TABLES}
    assert all(after[t] >= before[t] for t in TABLES)
    assert after["status_history"] > before["status_history"] and after["exclusions"] == 1


def test_the_card_carries_its_history(client, data) -> None:
    alpha = data.ids["Alpha"]
    post(client, alpha, "archive")
    card = client.get(f"/api/companies/{alpha}").json()
    assert card["history"][0]["to_status"] == "archived"


def test_feedback_is_saved_as_history_and_shown_on_the_card(client, services, data) -> None:
    alpha = data.ids["Alpha"]
    first = post(client, alpha, "feedback", {"verdict": "fit", "reason": "  right size "}).json()
    assert [(f["verdict"], f["reason"]) for f in first["feedback"]] == [("fit", "right size")]
    post(client, alpha, "feedback", {"verdict": "not_fit"})
    card = client.get(f"/api/companies/{alpha}").json()
    assert [f["verdict"] for f in card["feedback"]] == ["not_fit", "fit"]  # newest first
    assert services.queries.count("feedback") == 2  # nothing replaced
    assert card["status"] == "to_evaluate"  # feedback does not change the status


def test_feedback_is_allowed_on_an_archived_company_and_checks_its_input(client, data) -> None:
    alpha = data.ids["Alpha"]
    post(client, alpha, "archive")
    assert post(client, alpha, "feedback", {"verdict": "fit"}).status_code == 200
    assert post(client, alpha, "feedback", {"verdict": "maybe"}).status_code == 422
    assert (
        post(client, alpha, "feedback", {"verdict": "fit", "reason": "x" * 501}).status_code == 422
    )
    assert post(client, 9999, "feedback", {"verdict": "fit"}).status_code == 404
