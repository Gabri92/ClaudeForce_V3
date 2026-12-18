"""Metrics: the numbers of the Metriche page (API) and a static check of the page."""
# ruff: noqa: F811, F401

import re

import pytest

from app.common.models import Band, CompanyStatus
from app.main import WEB_DIR
from tests.test_api_companies import Data, client, evaluation, services, settings


@pytest.fixture
def data(services) -> Data:
    data = Data(services)
    data.add("Alpha", CompanyStatus.TO_EVALUATE, evaluation(90, Band.HIGH))
    data.add("Beta", CompanyStatus.TO_EVALUATE, evaluation(80, Band.HIGH))
    data.add("Gamma", CompanyStatus.CONTACT_MISSING, evaluation(10, Band.MINIMAL))
    data.add("Delta", CompanyStatus.TO_EVALUATE)
    return data


def post(client, company_id: int, action: str, body: dict | None = None):
    return client.post(f"/api/companies/{company_id}/{action}", json=body or {})


def test_an_empty_database_gives_zero_numbers(client) -> None:
    body = client.get("/api/metrics").json()
    assert body["funnel"] == {
        "contacted": 0, "replied": 0, "client": 0, "replied_or_client": 0, "reply_rate": None
    }  # fmt: skip
    assert body["weeks"] == [] and body["feedback"] == {} and body["statuses"] == {}
    assert body["costs"]["cost_usd"] == 0 and body["costs"]["searches"] == 0


def test_funnel_weeks_and_rate_follow_what_the_user_recorded(client, data) -> None:
    ids = data.ids
    post(client, ids["Alpha"], "contact", {"outcome": "contacted"})
    post(client, ids["Alpha"], "contact", {"outcome": "replied"})
    post(client, ids["Beta"], "contact", {"outcome": "contacted"})
    post(client, ids["Gamma"], "contact", {"outcome": "contacted"})
    post(client, ids["Gamma"], "contact", {"outcome": "client"})
    post(client, ids["Beta"], "contact/undo")  # no longer contacted: out of the funnel
    body = client.get("/api/metrics").json()
    assert body["funnel"] == {
        "contacted": 2, "replied": 1, "client": 1, "replied_or_client": 2, "reply_rate": 1.0
    }  # fmt: skip
    # 2026-12-15 is a Tuesday: its week starts on Monday the 14th. Undone events stay history.
    assert body["weeks"] == [{"week": "2026-12-14", "contacted": 3, "replied": 1, "client": 1}]
    assert body["statuses"]["contacted"] == 2


def test_feedback_is_counted_by_the_band_of_the_evaluation(client, data) -> None:
    ids = data.ids
    post(client, ids["Alpha"], "feedback", {"verdict": "not_fit"})
    post(client, ids["Alpha"], "feedback", {"verdict": "fit"})  # the latest verdict counts
    post(client, ids["Beta"], "feedback", {"verdict": "not_fit"})
    post(client, ids["Gamma"], "feedback", {"verdict": "fit"})
    post(client, ids["Delta"], "feedback", {"verdict": "fit"})
    body = client.get("/api/metrics").json()
    assert body["feedback"] == {
        "high": {"fit": 1, "not_fit": 1},
        "minimal": {"fit": 1, "not_fit": 0},
        "none": {"fit": 1, "not_fit": 0},
    }


def test_costs_come_from_the_recorded_calls(client, services, data) -> None:
    services.db.add_llm_call(
        agent="evaluator", model="m", input_tokens=1, output_tokens=1, web_searches=2,
        cost_usd=0.25, status="ok", search_id=data.search_id,
    )  # fmt: skip
    costs = client.get("/api/metrics").json()["costs"]
    assert (costs["calls"], costs["web_searches"], costs["cost_usd"]) == (1, 2, 0.25)
    assert costs["searches"] == 1 and costs["evaluated"] == 3


def test_the_metrics_page_is_served_and_only_reads() -> None:
    script = (WEB_DIR / "metriche.js").read_text(encoding="utf-8")
    page = (WEB_DIR / "metriche.html").read_text(encoding="utf-8")
    assert re.search(r"<title>Metriche[^<]*</title>", page) and 'lang="it"' in page
    for forbidden in ("innerHTML", "outerHTML", "insertAdjacentHTML", "eval(", ".href ="):
        assert forbidden not in script and forbidden not in page
    assert re.findall(r'"POST", "([^"]+)"', script) == ["/metrics/calibration"]
    assert "PUT" not in script and "DELETE" not in script and script.count('"X-ClaudeForce"') == 1
    assert "Server non raggiungibile: riprova." in script and "loadSeq" in script
