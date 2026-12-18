"""Weights calibration from the feedback: a proposal the user confirms (contract test 16)."""
# ruff: noqa: F811, F401

import pytest

from app.common.models import Band, CompanyStatus, CriterionScore, Evaluation
from app.manual.calibration import calibrate
from tests.test_api_companies import Data, client, services, settings

WEIGHTS = {"sector": 20, "size": 15, "technical_fit": 30, "need_signals": 20, "remote": 15}


def sample(verdict: str, **criteria: int) -> dict:
    return {"verdict": verdict, "criteria": criteria}


def test_a_criterion_that_tells_fit_from_not_fit_gains_weight_and_the_total_stays() -> None:
    samples = [
        sample("fit", sector=90, size=50), sample("fit", sector=80, size=50),
        sample("not_fit", sector=20, size=50), sample("not_fit", sector=30, size=50),
    ]  # fmt: skip
    new, evidence = calibrate({"sector": 20, "size": 20, "other": 10}, samples, 0.5)
    assert sum(new.values()) == 50 and new["other"] == 10  # no data: untouched
    assert new["sector"] > 20 and new["size"] < 20  # size says nothing: it gives weight away
    assert [e["criterion"] for e in evidence] == ["sector", "size"]


def test_no_gap_means_no_change_and_rounding_keeps_the_total() -> None:
    same = [sample("fit", sector=50), sample("not_fit", sector=50)]
    assert calibrate({"sector": 20, "size": 10}, same, 0.3)[0] == {"sector": 20, "size": 10}
    odd = [sample("fit", a=90, b=70, c=80), sample("not_fit", a=10, b=30, c=60)]
    new, _ = calibrate({"a": 33, "b": 33, "c": 34}, odd, 0.37)
    assert sum(new.values()) == 100 and all(isinstance(v, int) and v >= 0 for v in new.values())


def evaluated(data: Data, name: str, verdict: str, client, **criteria: int) -> None:
    ev = Evaluation(
        score=50, band=Band.MEDIUM, rationale="r", prompt_version="1", model="m",
        criteria=[CriterionScore(name=k, value=v) for k, v in criteria.items()],
    )  # fmt: skip
    cid = data.add(name, CompanyStatus.TO_EVALUATE, ev)
    client.post(f"/api/companies/{cid}/feedback", json={"verdict": verdict})


@pytest.fixture
def ready(client, services) -> Data:
    client.post("/api/manual")  # the Manual from the template, with the default weights
    return Data(services)


def test_16_not_enough_feedback_proposes_nothing(client, ready) -> None:
    evaluated(ready, "A", "fit", client, sector=90)
    body = client.post("/api/metrics/calibration").json()
    assert body["proposed"] is False and body["reason"] == "not_enough"
    assert body["counts"] == {"fit": 1, "not_fit": 0} and body["needed"] == 3
    assert client.get("/api/manual/proposals").json() == []


def test_16_enough_feedback_makes_a_pending_proposal_that_changes_nothing_until_confirmed(
    client, ready
) -> None:
    for i in range(3):
        evaluated(ready, f"Fit{i}", "fit", client, sector=90, size=50, technical_fit=80)
        evaluated(ready, f"No{i}", "not_fit", client, sector=20, size=50, technical_fit=30)
    version = client.get("/api/manual").json()["manual"]["version"]
    body = client.post("/api/metrics/calibration").json()
    assert body["proposed"] is True and sum(body["weights"].values()) == 100
    assert body["weights"]["sector"] > WEIGHTS["sector"]
    assert body["weights"]["need_signals"] == WEIGHTS["need_signals"]  # no data: untouched
    assert body["weights"]["size"] < WEIGHTS["size"]
    state = client.get("/api/manual").json()
    assert state["manual"]["version"] == version  # still the old Manual
    assert state["manual"]["sections"]["criteria"]["fields"]["weights"] == WEIGHTS
    (proposal,) = client.get("/api/manual/proposals").json()
    assert (proposal["id"], proposal["type"]) == (body["proposal_id"], "weights")
    # A second request while one is pending is refused: no duplicate proposals.
    assert client.post("/api/metrics/calibration").status_code == 409
    confirmed = client.post(f"/api/proposals/{proposal['id']}/confirm").json()
    assert confirmed["manual"]["version"] == version + 1
    assert confirmed["manual"]["sections"]["criteria"]["fields"]["weights"] == body["weights"]


def test_without_a_manual_the_calibration_is_refused(client) -> None:
    assert client.post("/api/metrics/calibration").status_code == 409
