"""Company routes: the lists of the Aziende page and the card of a company."""

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.api.deps import Services
from app.common.models import (
    Band,
    CompanyStatus,
    Contact,
    CriterionScore,
    Evaluation,
    FoundCompany,
    SourceLink,
    Zone,
)
from app.common.settings import ROOT, Settings, load_settings
from app.main import create_app
from tests.test_api_manual import dashboard_client, make_services

SRC = "https://cluster.example/members"
VIEWS = (
    "high", "medium", "low", "minimal", "to_evaluate", "contacted", "contact_missing", "archived"
)  # fmt: skip


def evaluation(score: int, band: Band, rationale: str = "Motivazione.") -> Evaluation:
    return Evaluation(
        score=score,
        band=band,
        criteria=[CriterionScore(name="sector", value=score)],
        rationale=rationale,
        prompt_version="1",
        model="claude-haiku-5-5",
        llm_cost=0.001,
    )


class Data:
    """A small database: companies in every list of the page."""

    def __init__(self, services: Services) -> None:
        self.db = services.db
        if services.manual.current() is None:  # a test may have made the Manual before
            self.db.add_manual_version({"sections": {}}, "user")
        self.search_id = self.db.create_search(1, "software", "50-249")
        (self.zone_id,) = self.db.save_proposed_zones(
            self.search_id,
            [Zone(name="Eindhoven", country="NL", reason="r", sources=[SourceLink(url=SRC)])],
        )
        self.db.select_zones(self.search_id, [self.zone_id])
        self.ids: dict[str, int] = {}

    def add(self, name: str, status: CompanyStatus, ev: Evaluation | None = None) -> int:
        host = name.lower().replace(" ", "")
        found = FoundCompany(
            name=name, website=f"https://{host}.example/", city="Eindhoven", country="NL",
            zone="Eindhoven", source_url=SRC,
        )  # fmt: skip
        saved = self.db.save_company(found, self.search_id, self.zone_id)
        self.db.set_company_status(saved.id, CompanyStatus.TO_EVALUATE)  # evaluated first
        if ev is not None:
            assert self.db.add_evaluation(saved.id, self.search_id, ev)
        self.db.set_company_status(saved.id, status)
        self.ids[name] = saved.id
        return saved.id


@pytest.fixture
def settings() -> Settings:
    return load_settings(ROOT / "config.toml", Path("missing.env"))


@pytest.fixture
def services(tmp_path: Path, settings: Settings) -> Services:
    return make_services(tmp_path, settings)


@pytest.fixture
def client(services: Services) -> TestClient:
    return dashboard_client(create_app(services))


@pytest.fixture
def data(services: Services) -> Data:
    data = Data(services)
    data.add("Mid One", CompanyStatus.TO_EVALUATE, evaluation(60, Band.MEDIUM))
    data.add("Top One", CompanyStatus.TO_EVALUATE, evaluation(90, Band.HIGH))
    data.add("Top Two", CompanyStatus.TO_EVALUATE, evaluation(90, Band.HIGH))
    data.add("Low One", CompanyStatus.TO_EVALUATE, evaluation(30, Band.LOW))
    data.add("Tiny One", CompanyStatus.CONTACT_MISSING, evaluation(10, Band.MINIMAL))
    data.add("Unknown One", CompanyStatus.TO_EVALUATE)
    data.add("Called One", CompanyStatus.CONTACTED, evaluation(80, Band.HIGH))
    data.add("Old One", CompanyStatus.ARCHIVED, evaluation(70, Band.MEDIUM))
    data.add("Never One", CompanyStatus.EXCLUDED)
    return data


def names(body: dict) -> list[str]:
    return [c["name"] for c in body["companies"]]


def test_each_list_holds_the_right_companies_best_score_first(client, data) -> None:
    got = {view: client.get("/api/companies", params={"view": view}).json() for view in VIEWS}
    assert names(got["high"]) == ["Top One", "Top Two"]  # same score: by name, then id
    assert names(got["medium"]) == ["Mid One"]  # the archived one is not here
    assert names(got["low"]) == ["Low One"]
    assert names(got["minimal"]) == ["Tiny One"]  # a minimal company is listed, not discarded
    assert names(got["to_evaluate"]) == ["Unknown One"]
    assert names(got["contacted"]) == ["Called One"]
    assert names(got["contact_missing"]) == ["Tiny One"]
    assert names(got["archived"]) == ["Old One", "Never One"]  # scored first
    assert all(body["truncated"] is False for body in got.values())


def test_the_counts_are_the_same_in_every_answer(client, data) -> None:
    expected = {
        "high": 2, "medium": 1, "low": 1, "minimal": 1, "to_evaluate": 1,
        "contacted": 1, "contact_missing": 1, "archived": 2,
    }  # fmt: skip
    for view in ("high", "archived"):
        assert client.get("/api/companies", params={"view": view}).json()["counts"] == expected


def test_the_default_list_is_the_high_band(client, data) -> None:
    body = client.get("/api/companies").json()
    assert body["view"] == "high" and names(body) == ["Top One", "Top Two"]


def test_an_item_has_what_the_list_shows(client, data) -> None:
    (first, _) = client.get("/api/companies", params={"view": "high"}).json()["companies"]
    assert set(first) == {
        "id", "name", "website", "city", "country", "status", "zone", "score", "band", "contacts",
        "outcome"
    }  # fmt: skip
    assert (first["score"], first["band"], first["zone"]) == (90, "high", "Eindhoven")
    unknown = client.get("/api/companies", params={"view": "to_evaluate"}).json()["companies"][0]
    assert unknown["score"] is None and unknown["band"] is None


def test_an_unknown_list_is_refused(client, data) -> None:
    response = client.get("/api/companies", params={"view": "everything"})
    assert response.status_code == 422 and response.json()["detail"] == "Elenco non valido."


def test_the_card_has_evaluation_contacts_and_sources(client, data, services) -> None:
    company_id = data.ids["Top One"]
    services.db.add_contacts(
        company_id,
        [Contact(type="email", value="info@topone.example", page="https://topone.example/")],
    )
    body = client.get(f"/api/companies/{company_id}").json()
    assert body["name"] == "Top One" and body["zone"] == "Eindhoven"
    assert body["contacts"] == [
        {"type": "email", "value": "info@topone.example", "page": "https://topone.example/"}
    ]
    assert body["sources"] == [SRC]
    assert body["evaluation"]["score"] == 90 and body["evaluation"]["rationale"] == "Motivazione."
    assert body["evaluation"]["criteria"] == [{"name": "sector", "value": 90}]
    assert not {"domain", "name_norm", "search_id", "zone_id"} & set(body)


def test_the_card_shows_the_latest_evaluation(client, data, services) -> None:
    company_id = data.ids["Mid One"]
    services.db.add_evaluation(
        company_id, data.search_id, evaluation(80, Band.HIGH, "Più recente.")
    )
    assert (
        client.get(f"/api/companies/{company_id}").json()["evaluation"]["rationale"]
        == "Più recente."
    )
    assert "Mid One" in names(client.get("/api/companies", params={"view": "high"}).json())
    assert services.queries.count("evaluations") == 8  # the older one is kept (history)


def test_a_company_without_evaluation_has_a_null_one_and_a_missing_one_is_404(client, data) -> None:
    body = client.get(f"/api/companies/{data.ids['Unknown One']}").json()
    assert body["evaluation"] is None
    missing = client.get("/api/companies/9999")
    assert missing.status_code == 404 and missing.json()["detail"] == "Azienda non trovata."


def test_text_from_a_site_is_returned_as_data_never_interpreted(client, data) -> None:
    data.add("<script>alert(1)</script> BV", CompanyStatus.TO_EVALUATE, evaluation(95, Band.HIGH))
    body = client.get("/api/companies", params={"view": "high"}).json()
    assert body["companies"][0]["name"] == "<script>alert(1)</script> BV"
    assert client.get("/api/companies").headers["content-type"].startswith("application/json")


def test_the_routes_only_read(client, data, services) -> None:
    before = {t: services.queries.count(t) for t in ("companies", "evaluations", "status_history")}
    for view in VIEWS:
        client.get("/api/companies", params={"view": view})
    client.get(f"/api/companies/{data.ids['Top One']}")
    assert client.post("/api/companies").status_code in (404, 405)
    after = {t: services.queries.count(t) for t in before}
    assert after == before


def test_the_evaluation_of_saved_companies_needs_the_agent(client, data) -> None:
    status = client.get("/api/companies/evaluation").json()
    assert status == {"running": False, "done": 0, "failed": 0, "left": 1, "available": False}
    for path in ("/api/companies/evaluation", "/api/companies/evaluation/stop"):
        assert client.post(path).status_code == 503
