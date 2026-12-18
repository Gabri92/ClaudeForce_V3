"""Manual API: routes, error mapping, static dashboard, no key in any answer (contract 13, 21)."""

import base64
import dataclasses
import re
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.api.deps import Services
from app.common.errors import ConfigError
from app.common.settings import ROOT, Settings, load_settings
from app.db.manager import DatabaseManager
from app.db.queries import Queries
from app.gateway.fake import FakeBackend
from app.gateway.gateway import Gateway
from app.main import WEB_DIR, create_app
from app.manual.agent import ManualAgent
from app.manual.model import load_template
from app.manual.service import ManualService
from app.reader.reader import PageReader
from app.search.service import SearchService
from tests.fakes.web import FakeClock, FakeWeb

PROFILE = "Ada, backend developer. Skills: Python, FastAPI. Services: API development."
FILL = {
    "updates": [
        {"path": "profile.skills", "value": ["Python", "FastAPI"], "evidence": "Skills: Python"},
        {"path": "offer.services", "value": ["API development"], "evidence": "Services: API"},
    ]
}
ANSWERS = [
    ("ideal_client.sectors", "software e fintech", ["software", "fintech"]),
    ("ideal_client.size", "50-249 addetti", "50-249"),
    ("zones.countries", "Olanda e Germania", ["NL", "DE"]),
]
NO_KEY_ENV = Path("missing.env")


def make_services(
    tmp_path: Path, settings: Settings, backend: FakeBackend | None = None, web=None
) -> Services:
    db = DatabaseManager(tmp_path / "api.db", clock=lambda: "2026-12-15T10:00:00Z")
    queries = Queries(db.path)
    template = load_template(ROOT / "reference" / "manual_template.json")
    manual = ManualService(db, queries, lambda: "2026-12-15T10:00:00Z", template)
    agent = None
    if backend is not None:
        clock = FakeClock()
        reader = PageReader(
            settings,
            db,
            web.client(),
            clock=clock.now,
            sleep=clock.sleep,
            resolver=lambda host: ["93.184.216.34"],
        )
        agent = ManualAgent(Gateway(backend, settings, db), manual, reader, settings)
    searches = SearchService(manual, None, db, queries)
    return Services(settings, db, queries, manual, agent, searches)


@pytest.fixture
def settings() -> Settings:
    return load_settings(ROOT / "config.toml", NO_KEY_ENV)


@pytest.fixture
def web() -> FakeWeb:
    return FakeWeb()


def dashboard_client(app) -> TestClient:
    """A client like the dashboard: loopback host name and the header every change needs."""
    return TestClient(app, base_url="http://127.0.0.1", headers={"X-ClaudeForce": "1"})


def client_for(tmp_path: Path, settings: Settings, backend=None, web=None) -> TestClient:
    return dashboard_client(create_app(make_services(tmp_path, settings, backend, web)))


def test_get_before_creation_shows_missing_and_first_question(tmp_path, settings) -> None:
    client = client_for(tmp_path, settings)
    body = client.get("/api/manual").json()
    assert body["manual"] is None and body["complete"] is False
    assert "profile.skills" in body["missing"]
    assert body["next_question"]["path"] == body["missing"][0]
    assert body["next_question"]["question"].endswith("?")


def test_create_manual_then_update_field_makes_a_version(tmp_path, settings) -> None:
    client = client_for(tmp_path, settings)
    assert client.post("/api/manual").json()["manual"]["version"] == 1
    body = client.put("/api/manual/fields", json={"path": "profile.skills", "value": ["Rust"]})
    assert body.status_code == 200 and body.json()["manual"]["version"] == 2
    versions = client.get("/api/manual/versions").json()
    assert [v["version"] for v in versions] == [1, 2]
    assert versions[1]["created_by"] == "user"
    old = client.get("/api/manual/versions/1").json()
    assert old["version"] == 1 and old["sections"]["profile"]["fields"].get("skills") != ["Rust"]
    assert client.get("/api/manual/versions/99").status_code == 404


def test_text_of_a_section_is_updated_and_the_rules_are_fixed(tmp_path, settings) -> None:
    client = client_for(tmp_path, settings)
    client.post("/api/manual")
    ok = client.put("/api/manual/sections/offer/text", json={"text": "Consulenza API"})
    assert ok.json()["manual"]["sections"]["offer"]["text"] == "Consulenza API"
    refused = client.put("/api/manual/sections/rules/text", json={"text": "x"})
    assert refused.status_code == 422 and "Regole" in refused.json()["detail"]


def test_profile_text_then_answers_until_complete(tmp_path, settings) -> None:
    replies = [FILL] + [{"value": value, "understood": True} for _, _, value in ANSWERS]
    client = client_for(tmp_path, settings, FakeBackend(replies), FakeWeb())
    client.post("/api/manual")
    body = client.post("/api/manual/profile", json={"kind": "text", "data": PROFILE}).json()
    assert body["next_question"]["path"] == "ideal_client.sectors" and not body["complete"]
    for path, text, value in ANSWERS:
        body = client.post("/api/manual/answer", json={"path": path, "text": text}).json()
        assert body["manual"]["sections"][path.split(".")[0]]["fields"][path.split(".")[1]] == value
    assert body["complete"] is True and body["next_question"] is None and body["missing"] == []


def test_manual_error_is_422_with_its_message(tmp_path, settings) -> None:
    client = client_for(tmp_path, settings)
    client.post("/api/manual")
    response = client.put("/api/manual/fields", json={"path": "nowhere.x", "value": "x"})
    assert response.status_code == 422 and "nowhere.x" in response.json()["detail"]


def test_unknown_field_in_a_request_is_refused_with_fixed_message(tmp_path, settings) -> None:
    client = client_for(tmp_path, settings)
    response = client.put("/api/manual/fields", json={"path": "a.b", "value": 1, "extra": 2})
    assert response.status_code == 422
    assert response.json() == {"detail": "Richiesta non valida: controlla i dati inviati."}


def test_profile_without_key_is_503(tmp_path, settings) -> None:
    client = client_for(tmp_path, settings)
    response = client.post("/api/manual/profile", json={"kind": "text", "data": PROFILE})
    assert response.status_code == 503 and "chiave" in response.json()["detail"]
    assert client.post("/api/manual/answer", json={"path": "a.b", "text": "x"}).status_code == 503


def test_config_error_is_503_without_its_details(tmp_path, settings) -> None:
    services = make_services(tmp_path, settings)

    class BrokenAgent:
        def build_from_profile(self, source):
            raise ConfigError("secret path /home/user/key-file")

    client = dashboard_client(create_app(dataclasses.replace(services, agent=BrokenAgent())))
    response = client.post("/api/manual/profile", json={"kind": "text", "data": PROFILE})
    assert response.status_code == 503
    assert response.json() == {"detail": "Configurazione mancante."}


def test_out_of_schema_answer_is_502_with_fixed_text(tmp_path, settings) -> None:
    client = client_for(tmp_path, settings, FakeBackend(["this is not json"]), FakeWeb())
    client.post("/api/manual")
    response = client.post("/api/manual/profile", json={"kind": "text", "data": PROFILE})
    assert response.status_code == 502
    assert response.json() == {"detail": "L'agente non ha dato una risposta valida. Riprova."}


def test_pdf_invalid_base64_and_oversized_are_422(tmp_path, settings) -> None:
    client = client_for(tmp_path, settings, FakeBackend([FILL]), FakeWeb())
    client.post("/api/manual")
    bad = client.post("/api/manual/profile", json={"kind": "pdf", "data": "not base64!!"})
    assert bad.status_code == 422 and "base64" in bad.json()["detail"]
    big = base64.b64encode(b"%" * (settings.profile.max_pdf_bytes + 1)).decode()
    response = client.post("/api/manual/profile", json={"kind": "pdf", "data": big})
    assert response.status_code == 422 and "troppo grande" in response.json()["detail"]


def test_linkedin_url_is_422_and_makes_no_web_request(tmp_path, settings) -> None:
    web = FakeWeb()
    backend = FakeBackend([FILL])
    client = client_for(tmp_path, settings, backend, web)
    client.post("/api/manual")
    body = {"kind": "url", "data": "https://www.linkedin.com/in/ada"}
    response = client.post("/api/manual/profile", json=body)
    assert response.status_code == 422 and "LinkedIn" in response.json()["detail"]
    assert web.requests == [] and backend.calls == []


def test_proposals_can_be_confirmed_and_rejected(tmp_path, settings) -> None:
    client = client_for(tmp_path, settings)
    services = client.app.state.services
    client.post("/api/manual")
    change = {
        "path": "profile.summary",
        "value": "Backend developer.",
        "reason": "from the profile",
        "source_ref": "https://ada.example/cv",
    }
    first = services.manual.propose("manual_change", change)
    second = services.manual.propose("manual_change", {**change, "value": "Other."})
    listed = client.get("/api/manual/proposals").json()
    assert [p["id"] for p in listed] == [first, second]
    confirmed = client.post(f"/api/proposals/{first}/confirm").json()
    assert confirmed["manual"]["version"] == 2
    assert confirmed["manual"]["sections"]["profile"]["fields"]["summary"] == "Backend developer."
    assert client.post(f"/api/proposals/{second}/reject").status_code == 200
    assert client.get("/api/manual/proposals").json() == []
    assert client.post(f"/api/proposals/{first}/reject").status_code == 422


def test_13_key_never_appears_in_any_answer(tmp_path) -> None:
    """Contract test 13: a key in .env reaches no response body, not even on errors."""
    key = "sk-test-secret-987654"
    env = tmp_path / ".env"
    env.write_text(f"ANTHROPIC_API_KEY={key}\n", encoding="utf-8")
    settings = load_settings(ROOT / "config.toml", env)

    def leaking(request):
        raise RuntimeError(f"upstream refused {key}")

    client = client_for(tmp_path, settings, FakeBackend(handler=leaking), FakeWeb())
    responses = [
        client.get("/api/manual"),
        client.post("/api/manual"),
        client.post("/api/manual/profile", json={"kind": "text", "data": PROFILE}),
        client.post("/api/manual/profile", json={"kind": "pdf", "data": "%%%"}),
        client.get("/api/manual/versions/42"),
        client.put("/api/manual/fields", json={"path": "rules.x", "value": 1}),
    ]
    for response in responses:
        assert key not in response.text
    assert responses[2].status_code == 502


def test_static_dashboard_is_served_and_has_no_html_injection(tmp_path, settings) -> None:
    client = client_for(tmp_path, settings)
    page = client.get("/manual.html")
    assert page.status_code == 200
    assert re.search(r"<title>Manuale[^<]*</title>", page.text)
    assert client.get("/").status_code == 200 and "manual.html" in client.get("/").text
    script = (WEB_DIR / "manual.js").read_text(encoding="utf-8")
    for forbidden in ("innerHTML", "insertAdjacentHTML", "document.write"):
        assert forbidden not in script
    assert client.get("/manual.js").status_code == 200


def test_health_still_works_with_services(tmp_path, settings) -> None:
    assert client_for(tmp_path, settings).get("/api/health").json()["status"] == "ok"


def test_other_host_names_are_refused(tmp_path: Path, settings) -> None:
    """DNS rebinding: a request addressed to another host name never reaches the routes."""
    app = create_app(make_services(tmp_path, settings, FakeBackend([]), FakeWeb()))
    client = TestClient(app, base_url="http://evil.example", headers={"X-ClaudeForce": "1"})
    assert client.get("/api/manual").status_code == 400


def test_changes_need_the_dashboard_header(tmp_path: Path, settings) -> None:
    """Constraint 11: a cross-site form post cannot confirm a proposal (no custom header)."""
    services = make_services(tmp_path, settings, FakeBackend([]), FakeWeb())
    app = create_app(services)
    plain = TestClient(app, base_url="http://127.0.0.1")
    assert plain.get("/api/manual").status_code == 200  # reading needs no header
    for path in ("/api/manual", "/api/proposals/1/confirm", "/api/proposals/1/reject"):
        assert plain.post(path).status_code == 403
    assert services.queries.count("manual_versions") == 0


def test_oversized_bodies_are_refused_before_parsing(tmp_path: Path, settings) -> None:
    client = dashboard_client(
        create_app(make_services(tmp_path, settings, FakeBackend([]), FakeWeb()))
    )
    big = "x" * (settings.server.max_body_bytes + 10)
    response = client.post("/api/manual/profile", json={"kind": "text", "data": big})
    assert response.status_code == 413
