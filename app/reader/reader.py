"""Page Reader: the only module that reads web pages (and the only one importing httpx).

Every page goes through the same checks: web-only address, list of blocked sites, robots.txt.
One request at a time per domain, with a pause. Nothing here raises for a web problem: the
outcome is a status, recorded in page_reads, and the search goes on (contract constraint 8).
"""

from __future__ import annotations

import socket
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from urllib.parse import urljoin, urlsplit
from urllib.robotparser import RobotFileParser

import httpx

from app.common.models import ReadStatus
from app.common.settings import ROOT, Settings
from app.db.manager import DatabaseManager
from app.reader.blocklist import BlockedSites
from app.reader.urlcheck import check_url, is_internal, literal_ip, strip_userinfo


@dataclass(frozen=True)
class Access:
    allowed: bool
    status: ReadStatus = ReadStatus.OK
    reason: str = ""


@dataclass(frozen=True)
class PageResult:
    url: str
    status: ReadStatus
    text: str = ""
    reason: str = ""
    truncated: bool = False


@dataclass
class _Domain:
    lock: threading.Lock = field(default_factory=threading.Lock)
    last_end: float | None = None


@dataclass
class _Robots:
    parser: RobotFileParser | None  # None = could not be read: nothing is read from that site
    expires: float


class PageReader:
    def __init__(
        self,
        settings: Settings,
        db: DatabaseManager,
        client: httpx.Client | None = None,
        *,
        blocked: BlockedSites | None = None,
        clock: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], None] = time.sleep,
        resolver: Callable[[str], list[str]] | None = None,
    ) -> None:
        self._cfg = settings.reader
        self._db = db
        self._client = client or httpx.Client(timeout=self._cfg.timeout_s)
        self._blocked = blocked or BlockedSites.load(ROOT / self._cfg.blocked_sites_file)
        self._clock = clock
        self._sleep = sleep
        self._resolve = resolver or _system_resolver
        self._domains: dict[str, _Domain] = {}
        self._domains_lock = threading.Lock()
        self._robots: dict[str, _Robots] = {}
        self._robots_locks: dict[str, threading.Lock] = {}
        self._user_agent = f"{self._cfg.user_agent_name} (+{self._cfg.contact})"

    # --- public -----------------------------------------------------------------------------
    def access(self, url: str) -> Access:
        """Say whether an address may be read, without reading it (it may fetch robots.txt)."""
        checked = check_url(url)
        if isinstance(checked, str):
            return Access(False, ReadStatus.ERROR, checked)
        host = checked[0]
        reason = self._blocked.reason_for(host)
        if reason:
            return Access(False, ReadStatus.BLOCKED_BY_LIST, reason)
        if self._resolves_to_internal(host):
            return Access(False, ReadStatus.ERROR, "local or internal address")
        return self._robots_access(url)

    def read(self, url: str, search_id: int | None = None) -> PageResult:
        """Read one page. Every outcome is recorded in page_reads."""
        try:
            result = self._read(url)
        except Exception as exc:  # a bad page never stops the search (contract constraint 8)
            result = PageResult(url, ReadStatus.ERROR, reason=type(exc).__name__)
        self._db.add_page_read(strip_userinfo(url), result.status.value, result.reason, search_id)
        return result

    # --- reading ----------------------------------------------------------------------------
    def _read(self, url: str) -> PageResult:
        current = url
        for _ in range(self._cfg.max_redirects + 1):
            access = self.access(current)
            if not access.allowed:
                return PageResult(current, access.status, reason=access.reason)
            try:
                response = self._fetch(current)
            except httpx.HTTPError as exc:
                return PageResult(current, ReadStatus.UNREACHABLE, reason=type(exc).__name__)
            if response.status_code in (301, 302, 303, 307, 308):
                location = response.headers.get("location")
                if not location:
                    return PageResult(current, ReadStatus.ERROR, reason="redirect without target")
                current = urljoin(current, location)
                continue
            if response.status_code >= 400:
                return PageResult(current, ReadStatus.ERROR, reason=f"HTTP {response.status_code}")
            kind = response.headers.get("content-type", "").split(";")[0].strip().lower()
            if kind not in self._cfg.allowed_content_types:
                return PageResult(current, ReadStatus.ERROR, reason=f"content type {kind!r}")
            return PageResult(current, ReadStatus.OK, response.text, truncated=response.truncated)
        return PageResult(current, ReadStatus.ERROR, reason="too many redirects")

    # --- robots.txt -------------------------------------------------------------------------
    def _robots_access(self, url: str) -> Access:
        parts = urlsplit(url)
        port = f":{parts.port}" if parts.port else ""
        origin = f"{parts.scheme}://{(parts.hostname or '').lower().rstrip('.')}{port}"
        with self._origin_lock(origin):  # one robots.txt load per origin, even in parallel
            entry = self._robots.get(origin)
            if entry is None or entry.expires <= self._clock():
                entry = self._load_robots(origin)
                self._robots[origin] = entry
        if entry.parser is None:
            return Access(False, ReadStatus.UNREACHABLE, "robots.txt could not be read")
        if not entry.parser.can_fetch(self._cfg.user_agent_name, url):
            return Access(False, ReadStatus.BLOCKED_BY_ROBOTS, "robots.txt does not allow it")
        return Access(True)

    def _origin_lock(self, origin: str) -> threading.Lock:
        with self._domains_lock:
            return self._robots_locks.setdefault(origin, threading.Lock())

    def _load_robots(self, origin: str) -> _Robots:
        expires = self._clock() + self._cfg.robots_ttl_hours * 3600
        parser = RobotFileParser()
        response = self._fetch_robots(origin + "/robots.txt")
        if response is None or response.status_code >= 500:
            return _Robots(None, expires)
        if response.status_code >= 400:  # no robots.txt: everything allowed (RFC 9309)
            parser.parse([])
        else:
            parser.parse(response.text.splitlines())
        return _Robots(parser, expires)

    def _fetch_robots(self, url: str) -> _Response | None:
        """Fetch robots.txt following redirects; None if it cannot be read safely."""
        for _ in range(self._cfg.max_redirects + 1):
            checked = check_url(url)
            if isinstance(checked, str) or self._blocked.reason_for(checked[0]):
                return None
            if self._resolves_to_internal(checked[0]):
                return None
            try:
                response = self._fetch(url)
            except (httpx.HTTPError, httpx.InvalidURL, UnicodeError):
                return None
            if response.status_code not in (301, 302, 303, 307, 308):
                return response
            location = response.headers.get("location")
            if not location:
                return None
            url = urljoin(url, location)
        return None

    def _resolves_to_internal(self, host: str) -> bool:
        """True if the host is, or resolves to, a local or internal address."""
        ip = literal_ip(host)
        addresses = [str(ip)] if ip else self._resolve(host)
        return any((found := literal_ip(a)) is not None and is_internal(found) for a in addresses)

    # --- polite fetching --------------------------------------------------------------------
    def _fetch(self, url: str) -> _Response:
        """One request, alone on its domain, after the pause since the previous one."""
        host = (urlsplit(url).hostname or "").lower().rstrip(".")
        with self._domains_lock:
            domain = self._domains.setdefault(host, _Domain())
        with domain.lock:
            if domain.last_end is not None:
                wait = domain.last_end + self._cfg.domain_pause_s - self._clock()
                if wait > 0:
                    self._sleep(wait)
            try:
                return self._get(url)
            finally:
                domain.last_end = self._clock()

    def _get(self, url: str) -> _Response:
        headers = {"User-Agent": self._user_agent, "Accept": "text/html,text/plain;q=0.9"}
        limit = self._cfg.max_bytes
        with self._client.stream("GET", url, headers=headers, follow_redirects=False) as resp:
            body = bytearray()
            truncated = False
            for chunk in resp.iter_bytes():
                body.extend(chunk)
                if len(body) > limit:
                    del body[limit:]
                    truncated = True
                    break
            encoding = resp.encoding or "utf-8"
            return _Response(
                resp.status_code, resp.headers, bytes(body).decode(encoding, "replace"), truncated
            )


def _system_resolver(host: str) -> list[str]:
    """Addresses of a host; empty if it does not resolve (the request then fails on its own)."""
    try:
        return [str(info[4][0]) for info in socket.getaddrinfo(host, None)]
    except OSError:
        return []


@dataclass(frozen=True)
class _Response:
    status_code: int
    headers: httpx.Headers
    text: str
    truncated: bool
