"""Hubs agent: finds the European hubs (zones) for a sector and a company size.

One call to Claude through the Gateway, with the web search tool. The agent never writes to the
database: it returns the cleaned zones and the caller decides what to store. Its context is only
the Manual sections it needs (ideal client, zones) plus the sector and size of the search.

The model is also told the local-language search terms of the Manual's countries.

Known limit: the Page Reader is not used yet, because the Gateway has no tool loop; the agent
only has web search. Sources are checked after the answer (valid URL, not a blocked site).
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlsplit

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from app.agents.prompts import HUBS_REQUEST, HUBS_SYSTEM
from app.common.local_terms import LazyLocalTerms, LocalTerms
from app.common.models import SourceLink, Strict, Zone
from app.common.settings import HubsSettings, Settings
from app.common.urls import is_web_url
from app.gateway.gateway import Gateway
from app.gateway.types import LLMRequest
from app.manual.model import Manual
from app.reader.blocklist import BlockedSites

log = logging.getLogger(__name__)

AGENT_NAME = "hubs"
COUNTRY_LENGTH = 2
NONE_TEXT = "none"
MAX_LOCAL_COUNTRIES = 6


class _Lenient(BaseModel):
    """Raw answer parts: extra keys are ignored and every field may be null."""

    model_config = ConfigDict(extra="ignore")


class RawSource(_Lenient):
    url: str | None = None
    title: str | None = None


class RawZone(_Lenient):
    name: str | None = None
    country: str | None = None
    reason: str | None = None
    # Any: a source entry or a number that is malformed must cost that entry, not the answer.
    sources: list[Any] = Field(default_factory=list)
    estimated_companies: Any = None


class HubsOutput(Strict):
    # Any: a malformed zone is dropped alone (counted) instead of failing a paid answer.
    zones: list[Any] = Field(default_factory=list)


@dataclass(frozen=True)
class HubsResult:
    zones: list[Zone]
    dropped: int
    cost_usd: float
    web_searches: int


class HubsAgent:
    def __init__(
        self,
        gateway: Gateway,
        blocklist: BlockedSites,
        settings: Settings,
        local_terms: LocalTerms | LazyLocalTerms | None = None,
    ) -> None:
        self._gateway = gateway
        self._blocklist = blocklist
        self._settings = settings
        self._hubs: HubsSettings = settings.hubs
        # Read at the first use; a bad file only means English-only searches (never an error).
        self._local_terms = local_terms or LazyLocalTerms()

    def find_zones(
        self, manual: Manual, sector: str, size: str, search_id: int | None = None
    ) -> HubsResult:
        """Ask for the hubs of a sector and size and return the zones that pass the checks.

        A SchemaViolation or GatewayError from the Gateway propagates to the caller.
        """
        result = self._gateway.run(
            LLMRequest(
                agent=AGENT_NAME,
                system=HUBS_SYSTEM,
                prompt=self._prompt(),
                external=[self._context(manual, sector, size)],
                web_search=True,
                max_tokens=self._hubs.max_tokens,
                search_id=search_id,
            ),
            HubsOutput,
        )
        zones, dropped = self._clean(result.data.zones)
        if dropped:
            # Only counts: the dropped content is untrusted text and stays out of the log.
            log.warning("hubs agent: %d zone(s) dropped, %d kept", dropped, len(zones))
        return HubsResult(zones, dropped, result.cost_usd, result.web_searches)

    # --- context ------------------------------------------------------------------------------
    def _prompt(self) -> str:
        return HUBS_REQUEST.format(max_zones=self._hubs.max_zones)

    def _context(self, manual: Manual, sector: str, size: str) -> str:
        """The search data as one block of `key: value` lines (delimited by the Gateway).

        The values come from a Manual built from untrusted profiles: they are data.
        """
        ideal = manual.sections["ideal_client"].fields if "ideal_client" in manual.sections else {}
        zones = manual.sections["zones"].fields if "zones" in manual.sections else {}
        lines = {
            "sector": sector,
            "size": size,
            "ideal client, to avoid": ideal.get("avoid"),
            "ideal client, roles to reach": ideal.get("roles"),
            "preferred countries": zones.get("countries"),
            "home": zones.get("home"),
            "languages": zones.get("languages"),
        }
        text = "\n".join(f"{key}: {self._text(value)}" for key, value in lines.items())
        return text + self._local_lines(zones.get("countries"))

    def _local_lines(self, countries: object) -> str:
        """One line per country of the Manual with a known language (our own data); at most
        MAX_LOCAL_COUNTRIES, none if no country is known."""
        items = countries if isinstance(countries, list) else [countries]
        codes: list[str] = []
        for item in items:
            code = " ".join(str(item or "").split()).upper()
            if len(code) == COUNTRY_LENGTH and code not in codes:
                codes.append(code)
        out = ""
        for code in codes[:MAX_LOCAL_COUNTRIES]:
            terms = self._local_terms.lookup(code)
            if terms is not None:
                out += f"\n{terms.line()} (country {code})"
        return out

    def _text(self, value: object) -> str:
        """A short one-line text from a string or a list of strings; 'none' if empty."""
        items = value if isinstance(value, list) else [value]
        parts = [" ".join(str(v).split()) for v in items if v is not None]
        text = ", ".join(p for p in parts if p)
        limit = self._hubs.max_context_chars
        return text[:limit] if text else NONE_TEXT

    # --- checks on the answer -----------------------------------------------------------------
    def _clean(self, raw_zones: list[Any]) -> tuple[list[Zone], int]:
        kept: list[Zone] = []
        seen: set[tuple[str, str]] = set()
        for entry in raw_zones:
            zone = self._zone(entry)
            if zone is None:
                continue
            key = (zone.name.casefold(), zone.country)
            if key in seen or len(kept) >= self._hubs.max_zones:
                continue
            seen.add(key)
            kept.append(zone)
        return kept, len(raw_zones) - len(kept)

    def _zone(self, entry: Any) -> Zone | None:
        try:
            raw = RawZone.model_validate(entry)
        except ValidationError:
            return None
        name = _one_line(raw.name)[: self._hubs.max_name_chars].strip()
        country = _one_line(raw.country).upper()
        reason = _one_line(raw.reason)[: self._hubs.max_reason_chars].strip()
        if not name or not reason:
            return None
        if len(country) != COUNTRY_LENGTH or not country.isalpha() or not country.isascii():
            return None
        sources = self._sources(raw.sources)
        if not sources:  # constraint 9: no zone without a source
            return None
        estimated = raw.estimated_companies
        if (
            isinstance(estimated, bool)
            or not isinstance(estimated, int)
            or not 0 <= estimated <= self._hubs.max_estimated_companies
        ):
            estimated = None
        return Zone(
            name=name,
            country=country,
            reason=reason,
            sources=sources,
            estimated_companies=estimated,
        )

    def _sources(self, entries: list[Any]) -> list[SourceLink]:
        out: list[SourceLink] = []
        urls: set[str] = set()
        for entry in entries:
            try:
                source = RawSource.model_validate(entry)
            except ValidationError:
                continue  # e.g. a bare string: that entry is dropped, the zone stays
            url = (source.url or "").strip()
            if url in urls or not is_web_url(url):
                continue
            host = urlsplit(url).hostname or ""
            if self._blocklist.reason_for(host) is not None:
                continue
            urls.add(url)
            title = _one_line(source.title)[: self._hubs.max_title_chars].strip()
            out.append(SourceLink(url=url, title=title))
            if len(out) >= self._hubs.max_sources_per_zone:
                break
        return out


def _one_line(text: str | None) -> str:
    return " ".join((text or "").split())
