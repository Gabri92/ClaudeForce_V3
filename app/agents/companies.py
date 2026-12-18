"""Companies agent: finds the companies of ONE zone for a sector and a company size.

Two steps, all calls through the Gateway with the web search tool:
1. sources: one call finds sector and local member lists of the zone (clusters, associations,
   chambers, fairs); generic aggregators, blocked hosts and bad URLs are dropped;
2. companies: the sources are split in chunks and each chunk gets one call that looks for the
   companies listed there first. The answers are merged and cleaned together.
The agent never writes to the database: it returns the cleaned companies and the caller decides
what to store. Its context is only the Manual sections it needs (ideal client, zones, known
sources) plus the zone, sector and size of the search.

With a Page Reader the flow reads the lists itself (the model cannot open pages):
2. read and extract: the first sources are read by the Reader (robots.txt, blocked sites and
   politeness are the Reader's), turned into compact text and given to one Gateway call without
   web search, which lists the companies shown on the page; `source_url` is forced to the page;
   A long list is split in chunks, one extract call each (bounded);
3. websites: (a) a company whose list gave a link to its own page on the list site gets that page
   read and its website taken by rule (no LLM); (b) the companies still without a website are
   searched in a few web search batches;
4. fallback: the web search company calls of the old step 2 run only if the lists gave too few
   companies, for the sources not read (all of them if none was read).
Companies known to be outside the searched size (the `employees` figure) are dropped.
Without a Reader only the old steps 1 and 2 run. Websites and sources are checked after the
answer (valid URL, not a blocked site such as LinkedIn or a search engine).

The web searches are made in English and in the local language of the zone's country (terms
from reference/local_terms.toml, one context line); organisations (clusters, associations,
chambers...) are not companies: the prompts forbid them and `_clean` drops names with an
organisation word (config `organisation_words`).

Known limit: person names cannot be filtered by rule; the prompt asks for company names only.
"""

from __future__ import annotations

import logging
import math
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import urlsplit

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from app.agents.prompts import (
    COMPANIES_REQUEST,
    COMPANIES_SYSTEM,
    EXTRACT_REQUEST,
    EXTRACT_SYSTEM,
    FIND_SITES_REQUEST,
    FIND_SITES_SYSTEM,
    SOURCES_REQUEST,
    SOURCES_SYSTEM,
)
from app.common.errors import GatewayError, SchemaViolation
from app.common.local_terms import LazyLocalTerms, LocalTerms
from app.common.models import FoundCompany, ReadStatus, Strict
from app.common.normalize import normalize_name, site_domain
from app.common.settings import CompaniesAgentSettings, Settings
from app.common.sizes import (
    Band,
    clean_employees,
    hint_outside_range,
    outside_range,
    parse_size_bands,
)
from app.common.urls import is_web_url
from app.companies.list_reader import find_website, page_key, parse_list, same_site
from app.gateway.gateway import Gateway
from app.gateway.types import LLMRequest
from app.manual.model import Manual
from app.reader.blocklist import BlockedSites
from app.reader.reader import PageReader

log = logging.getLogger(__name__)

AGENT_NAME = "companies"
SOURCES_AGENT_NAME = "companies_sources"
EXTRACT_AGENT_NAME = "companies_extract"
SITES_AGENT_NAME = "companies_sites"
MAX_SOURCES_PER_DOMAIN = 2
SOURCE_KINDS = ("cluster", "association", "chamber", "directory", "event", "other")
MIN_NAME_TOKEN = 4  # shortest first name word that can identify a company by its domain
COUNTRY_LENGTH = 2
SEARCH_CALLS_ASK = 15  # companies asked in all web search company calls together (output budget)
NONE_TEXT = "none"
UNKNOWN_SIZE = "unknown"
MIN_COMPANY_NAME = 3
# Menu and navigation labels the model may take for companies (it/es/nl/de/fr basics included).
NAV_WORDS = frozenset(
    {
        "home", "contact", "contacts", "contact us", "members", "member", "next", "previous",
        "menu", "search", "login", "log in", "privacy", "cookies", "about", "about us", "news",
        "events", "back", "more", "read more", "read more..", "all", "none",
        "contatti", "contatto", "contattaci", "iscritti", "soci", "avanti", "indietro", "cerca",
        "chi siamo", "notizie", "eventi", "tutti", "altro", "leggi tutto", "inicio", "contacto",
        "socios", "miembros", "siguiente", "anterior", "buscar", "acerca de", "noticias",
        "eventos", "volver", "todos", "leer más", "leden", "volgende", "vorige", "zoeken",
        "over ons", "nieuws", "evenementen", "terug", "alle", "meer", "lees meer", "startseite",
        "kontakt", "mitglieder", "weiter", "zurück", "suche", "über uns", "nachrichten",
        "veranstaltungen", "mehr", "datenschutz", "accueil", "membres", "suivant",
        "précédent", "recherche", "à propos", "actualités", "événements", "retour", "tous",
        "en savoir plus", "mentions légales",
    }
)  # fmt: skip


class RawCompany(BaseModel):
    """Raw answer part: extra keys are ignored and every field may be null."""

    model_config = ConfigDict(extra="ignore")

    name: str | None = None
    website: str | None = None
    city: str | None = None
    country: str | None = None
    source_url: str | None = None
    sector_hint: str | None = None
    size_hint: str | None = None
    employees: Any = None  # a plain int is used; anything else is ignored
    detail_url: str | None = None  # the company's own page on the list site (lists only)


class CompaniesOutput(Strict):
    # Any: a malformed company is dropped alone (counted) instead of failing a paid answer.
    companies: list[Any] = Field(default_factory=list)


class RawSource(BaseModel):
    """Raw part of the sources answer: extra keys are ignored and every field may be null."""

    model_config = ConfigDict(extra="ignore")

    url: str | None = None
    title: str | None = None
    kind: str | None = None


class SourcesOutput(BaseModel):
    """Lenient on purpose: a malformed source is dropped alone, extra keys are ignored."""

    model_config = ConfigDict(extra="ignore")

    sources: list[Any] = Field(default_factory=list)


class RawSite(BaseModel):
    """Raw part of the websites answer: extra keys are ignored and every field may be null."""

    model_config = ConfigDict(extra="ignore")

    index: int | None = None
    name: str | None = None
    website: str | None = None


class SitesOutput(BaseModel):
    """Lenient on purpose: a malformed entry is dropped alone, extra keys are ignored."""

    model_config = ConfigDict(extra="ignore")

    websites: list[Any] = Field(default_factory=list)


@dataclass(frozen=True)
class SourceLink:
    url: str
    title: str
    kind: str


@dataclass(frozen=True)
class CompaniesResult:
    companies: list[FoundCompany]
    dropped: int
    # cost_usd, web_searches and calls count only the calls that returned an answer: a failed
    # call is only in llm_calls (the Gateway records it, but the error carries no cost).
    cost_usd: float
    web_searches: int
    calls: int = 1


@dataclass
class _Totals:
    cost: float = 0.0
    searches: int = 0
    calls: int = 0

    def add(self, other: _Totals) -> None:
        self.cost += other.cost
        self.searches += other.searches
        self.calls += other.calls


@dataclass
class _CallsOutcome:
    raw: list[Any] = field(default_factory=list)
    totals: _Totals = field(default_factory=_Totals)
    ok: int = 0
    error: Exception | None = None


@dataclass(frozen=True)
class _ListText:
    text: str  # "" if nothing could be read
    hosts: frozenset[str]
    urls: frozenset[str]


@dataclass
class _ListsOutcome:
    raw: list[Any] = field(default_factory=list)
    totals: _Totals = field(default_factory=_Totals)
    read: int = 0
    failed: list[SourceLink] = field(default_factory=list)
    not_tried: list[SourceLink] = field(default_factory=list)


class CompaniesAgent:
    def __init__(
        self,
        gateway: Gateway,
        blocklist: BlockedSites,
        settings: Settings,
        reader: PageReader | None = None,
        local_terms: LocalTerms | LazyLocalTerms | None = None,
    ) -> None:
        self._gateway = gateway
        self._blocklist = blocklist
        self._settings = settings
        self._cfg: CompaniesAgentSettings = settings.companies_agent
        self._reader = reader
        # Read at the first use; a bad file only means English-only searches (never an error).
        self._local_terms = local_terms or LazyLocalTerms()
        self._org_end = [tuple(normalize_name(w).split()) for w in self._cfg.organisation_words]
        self._org_start = [
            tuple(normalize_name(w).split()) for w in self._cfg.organisation_start_words
        ]

    def find_companies(
        self,
        manual: Manual,
        zone_name: str,
        zone_country: str,
        sector: str,
        size: str,
        search_id: int | None = None,
        should_stop: Callable[[], bool] | None = None,
    ) -> CompaniesResult:
        """Find the sources of the zone, then the companies, and return those that pass the checks.

        `should_stop` is checked before every read and every call: once true, nothing more is
        done and what was gathered so far is returned (an empty result if nothing). A failure of
        the sources step is tolerated (the companies step goes on without sources). A failed
        call never discards the others; the last SchemaViolation or GatewayError propagates to
        the caller only if nothing at all was obtained and every call of the companies steps
        failed.
        """
        context = self._context(manual, zone_name, zone_country, sector, size)
        # The calls that search the web also get the local-language terms of the zone's country.
        search_context = self._with_local_terms(context, zone_country)
        bands = parse_size_bands(size)
        stop = should_stop or (lambda: False)
        if stop():
            return CompaniesResult([], 0, 0.0, 0, 0)
        sources, cost, searches, calls = self._find_sources(search_context, search_id)
        total = _Totals(cost, searches, calls)
        raw_companies: list[Any] = []
        checked = 0
        fallback_sources = sources
        pre_dropped = 0
        if self._reader is not None and sources:
            lists = self._read_lists(
                sources, context, zone_name, zone_country, bands, search_id, stop
            )
            total.add(lists.totals)
            self._blank_shared_sites(lists.raw)
            found, pre_dropped, by_size = self._clean(lists.raw, zone_name, zone_country, bands)
            found = self._detail_websites(found, lists.raw, zone_country, search_id, stop)
            found = self._find_websites(found, search_context, search_id, stop, total)
            raw_companies = [c.model_dump() for c in found]
            checked = len(raw_companies)
            # A company dropped for its size is a company found: it must not pay for a fallback.
            if len(found) + by_size >= self._cfg.fallback_below:
                fallback_sources = None  # the lists were enough: no web search company call
            elif lists.read:
                fallback_sources = lists.failed or lists.not_tried
        if fallback_sources is not None and not stop():
            calls_result = self._company_calls(fallback_sources, search_context, search_id, stop)
            total.add(calls_result.totals)
            raw_companies.extend(calls_result.raw)
            if not calls_result.ok and calls_result.error is not None and not raw_companies:
                raise calls_result.error
        companies, dropped, _ = self._clean(raw_companies, zone_name, zone_country, bands, checked)
        dropped += pre_dropped
        if dropped:
            # Only counts: the dropped content is untrusted text and stays out of the log.
            log.warning("companies agent: %d dropped, %d kept", dropped, len(companies))
        return CompaniesResult(companies, dropped, total.cost, total.searches, total.calls)

    # --- step 2 (old): company calls with web search ------------------------------------------
    def _company_calls(
        self,
        sources: list[SourceLink],
        context: str,
        search_id: int | None,
        stop: Callable[[], bool],
    ) -> _CallsOutcome:
        cfg = self._cfg
        chunks = self._chunks(sources)
        per_call = math.ceil(SEARCH_CALLS_ASK / len(chunks))
        out = _CallsOutcome()
        for chunk in chunks:
            if stop():
                break
            try:
                result = self._gateway.run(
                    LLMRequest(
                        agent=AGENT_NAME,
                        system=COMPANIES_SYSTEM,
                        prompt=COMPANIES_REQUEST.format(max_companies=per_call),
                        external=[context + self._priority_lines(chunk)],
                        web_search=True,
                        max_tokens=cfg.max_tokens,
                        max_web_searches=cfg.max_web_searches_companies,
                        search_id=search_id,
                    ),
                    CompaniesOutput,
                )
            except (SchemaViolation, GatewayError) as exc:
                # Constraint 8: the other calls of the zone are kept; only the type is logged.
                log.warning("companies agent: a company call failed (%s)", type(exc).__name__)
                out.error = exc
                continue
            out.ok += 1
            out.totals.calls += 1
            out.totals.cost += result.cost_usd
            out.totals.searches += result.web_searches
            out.raw.extend(result.data.companies)
        return out

    # --- step 2 (new): read the lists and extract the companies --------------------------------
    def _read_lists(
        self,
        sources: list[SourceLink],
        context: str,
        zone_name: str,
        zone_country: str,
        bands: list[Band],
        search_id: int | None,
        stop: Callable[[], bool],
    ) -> _ListsOutcome:
        cfg = self._cfg
        out = _ListsOutcome()
        tried = sources[: cfg.max_list_sources]
        out.not_tried = sources[cfg.max_list_sources :]
        for index, source in enumerate(tried):
            if stop():
                out.not_tried = tried[index:] + out.not_tried
                break
            if self._enough(out, zone_name, zone_country, bands):
                break  # max_companies reached: no more reads or calls
            listed = self._read_list(source.url, search_id, stop)
            if not listed.text:
                out.failed.append(source)  # not an error: the fallback may cover it
                continue
            if stop():
                out.not_tried = tried[index:] + out.not_tried
                break
            out.read += 1
            chunks = _split_text(listed.text, cfg.max_list_chars)[: cfg.max_extract_chunks]
            taken = 0  # companies of this source: max_per_list is its total, not per chunk
            for number, chunk in enumerate(chunks, 1):
                if stop() or taken >= cfg.max_per_list:
                    break
                if number > 1 and self._enough(out, zone_name, zone_country, bands):
                    break
                part = f"list page part: {number} of {len(chunks)}\n" if len(chunks) > 1 else ""
                taken += self._extract(
                    source, part + chunk, listed, context, search_id, out, cfg.max_per_list - taken
                )
        log.info(
            "companies agent: %d lists read, %d unread, %d companies extracted",
            out.read,
            len(out.failed),
            len(out.raw),
        )
        return out

    def _enough(
        self, out: _ListsOutcome, zone_name: str, zone_country: str, bands: list[Band]
    ) -> bool:
        """True if the cleaned companies gathered so far already reach max_companies."""
        if len(out.raw) < self._cfg.max_companies:
            return False
        return (
            len(self._clean(out.raw, zone_name, zone_country, bands)[0]) >= self._cfg.max_companies
        )

    def _read_list(self, url: str, search_id: int | None, stop: Callable[[], bool]) -> _ListText:
        """Text of the list page and of its next pages (same site) within the character budget
        (max_extract_chunks * max_list_chars), with the domains and URLs of the links shown in it;
        an empty text if nothing could be read."""
        cfg = self._cfg
        assert self._reader is not None
        parts: list[str] = []
        hosts: set[str] = set()
        urls: set[str] = set()
        visited: set[str] = set()
        remaining = cfg.max_list_chars * cfg.max_extract_chunks
        current = url
        while current and len(visited) < cfg.max_list_pages and remaining > 0 and not stop():
            visited.add(page_key(current))
            page = self._reader.read(current, search_id)
            if page.status is not ReadStatus.OK:
                break
            try:
                parsed = parse_list(page.text, page.url, self._blocklist, remaining, visited)
            except Exception as exc:  # a bad page never stops the zone (constraint 8)
                log.warning("companies agent: a list page was not parsed (%s)", type(exc).__name__)
                break
            if parsed.text:
                parts.append(parsed.text)
                hosts |= parsed.hosts
                urls |= parsed.urls
                remaining -= len(parsed.text) + 1
            nxt = parsed.next_url
            current = nxt if nxt and same_site(nxt, url) else ""
        return _ListText("\n".join(parts), frozenset(hosts), frozenset(urls))

    def _extract(
        self,
        source: SourceLink,
        text: str,
        listed: _ListText,
        context: str,
        search_id: int | None,
        out: _ListsOutcome,
        limit: int,
    ) -> int:
        """One extract call; the number of companies added (at most `limit`)."""
        cfg = self._cfg
        data = f"{context}\nlist page URL: {source.url}\nlist page text:\n{text}"
        try:
            result = self._gateway.run(
                LLMRequest(
                    agent=EXTRACT_AGENT_NAME,
                    system=EXTRACT_SYSTEM,
                    prompt=EXTRACT_REQUEST.format(max_companies=limit),
                    external=[data],
                    web_search=False,
                    max_tokens=cfg.max_tokens_extract,
                    search_id=search_id,
                ),
                CompaniesOutput,
            )
        except (SchemaViolation, GatewayError) as exc:
            log.warning("companies agent: an extract call failed (%s)", type(exc).__name__)
            return 0
        out.totals.calls += 1
        out.totals.cost += result.cost_usd
        out.totals.searches += result.web_searches
        added = 0
        for entry in result.data.companies[:limit]:
            forced = self._forced_source(entry, source.url, listed)
            if forced is not None:
                out.raw.append(forced)
                added += 1
        return added

    def _forced_source(self, entry: Any, page_url: str, listed: _ListText) -> Any:
        """The company with `source_url` set to the page actually read (never the model's).

        A website is kept only if the page showed a link to that domain; a menu or category
        label (or a very short name) is not a company and gives None. A `detail_url` is kept only
        if the page rendered that exact link and it is on the list's own site.
        """
        try:
            raw = RawCompany.model_validate(entry)
        except ValidationError:
            return entry  # dropped (and counted) by the checks
        name = _one_line(raw.name).casefold().strip(" .:;-")
        if len(name) < MIN_COMPANY_NAME or name in NAV_WORDS:
            return None
        website = (raw.website or "").strip()
        if website and site_domain(website) not in listed.hosts:
            website = ""
        detail = (raw.detail_url or "").strip()
        if (
            detail not in listed.urls
            or not same_site(detail, page_url)
            or not self._usable_url(detail)
        ):
            detail = ""
        update = {"source_url": page_url, "website": website, "detail_url": detail}
        return raw.model_copy(update=update).model_dump()

    @staticmethod
    def _blank_shared_sites(raw_companies: list[Any]) -> None:
        """Two different companies of the lists with the same website (a parent group's site):
        the later ones lose the website and are kept, to be searched in step 3."""
        owner: dict[str, str] = {}
        for entry in raw_companies:
            if not isinstance(entry, dict) or not entry.get("website"):
                continue
            domain = site_domain(entry["website"])
            name = normalize_name(entry.get("name") or "")
            if domain and owner.setdefault(domain, name) != name:
                entry["website"] = ""

    # --- step 3a: websites from the list's own detail pages (no LLM) ---------------------------
    def _detail_websites(
        self,
        found: list[FoundCompany],
        raw_companies: list[Any],
        zone_country: str,
        search_id: int | None,
        stop: Callable[[], bool],
    ) -> list[FoundCompany]:
        """Fill the website of companies without one from their detail page on the list site.

        The page is read by the Reader (at most max_detail_pages per zone); the website is chosen
        by rule and goes through the same checks as any other website. An unreadable page, or an
        ambiguous one, leaves the company for the web search of step 3b.
        """
        assert self._reader is not None
        # Keyed by name, country and city: two companies with one name never share a page.
        details: dict[tuple[str, str, str], str] = {}
        for entry in raw_companies:
            if isinstance(entry, dict) and entry.get("detail_url"):
                key = self._identity(
                    str(entry.get("name") or ""),
                    str(entry.get("country") or ""),
                    str(entry.get("city") or ""),
                    zone_country,
                )
                details.setdefault(key, entry["detail_url"])
        hosts = [*self._cfg.generic_hosts, *self._cfg.quality_hosts]
        used = {site_domain(c.website) for c in found if c.website}
        result = list(found)
        reads = 0
        visited: set[str] = set()
        for position, company in enumerate(found):
            url = details.get(
                self._identity(company.name, company.country, company.city, zone_country), ""
            )
            if company.website or not url or page_key(url) in visited:
                continue
            if reads >= self._cfg.max_detail_pages or stop():
                break
            visited.add(page_key(url))
            reads += 1
            page = self._reader.read(url, search_id)
            if page.status is not ReadStatus.OK:
                continue
            try:
                site = find_website(page.text, company.name, page.url, self._blocklist, hosts)
            except Exception as exc:  # a bad page never stops the zone (constraint 8)
                log.warning(
                    "companies agent: a detail page was not parsed (%s)", type(exc).__name__
                )
                continue
            domain = site_domain(site)
            if not site or not self._usable_url(site) or self._is_generic(site) or domain in used:
                continue
            if same_site(site, company.source_url):
                continue
            used.add(domain)
            result[position] = company.model_copy(update={"website": site})
        if reads:
            log.info(
                "companies agent: %d detail pages read, %d websites found",
                reads,
                sum(1 for a, b in zip(found, result, strict=True) if a.website != b.website),
            )
        return result

    # --- step 3b: websites of the companies still without one -----------------------------------
    def _find_websites(
        self,
        found: list[FoundCompany],
        context: str,
        search_id: int | None,
        stop: Callable[[], bool],
        total: _Totals,
    ) -> list[FoundCompany]:
        cfg = self._cfg
        missing = [i for i, c in enumerate(found) if not c.website]
        batches = [
            missing[i : i + cfg.website_batch] for i in range(0, len(missing), cfg.website_batch)
        ]
        result = list(found)
        covered = cfg.website_batch * cfg.max_website_batches
        if len(missing) > covered:
            log.info(
                "companies agent: %d companies without a website not searched",
                len(missing) - covered,
            )
        for batch in batches[: cfg.max_website_batches]:
            if stop():
                break
            lines = "\n".join(
                f"{n}. {found[i].name} | {found[i].city or 'unknown city'} | {found[i].country}"
                for n, i in enumerate(batch, 1)
            )
            try:
                reply = self._gateway.run(
                    LLMRequest(
                        agent=SITES_AGENT_NAME,
                        system=FIND_SITES_SYSTEM,
                        prompt=FIND_SITES_REQUEST,
                        external=[f"{context}\ncompanies:\n{lines}"],
                        web_search=True,
                        max_tokens=cfg.max_tokens_sources,
                        max_web_searches=cfg.max_web_searches_websites,
                        search_id=search_id,
                    ),
                    SitesOutput,
                )
            except (SchemaViolation, GatewayError) as exc:
                log.warning("companies agent: a websites call failed (%s)", type(exc).__name__)
                continue
            total.calls += 1
            total.cost += reply.cost_usd
            total.searches += reply.web_searches
            for position, site in self._site_answers(reply.data.websites, batch, found):
                result[position] = result[position].model_copy(update={"website": site})
        return result

    def _site_answers(
        self, entries: list[Any], batch: list[int], found: list[FoundCompany]
    ) -> list[tuple[int, str]]:
        """(position in `found`, own website) for each answer that matches a company and passes."""
        names = {normalize_name(found[i].name): i for i in batch}
        done: set[int] = set()
        out: list[tuple[int, str]] = []
        for entry in entries:
            try:
                raw = RawSite.model_validate(entry)
            except ValidationError:
                continue
            position = None
            if raw.index is not None and 1 <= raw.index <= len(batch):
                position = batch[raw.index - 1]
                named = normalize_name(raw.name or "")
                if named and named != normalize_name(found[position].name):
                    position = names.get(named, position)
            elif raw.name:
                position = names.get(normalize_name(raw.name))
            if position is None or position in done:
                continue
            site = (raw.website or "").strip()
            if not self._usable_url(site) or self._is_generic(site):
                continue
            if same_site(site, found[position].source_url):
                site = self._own_home(site, found[position].source_url, found[position].name)
                if not site:
                    continue
            done.add(position)
            out.append((position, site))
        return out

    # --- step 1: sources ----------------------------------------------------------------------
    def _find_sources(
        self, context: str, search_id: int | None
    ) -> tuple[list[SourceLink], float, int, int]:
        """The usable sector and local sources of the zone, with the cost, searches and calls."""
        cfg = self._cfg
        try:
            result = self._gateway.run(
                LLMRequest(
                    agent=SOURCES_AGENT_NAME,
                    system=SOURCES_SYSTEM,
                    prompt=SOURCES_REQUEST.format(max_sources=cfg.max_sources),
                    external=[context],
                    web_search=True,
                    max_tokens=cfg.max_tokens_sources,
                    max_web_searches=cfg.max_web_searches_sources,
                    search_id=search_id,
                ),
                SourcesOutput,
            )
        except (SchemaViolation, GatewayError) as exc:
            log.warning("companies agent: the sources step failed (%s)", type(exc).__name__)
            return [], 0.0, 0, 0
        sources = self._clean_sources(result.data.sources)
        return sources, result.cost_usd, result.web_searches, 1

    def _clean_sources(self, raw_sources: list[Any]) -> list[SourceLink]:
        out: list[SourceLink] = []
        seen: set[str] = set()
        per_domain: dict[str, int] = {}
        for entry in raw_sources:
            try:
                raw = RawSource.model_validate(entry)
            except ValidationError:
                continue
            url = (raw.url or "").strip()
            if not self._usable_url(url) or self._is_generic(url):
                continue
            key = url.lower().rstrip("/")
            if key in seen:
                continue
            domain = site_domain(url)
            if per_domain.get(domain, 0) >= MAX_SOURCES_PER_DOMAIN:
                continue  # one site cannot fill the chunks
            seen.add(key)
            per_domain[domain] = per_domain.get(domain, 0) + 1
            kind = _one_line(raw.kind).lower()
            out.append(
                SourceLink(
                    url=url,
                    title=_one_line(raw.title)[: self._cfg.max_name_chars].strip(),
                    kind=kind if kind in SOURCE_KINDS else "other",
                )
            )
        # Sector and local sources first; quality aggregators only after them, and few.
        sector = [s for s in out if not self._is_quality(s.url)]
        quality = [s for s in out if self._is_quality(s.url)][: self._cfg.max_quality_sources]
        return (sector + quality)[: self._cfg.max_sources]

    def _chunks(self, sources: list[SourceLink]) -> list[list[SourceLink]]:
        """The sources split for the company calls; one empty chunk (one call) without sources."""
        cfg = self._cfg
        usable = sources[: cfg.sources_per_call * cfg.max_company_calls]
        chunks = [
            usable[i : i + cfg.sources_per_call]
            for i in range(0, len(usable), cfg.sources_per_call)
        ]
        return chunks or [[]]

    @staticmethod
    def _priority_lines(chunk: list[SourceLink]) -> str:
        lines = [
            f"\npriority source {i}: {s.url} ({s.kind}{', ' + s.title if s.title else ''})"
            for i, s in enumerate(chunk, 1)
        ]
        return "".join(lines)

    # --- context ------------------------------------------------------------------------------
    def _with_local_terms(self, context: str, country: str) -> str:
        """The context plus the local-language line of the country (our own data, not untrusted);
        unchanged if the country is unknown. It stays inside the one external data block."""
        terms = self._local_terms.lookup(country)
        return f"{context}\n{terms.line()}" if terms is not None else context

    def _context(
        self, manual: Manual, zone_name: str, zone_country: str, sector: str, size: str
    ) -> str:
        """The search data as one block of `key: value` lines (delimited by the Gateway).

        The values come from a Manual built from untrusted profiles: they are data.
        """
        ideal = manual.sections["ideal_client"].fields if "ideal_client" in manual.sections else {}
        zones = manual.sections["zones"].fields if "zones" in manual.sections else {}
        sources = (
            manual.sections["known_sources"].fields if "known_sources" in manual.sections else {}
        )
        lines: dict[str, object] = {
            "zone": zone_name,
            "zone country": zone_country,
            "sector": sector,
            "size": size,
            "ideal client, to avoid": ideal.get("avoid"),
            "ideal client, roles to reach": ideal.get("roles"),
            "preferred countries": zones.get("countries"),
            "languages": zones.get("languages"),
        }
        text = {key: self._text(value) for key, value in lines.items()}
        for key, value in sources.items():
            label = _one_line(str(key))[: self._cfg.max_name_chars].strip() or "items"
            text[f"known sources, {label}"] = self._sources_text(value)
        return "\n".join(f"{key}: {value}" for key, value in text.items())

    def _sources_text(self, value: object) -> str:
        """Known sources as one line, cut at item boundaries so no URL is cut in the middle."""
        items = value if isinstance(value, list) else [value]
        out = ""
        for item in items:
            if item is None:
                continue
            part = " ".join(self._plain(item).split())
            joined = f"{out}, {part}" if out else part
            if not part:
                continue
            if len(joined) > self._cfg.max_sources_chars:
                break
            out = joined
        return out or NONE_TEXT

    def _text(self, value: object) -> str:
        """A short one-line text from a string or a list of strings; 'none' if empty."""
        items = value if isinstance(value, list) else [value]
        parts = [" ".join(self._plain(v).split()) for v in items if v is not None]
        text = ", ".join(p for p in parts if p)
        limit = self._cfg.max_context_chars
        return text[:limit] if text else NONE_TEXT

    @staticmethod
    def _plain(value: object) -> str:
        """Text of one item; a known source (a dict) becomes its values joined."""
        if isinstance(value, dict):
            return " ".join(str(v) for v in value.values() if v is not None)
        return str(value)

    # --- checks on the answer -----------------------------------------------------------------
    def _identity(
        self, name: str, country: str, city: str, zone_country: str
    ) -> tuple[str, str, str]:
        """Name, country and city of a company as the checks will see them (for lookups)."""
        city_key = _one_line(city)[: self._cfg.max_hint_chars].strip().casefold()
        return (
            normalize_name(_one_line(name)[: self._cfg.max_name_chars]),
            _country(country, zone_country),
            city_key,
        )

    def _clean(
        self,
        raw_companies: list[Any],
        zone_name: str,
        zone_country: str,
        bands: list[Band] | None = None,
        checked: int = 0,
    ) -> tuple[list[FoundCompany], int, int]:
        """(kept companies, dropped count, how many of the dropped were dropped for their size).

        Duplicates are merged first (same domain, or same name, in the same country) and the size
        check is made on the merged group: the largest known `employees` of the group counts; if
        none is known, a `size_hint` band entirely outside the searched bands counts. The first
        `checked` entries are companies this method already cleaned: they carry no `employees`
        figure any more and are not judged by their hint again.
        """
        bands = bands or []
        first_pass: list[tuple[FoundCompany, str]] = []
        seen: set[tuple[str, str]] = set()
        sizes: dict[tuple[str, str, str], tuple[int | None, bool]] = {}
        for position, entry in enumerate(raw_companies):
            parsed = self._company(entry, zone_name, zone_country)
            if parsed is None:
                continue
            company, employees = parsed
            name_key = normalize_name(company.name)
            if not name_key:  # a name made only of punctuation or legal forms
                continue
            if self._is_organisation(name_key):  # a cluster or association is a source
                continue
            domain = site_domain(company.website) if company.website else ""
            hint_out = (
                position >= checked
                and employees is None
                and hint_outside_range(company.size_hint, bands)
            )
            for group in (
                (domain and ("d", domain, company.country)),
                ("n", name_key, company.country),
            ):
                if group:
                    known, flag = sizes.get(group, (None, False))
                    if employees is not None:
                        known = employees if known is None else max(known, employees)
                    sizes[group] = (known, flag or hint_out)
            key = (domain or name_key, company.country)
            if key in seen:
                continue
            seen.add(key)
            first_pass.append((company, name_key))
        # Second pass: the same company seen once with and once without a website is one company.
        with_site = {(n, c.country) for c, n in first_pass if c.website}
        merged = [(c, n) for c, n in first_pass if c.website or (n, c.country) not in with_site]
        kept: list[FoundCompany] = []
        for company, name_key in merged:
            domain = site_domain(company.website) if company.website else ""
            groups = [sizes[("n", name_key, company.country)]]
            if domain:
                groups.append(sizes[("d", domain, company.country)])
            known_values = [k for k, _ in groups if k is not None]
            employees = max(known_values) if known_values else None
            if employees is not None:
                too_far = outside_range(employees, bands)
            else:
                too_far = any(flag for _, flag in groups)
            if not too_far:
                kept.append(company)
        by_size = len(merged) - len(kept)
        kept = kept[: self._cfg.max_companies]
        return kept, len(raw_companies) - len(kept), by_size

    def _is_organisation(self, name_key: str) -> bool:
        """True if the normalized name ends with an organisation word (whole words) or starts
        with an organisation start word: a cluster, association or chamber, not a company."""
        tokens = tuple(name_key.split())
        ends = any(w and tokens[-len(w) :] == w for w in self._org_end)
        return ends or any(w and tokens[: len(w)] == w for w in self._org_start)

    def _company(
        self, entry: Any, zone_name: str, zone_country: str
    ) -> tuple[FoundCompany, int | None] | None:
        """The checked company and its `employees` figure (None if unknown), or None."""
        try:
            raw = RawCompany.model_validate(entry)
        except ValidationError:
            return None
        name = _one_line(raw.name)[: self._cfg.max_name_chars].strip()
        if not name:
            return None
        source_url = (raw.source_url or "").strip()
        if not self._usable_url(source_url):  # constraint 9: no company without a source
            return None
        website = (raw.website or "").strip()
        if not self._usable_url(website):
            website = ""
        if website and self._is_generic(website):
            website = ""  # an aggregator page is never the company's own site
        if website and self._same_site(website, source_url):
            # The source is on the website's domain: either the company's own site (kept, as its
            # home page) or a cluster/directory the model mistook for it (emptied).
            website = self._own_home(website, source_url, name)
        if not website and self._is_generic(source_url):
            return None  # an aggregator is a fallback source: only with the company's own site
        country = _country(raw.country, zone_country)
        company = FoundCompany(
            name=name,
            website=website,
            city=_one_line(raw.city)[: self._cfg.max_hint_chars].strip(),
            country=country,
            zone=zone_name,  # forced: the model cannot move a company to another zone
            source_url=source_url,
            sector_hint=_one_line(raw.sector_hint)[: self._cfg.max_hint_chars].strip(),
            size_hint=_one_line(raw.size_hint)[: self._cfg.max_hint_chars].strip() or UNKNOWN_SIZE,
        )
        return company, clean_employees(raw.employees)

    @staticmethod
    def _own_home(website: str, source_url: str, name: str) -> str:
        """The home page of `website` if its domain carries the company's name, else "".

        The check is on the shared base domain (the shorter one): `acme.example` for
        `news.acme.example`, but `cluster.example` (not `acme`) for `acme.cluster.example`.
        """
        base = min(site_domain(website), site_domain(source_url), key=len)
        tokens = [t for t in normalize_name(name).split() if len(t) >= MIN_NAME_TOKEN]
        label = base.split(".")[0] if base else ""
        if not tokens or tokens[0] not in label:
            return ""
        parts = urlsplit(website)
        return f"{parts.scheme}://{parts.netloc}/"

    @staticmethod
    def _same_site(website: str, source_url: str) -> bool:
        """True if both URLs are on the same domain, or one is a subdomain of the other."""
        a, b = site_domain(website), site_domain(source_url)
        return bool(a and b) and (a == b or a.endswith("." + b) or b.endswith("." + a))

    def _is_generic(self, url: str) -> bool:
        """True if the URL is on a generic aggregator host (or a subdomain of one)."""
        if self._is_quality(url):  # the quality list wins over the generic one
            return False
        return self._host_in(url, self._cfg.generic_hosts)

    def _is_quality(self, url: str) -> bool:
        """True if the URL is on a quality aggregator host (or a subdomain of one)."""
        return self._host_in(url, self._cfg.quality_hosts)

    @staticmethod
    def _host_in(url: str, hosts: list[str]) -> bool:
        host = (urlsplit(url).hostname or "").lower().rstrip(".")
        return any(host == g or host.endswith("." + g) for g in (h.strip().lower() for h in hosts))

    def _usable_url(self, url: str) -> bool:
        if not is_web_url(url):
            return False
        host = urlsplit(url).hostname or ""
        return self._blocklist.reason_for(host) is None


def _country(value: str | None, zone_country: str) -> str:
    """Upper-case ISO alpha-2 code of the answer, else the zone's country."""
    country = _one_line(value).upper()
    if len(country) != COUNTRY_LENGTH or not country.isalpha() or not country.isascii():
        return zone_country
    return country


def _split_text(text: str, limit: int) -> list[str]:
    """The text cut at line boundaries into chunks of at most `limit` characters, separators
    included (a line longer than `limit` is cut hard); empty chunks are never returned."""
    chunks: list[str] = []
    current: list[str] = []
    length = 0  # characters of "\n".join(current)
    for line in text.split("\n"):
        while len(line) > limit:
            if current:
                chunks.append("\n".join(current))
                current, length = [], 0
            chunks.append(line[:limit])
            line = line[limit:]
        added = len(line) + (1 if current else 0)
        if current and length + added > limit:
            chunks.append("\n".join(current))
            current, length, added = [], 0, len(line)
        current.append(line)
        length += added
    if current:
        chunks.append("\n".join(current))
    return [c for c in chunks if c.strip()]


def _one_line(text: str | None) -> str:
    return " ".join((text or "").split())
