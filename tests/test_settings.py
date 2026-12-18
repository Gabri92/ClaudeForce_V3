"""Settings: strict config, loopback-only server (contract tests 13 and 21), secrets hidden."""

from pathlib import Path

import pytest

from app.common.errors import ConfigError
from app.common.models import Band, band_for_score
from app.common.settings import ROOT, load_settings

CONFIG = ROOT / "config.toml"


def _config_with(tmp_path: Path, old: str, new: str) -> Path:
    text = CONFIG.read_text(encoding="utf-8")
    assert old in text
    path = tmp_path / "config.toml"
    path.write_text(text.replace(old, new, 1), encoding="utf-8")
    return path


def test_default_config_loads_without_env(tmp_path: Path) -> None:
    settings = load_settings(CONFIG, tmp_path / "missing.env")
    assert settings.api_key is None
    assert settings.llm.pricing[settings.llm.model].input_per_mtok > 0


def test_21_server_listens_on_loopback_by_default() -> None:
    """Contract test 21."""
    assert load_settings(CONFIG).server.host == "127.0.0.1"


def test_21_non_loopback_host_is_refused(tmp_path: Path) -> None:
    """Contract test 21."""
    path = _config_with(tmp_path, 'host = "127.0.0.1"', 'host = "0.0.0.0"')
    with pytest.raises(ConfigError, match="loopback"):
        load_settings(path, tmp_path / "x.env")


def test_unknown_key_is_refused(tmp_path: Path) -> None:
    path = _config_with(tmp_path, "[database]", "[database]\nsurprise = 1")
    with pytest.raises(ConfigError, match="unknown keys"):
        load_settings(path, tmp_path / "x.env")


def test_missing_key_is_refused(tmp_path: Path) -> None:
    path = _config_with(tmp_path, "port = 8000\n", "")
    with pytest.raises(ConfigError, match="missing keys"):
        load_settings(path, tmp_path / "x.env")


def test_13_key_is_read_from_env_and_never_shown(tmp_path: Path) -> None:
    """Contract test 13: the key is not in repr or str of the settings."""
    env = tmp_path / ".env"
    env.write_text("ANTHROPIC_API_KEY=sk-test-secret-123\n", encoding="utf-8")
    settings = load_settings(CONFIG, env)
    assert settings.api_key == "sk-test-secret-123"
    assert "sk-test-secret-123" not in repr(settings)
    assert "sk-test-secret-123" not in str(settings)


def test_bands_cover_all_scores_and_low_scores_are_minimal() -> None:
    """Contract test 7: 0-24 is the minimal band, not discarded."""
    bands = load_settings(CONFIG).bands
    assert band_for_score(0, bands) is Band.MINIMAL
    assert band_for_score(24, bands) is Band.MINIMAL
    assert band_for_score(25, bands) is Band.LOW
    assert band_for_score(50, bands) is Band.MEDIUM
    assert band_for_score(75, bands) is Band.HIGH
    assert band_for_score(100, bands) is Band.HIGH


def test_evaluator_model_must_have_a_price(tmp_path: Path) -> None:
    path = _config_with(
        tmp_path,
        'model = "claude-haiku-5-5"\n# Companies evaluated',
        'model = "claude-unpriced"\n# Companies evaluated',
    )
    with pytest.raises(ConfigError, match="evaluator model"):
        load_settings(path, tmp_path / "x.env")
