"""Server: contract test 21 (loopback only) and key-free responses (part of test 13)."""

from pathlib import Path

from fastapi.testclient import TestClient

from app.common.settings import ROOT, load_settings
from app.main import create_app, server_config
from app.version import VERSION


def test_21_server_binds_to_loopback_by_default() -> None:
    """Contract test 21."""
    config = server_config(load_settings(ROOT / "config.toml", Path("missing.env")))
    assert config.host == "127.0.0.1"


def test_health_route_does_not_expose_the_key(tmp_path: Path) -> None:
    """Contract test 13 (API part): no response carries the key."""
    env = tmp_path / ".env"
    env.write_text("ANTHROPIC_API_KEY=sk-test-secret-123\n", encoding="utf-8")
    load_settings(ROOT / "config.toml", env)
    response = TestClient(create_app(), base_url="http://127.0.0.1").get("/api/health")
    assert response.json() == {"status": "ok", "version": VERSION}
    assert "sk-test-secret-123" not in response.text
