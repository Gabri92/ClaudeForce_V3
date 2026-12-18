"""Search API: routes, header, errors, no key in answers (contract tests 1, 13, 16, 19, 20)."""

from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from app.agents.hubs import HubsAgent
from app.api.deps import Services
from app.common.settings import ROOT, Settings, load_settings
from app.gateway.fake import FakeBackend
from app.gateway.gateway import Gateway
from app.main import create_app
from app.reader.blocklist import BlockedSites
from app.search.service import SearchService
from tests.test_api_manual import dashboard_client, make_services
from tests.test_search_service import COMPLETE, TABLES, zone

KEY = "sk-test-secret-987654"
BODY = {"sector": "Software e sviluppo software", "sizes": ["51-200"]}


@pytest.fixture
def settings() -> Settings:
    return load_settings(ROOT / "config.toml", Path("missing.env"))


def build(tmp_path: Path, settings: Settings, backend: FakeBackend | None) -> tuple[Any, Services]:
    services = make_services(tmp_path, settings)
    if backend is not None:
        blocklist = BlockedSites.load(ROOT / settings.reader.blocked_sites_file)
        hubs = HubsAgent(Gateway(backend, settings, services.db), blocklist, settings)
        services.searches = SearchService(services.manual, hubs, services.db, services.queries)
    return dashboard_client(create_app(services)), services


def complete(services: Services) -> None:
    from app.manual.service import FieldChange

    services.manual.create_from_template("user")
    services.manual.update_fields(
        [FieldChange(path=p, value=v, ref="user") for p, v in COMPLETE.items()], "user"
    )


def counts(services: Services) -> dict[str, int]:
    return {t: services.queries.count(t) for t in TABLES}


def test_incomplete_manual_is_a_409_and_creates_nothing(tmp_path, settings) -> None:
    client, services = build(tmp_path, settings, None)
    response = client.post("/api/searches", json=BODY)
    assert response.status_code == 409 and response.json()["missing"]
    assert services.queries.count("searches") == 0


def test_flow_create_find_list_select(tmp_path, settings) -> None:
    backend = FakeBackend([{"zones": [zone("A"), zone("B", "DE")]}], web_searches=1)
    client, services = build(tmp_path, settings, backend)
    complete(services)
    created = client.post("/api/searches", json=BODY)
    assert created.status_code == 200
    sid = created.json()["id"]
    before = counts(services)
    found = client.post(f"/api/searches/{sid}/zones/find")
    assert found.status_code == 200
    body = found.json()
    assert body["cost"]["cost_usd"] > 0 and body["cost"]["web_searches"] == 1
    assert all(z["status"] == "proposed" and z["sources"] for z in body["zones"])
    assert client.get(f"/api/searches/{sid}/zones").json() == body
    ids = [z["id"] for z in body["zones"]]
    url = f"/api/searches/{sid}/zones/selection"
    assert client.put(url, json={"zone_ids": [9999]}).status_code == 400
    for payload in ({"zone_ids": []}, {"zone_ids": ["x"]}, {}):
        assert client.put(url, json=payload).status_code == 422
    assert {z["status"] for z in client.get(f"/api/searches/{sid}/zones").json()["zones"]} == {
        "proposed"
    }
    chosen = client.put(f"/api/searches/{sid}/zones/selection", json={"zone_ids": ids[:1]})
    assert chosen.status_code == 200
    assert [z["status"] for z in chosen.json()["zones"]].count("selected") == 1
    after = counts(services)
    assert all(after[t] >= before[t] for t in TABLES)
    again = client.post(f"/api/searches/{sid}/zones/find")
    assert again.status_code == 409
    assert again.json()["detail"] == "Le zone di questa ricerca sono già state cercate."


def test_selection_rejects_empty_unknown_and_too_many(tmp_path, settings) -> None:
    client, services = build(tmp_path, settings, FakeBackend([{"zones": [zone("A")]}]))
    complete(services)
    sid = client.post("/api/searches", json=BODY).json()["id"]
    client.post(f"/api/searches/{sid}/zones/find")
    url = f"/api/searches/{sid}/zones/selection"
    assert client.put(url, json={"zone_ids": []}).status_code == 422
    assert client.put(url, json={"zone_ids": list(range(51))}).status_code == 422
    assert client.put(url, json={"zone_ids": [9999]}).status_code == 400


def test_no_key_means_503_on_find(tmp_path, settings) -> None:
    client, services = build(tmp_path, settings, None)
    complete(services)
    sid = client.post("/api/searches", json=BODY).json()["id"]
    response = client.post(f"/api/searches/{sid}/zones/find")
    assert response.status_code == 503 and "chiave di Claude" in response.json()["detail"]


def test_unknown_search_is_404(tmp_path, settings) -> None:
    client, _ = build(tmp_path, settings, None)
    assert client.get("/api/searches/42/zones").status_code == 404
    assert client.post("/api/searches/42/zones/find").status_code == 404
    assert client.put("/api/searches/42/zones/selection", json={"zone_ids": [1]}).status_code == 404


def test_gateway_failure_is_a_502_and_a_new_search_works(tmp_path, settings) -> None:
    backend = FakeBackend(["not json", {"zones": [zone("A")]}])
    client, services = build(tmp_path, settings, backend)
    complete(services)
    body = BODY
    first = client.post("/api/searches", json=body).json()["id"]
    assert client.post(f"/api/searches/{first}/zones/find").status_code == 502
    assert services.queries.search(first)["status"] == "failed"
    second = client.post("/api/searches", json=body).json()["id"]
    assert client.post(f"/api/searches/{second}/zones/find").status_code == 200


def test_changing_routes_need_the_header(tmp_path, settings) -> None:
    client, _ = build(tmp_path, settings, None)
    plain = TestClient(client.app, base_url="http://127.0.0.1")
    assert plain.post("/api/searches", json=BODY).status_code == 403
    assert plain.post("/api/searches/1/zones/find").status_code == 403
    assert plain.put("/api/searches/1/zones/selection", json={"zone_ids": [1]}).status_code == 403
    assert plain.get("/api/searches/1/zones").status_code == 404  # reads need no header


def test_13_key_never_appears_in_search_answers(tmp_path) -> None:
    env = tmp_path / ".env"
    env.write_text(f"ANTHROPIC_API_KEY={KEY}\n", encoding="utf-8")
    settings = load_settings(ROOT / "config.toml", env)

    def leaking(request: Any) -> Any:
        raise RuntimeError(f"upstream refused {KEY}")

    client, services = build(tmp_path, settings, FakeBackend(handler=leaking))
    complete(services)
    sid = client.post("/api/searches", json=BODY).json()["id"]
    responses = [
        client.post(f"/api/searches/{sid}/zones/find"),
        client.get(f"/api/searches/{sid}/zones"),
        client.get("/api/searches/42/zones"),
    ]
    assert responses[0].status_code == 502
    assert all(KEY not in r.text for r in responses)


def test_state_conflicts_are_409_and_foreign_zones_are_400(tmp_path, settings) -> None:
    backend = FakeBackend([{"zones": [zone("A")]}, {"zones": [zone("B", "DE")]}])
    client, services = build(tmp_path, settings, backend)
    complete(services)
    body = BODY
    first = client.post("/api/searches", json=body).json()["id"]
    second = client.post("/api/searches", json=body).json()["id"]
    client.post(f"/api/searches/{first}/zones/find")
    other = client.post(f"/api/searches/{second}/zones/find").json()["zones"][0]["id"]
    before = counts(services)
    url = f"/api/searches/{first}/zones/selection"
    assert client.put(url, json={"zone_ids": [other]}).status_code == 400
    assert counts(services) == before
    services.db.set_search_status(first, "running", "finding_zones")
    assert client.post(f"/api/searches/{first}/zones/find").status_code == 409
    assert client.put(url, json={"zone_ids": [1]}).status_code == 409
    services.db.set_search_status(first, "failed", "zones_failed")
    assert client.put(url, json={"zone_ids": [1]}).status_code == 409


def test_taxonomy_is_readable_without_the_header(tmp_path, settings) -> None:
    client, services = build(tmp_path, settings, None)
    plain = TestClient(create_app(services), base_url="http://127.0.0.1")
    body = plain.get("/api/taxonomy").json()
    assert "Software e sviluppo software" in body["sectors"]
    assert body["size_bands"][0] == "1-10" and body["size_bands"][-1] == "10001+"


def test_search_is_saved_with_canonical_sizes(tmp_path, settings) -> None:
    client, services = build(tmp_path, settings, None)
    complete(services)
    body = {"sector": "Cybersicurezza", "sizes": ["201-500", "51-200", "51-200"]}
    sid = client.post("/api/searches", json=body).json()["id"]
    assert services.queries.search(sid)["size"] == "51-200, 201-500"


@pytest.mark.parametrize(
    ("body", "message"),
    [
        ({"sector": "inventato", "sizes": ["51-200"]}, "Settore non valido"),
        ({"sector": "Cybersicurezza", "sizes": ["inventata"]}, "Taglia non valida"),
        ({"sector": "Cybersicurezza", "sizes": ["51-200", "x"]}, "Taglia non valida"),
    ],
)
def test_unknown_options_are_422_and_never_echoed(tmp_path, settings, body, message) -> None:
    client, services = build(tmp_path, settings, None)
    complete(services)
    response = client.post("/api/searches", json=body)
    assert response.status_code == 422
    assert message in response.json()["detail"]
    assert "inventat" not in response.text and '"x"' not in response.text
    assert services.queries.count("searches") == 0


def test_empty_or_old_style_body_is_422(tmp_path, settings) -> None:
    client, services = build(tmp_path, settings, None)
    complete(services)
    for body in (
        {"sector": "Cybersicurezza", "sizes": []},
        {"sector": "Cybersicurezza", "size": "51-200"},
    ):
        assert client.post("/api/searches", json=body).status_code == 422
    assert services.queries.count("searches") == 0


def test_bad_taxonomy_file_fails_only_its_routes(tmp_path, settings, monkeypatch) -> None:
    import app.api.deps as deps

    bad = tmp_path / "secret-dir-taxonomy.toml"
    bad.write_text("sectors = [", encoding="utf-8")
    monkeypatch.setattr(deps, "TAXONOMY_FILE", bad)
    client, services = build(tmp_path, settings, None)
    complete(services)
    for response in (client.get("/api/taxonomy"), client.post("/api/searches", json=BODY)):
        assert response.status_code == 503
        assert response.json() == {"detail": "Configurazione mancante."}
        assert "secret-dir" not in response.text
    assert client.get("/api/manual").status_code != 503
    assert services.queries.count("searches") == 0


def test_too_many_or_too_long_sizes_are_422(tmp_path, settings) -> None:
    client, services = build(tmp_path, settings, None)
    complete(services)
    for sizes in (["51-200"] * 17, ["x" * 21]):
        body = {"sector": "Cybersicurezza", "sizes": sizes}
        assert client.post("/api/searches", json=body).status_code == 422
