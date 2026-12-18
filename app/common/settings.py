"""Settings: the only module that reads config.toml and .env.

Strict on purpose: a missing or unknown key, or a non-loopback server host, is a
ConfigError that stops the program with a clear message.
"""

from __future__ import annotations

import tomllib
from dataclasses import dataclass, fields, is_dataclass
from pathlib import Path
from typing import Any

from app.common.errors import ConfigError

ROOT = Path(__file__).resolve().parent.parent.parent
API_KEY_NAME = "ANTHROPIC_API_KEY"


@dataclass(frozen=True)
class ServerSettings:
    host: str
    port: int
    loopback_hosts: list[str]
    max_body_bytes: int


@dataclass(frozen=True)
class DatabaseSettings:
    path: str


@dataclass(frozen=True)
class BandSettings:
    high_min: int
    medium_min: int
    low_min: int


@dataclass(frozen=True)
class Pricing:
    input_per_mtok: float
    output_per_mtok: float


@dataclass(frozen=True)
class LLMSettings:
    model: str
    max_tokens: int
    timeout_s: float
    max_web_searches: int
    web_search_usd_per_1000: float
    web_search_tool_type: str
    data_open: str
    data_close: str
    pricing: dict[str, Pricing]


@dataclass(frozen=True)
class ReaderSettings:
    user_agent_name: str
    contact: str
    timeout_s: float
    max_bytes: int
    max_redirects: int
    domain_pause_s: float
    allowed_content_types: list[str]
    max_pages_per_site: int
    page_ttl_hours: int
    robots_ttl_hours: int
    blocked_sites_file: str


@dataclass(frozen=True)
class ManualSettings:
    template_file: str


@dataclass(frozen=True)
class ProfileSettings:
    max_pdf_bytes: int
    max_pdf_pages: int
    max_input_chars: int
    max_answer_chars: int


@dataclass(frozen=True)
class HubsSettings:
    max_zones: int
    max_reason_chars: int
    max_sources_per_zone: int
    max_context_chars: int
    max_name_chars: int
    max_title_chars: int
    max_estimated_companies: int
    max_tokens: int


@dataclass(frozen=True)
class CompaniesAgentSettings:
    max_companies: int
    max_name_chars: int
    max_hint_chars: int
    max_context_chars: int
    max_sources_chars: int
    max_tokens: int
    max_tokens_sources: int
    max_sources: int
    sources_per_call: int
    max_company_calls: int
    max_web_searches_sources: int
    max_web_searches_companies: int
    generic_hosts: list[str]
    quality_hosts: list[str]
    max_quality_sources: int
    max_list_sources: int
    max_list_pages: int
    max_list_chars: int
    max_tokens_extract: int
    max_per_list: int
    website_batch: int
    max_website_batches: int
    max_web_searches_websites: int
    fallback_below: int
    max_extract_chunks: int
    max_detail_pages: int
    organisation_words: list[str]
    organisation_start_words: list[str]


@dataclass(frozen=True)
class SiteSettings:
    max_summary_chars: int
    max_headings: int
    contact_keywords: list[str]
    generic_mailboxes: list[str]
    max_contacts_per_type: int


@dataclass(frozen=True)
class EvaluatorSettings:
    model: str
    max_per_search: int
    max_parallel: int
    max_tokens: int
    max_rationale_chars: int
    max_context_chars: int


@dataclass(frozen=True)
class CalibrationSettings:
    min_per_verdict: int
    step: float


@dataclass(frozen=True)
class JobsSettings:
    max_parallel_zones: int


@dataclass(frozen=True)
class Settings:
    server: ServerSettings
    database: DatabaseSettings
    bands: BandSettings
    llm: LLMSettings
    reader: ReaderSettings
    manual: ManualSettings
    profile: ProfileSettings
    hubs: HubsSettings
    companies_agent: CompaniesAgentSettings
    site: SiteSettings
    evaluator: EvaluatorSettings
    jobs: JobsSettings
    calibration: CalibrationSettings
    # The key is kept out of repr and comparisons so it cannot reach a log by accident.
    api_key: str | None = None

    def __repr__(self) -> str:
        return "Settings(...)"


def _build[T](cls: type[T], data: dict[str, Any], where: str) -> T:
    """Build a dataclass from a TOML table, refusing missing and unknown keys."""
    names = {f.name for f in fields(cls)}  # type: ignore[arg-type]
    names.discard("api_key")
    missing = names - data.keys()
    unknown = data.keys() - names
    if missing:
        raise ConfigError(f"config.toml [{where}]: missing keys {sorted(missing)}")
    if unknown:
        raise ConfigError(f"config.toml [{where}]: unknown keys {sorted(unknown)}")
    values: dict[str, Any] = {}
    hints = {f.name: f.type for f in fields(cls)}  # type: ignore[arg-type]
    for name in names:
        value = data[name]
        if hints[name] == "dict[str, Pricing]":
            value = {m: _build(Pricing, t, f"{where}.pricing.{m}") for m, t in value.items()}
        elif isinstance(value, dict):
            raise ConfigError(f"config.toml [{where}]: unexpected table {name!r}")
        values[name] = value
    return cls(**values)


def read_env_key(env_path: Path) -> str | None:
    """Read the Claude key from a .env file; None if the file or the key is absent."""
    if not env_path.is_file():
        return None
    for line in env_path.read_text(encoding="utf-8").splitlines():
        line = line.strip().removeprefix("export ").strip()
        if line.startswith("#") or "=" not in line:
            continue
        name, _, value = line.partition("=")
        if name.strip() == API_KEY_NAME:
            return value.strip().strip('"').strip("'") or None
    return None


def load_settings(config_path: Path | None = None, env_path: Path | None = None) -> Settings:
    """Load and validate config.toml and .env. Raises ConfigError on any problem."""
    config_path = config_path or ROOT / "config.toml"
    env_path = env_path or ROOT / ".env"
    try:
        raw = tomllib.loads(config_path.read_text(encoding="utf-8"))
    except OSError as exc:
        raise ConfigError(f"cannot read {config_path.name}: {exc}") from exc
    except tomllib.TOMLDecodeError as exc:
        raise ConfigError(f"{config_path.name} is not valid TOML: {exc}") from exc
    sections = {f.name: f.type for f in fields(Settings) if is_dataclass(_section(f.type))}
    unknown = raw.keys() - sections.keys()
    if unknown:
        raise ConfigError(f"config.toml: unknown sections {sorted(unknown)}")
    built: dict[str, Any] = {}
    for name in sections:
        if name not in raw:
            raise ConfigError(f"config.toml: missing section [{name}]")
        built[name] = _build(_section(sections[name]), raw[name], name)
    settings = Settings(**built, api_key=read_env_key(env_path))
    _check(settings)
    return settings


def _section(type_name: Any) -> Any:
    return globals().get(type_name) if isinstance(type_name, str) else type_name


def _check(settings: Settings) -> None:
    server = settings.server
    if server.host not in server.loopback_hosts:
        raise ConfigError(
            f"server.host {server.host!r} is not a loopback address: the server only listens "
            "on the local machine (contract constraint 13)"
        )
    b = settings.bands
    if not 0 < b.low_min < b.medium_min < b.high_min <= 100:
        raise ConfigError("bands: expected 0 < low_min < medium_min < high_min <= 100")
    if settings.jobs.max_parallel_zones < 1:
        raise ConfigError("jobs.max_parallel_zones must be at least 1")
    ca = settings.companies_agent
    for name in (
        "max_companies",
        "max_tokens",
        "max_tokens_sources",
        "max_sources",
        "sources_per_call",
        "max_company_calls",
        "max_web_searches_sources",
        "max_web_searches_companies",
        "max_quality_sources",
        "max_list_sources",
        "max_list_pages",
        "max_list_chars",
        "max_tokens_extract",
        "max_per_list",
        "website_batch",
        "max_website_batches",
        "max_web_searches_websites",
        "fallback_below",
        "max_extract_chunks",
        "max_detail_pages",
    ):
        value = getattr(ca, name)
        if not isinstance(value, int) or isinstance(value, bool) or value < 1:
            raise ConfigError(f"companies_agent.{name} must be a positive integer")
    for list_name in (
        "generic_hosts",
        "quality_hosts",
        "organisation_words",
        "organisation_start_words",
    ):
        hosts = getattr(ca, list_name)
        if not isinstance(hosts, list) or not all(isinstance(h, str) and h.strip() for h in hosts):
            raise ConfigError(f"companies_agent.{list_name} must be a list of non-empty strings")
    cal = settings.calibration
    if not isinstance(cal.min_per_verdict, int) or cal.min_per_verdict < 1:
        raise ConfigError("calibration.min_per_verdict must be a positive integer")
    if isinstance(cal.step, bool) or not isinstance(cal.step, (int, float)):
        raise ConfigError("calibration.step must be a number")
    if not 0 < cal.step <= 1:
        raise ConfigError("calibration.step must be above 0 and at most 1")
    ev = settings.evaluator
    for name in (
        "max_per_search",
        "max_parallel",
        "max_tokens",
        "max_rationale_chars",
        "max_context_chars",
    ):
        value = getattr(ev, name)
        if not isinstance(value, int) or isinstance(value, bool) or value < 1:
            raise ConfigError(f"evaluator.{name} must be a positive integer")
    if ev.model not in settings.llm.pricing:
        raise ConfigError(f"llm.pricing has no entry for the evaluator model {ev.model!r}")
    if settings.llm.model not in settings.llm.pricing:
        raise ConfigError(f"llm.pricing has no entry for the default model {settings.llm.model!r}")
