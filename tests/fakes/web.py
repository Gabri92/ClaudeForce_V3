"""Fake web: sites with real robots.txt rules, served through httpx.MockTransport."""

from __future__ import annotations

import threading
import time
from dataclasses import dataclass

import httpx


@dataclass
class Page:
    body: str = "<html><body>Hello</body></html>"
    status: int = 200
    content_type: str = "text/html; charset=utf-8"
    headers: dict[str, str] | None = None


class FakeClock:
    """Virtual time shared by threads: sleeping only moves the clock forward."""

    def __init__(self) -> None:
        self._now = 1000.0
        self._lock = threading.Lock()

    def now(self) -> float:
        with self._lock:
            return self._now

    def sleep(self, seconds: float) -> None:
        with self._lock:
            self._now += seconds


class FakeWeb:
    """Maps URLs to pages and records every request (time, in-flight requests, headers)."""

    def __init__(self, clock: FakeClock | None = None, work_s: float = 0.0) -> None:
        self.pages: dict[str, Page] = {}
        self.requests: list[httpx.Request] = []
        self.times: dict[str, list[float]] = {}
        self.max_in_flight: dict[str, int] = {}
        self._in_flight: dict[str, int] = {}
        self._clock = clock
        self._work_s = work_s
        self._lock = threading.Lock()

    def add(self, url: str, page: Page | str) -> None:
        self.pages[url] = page if isinstance(page, Page) else Page(page)

    def add_robots(self, origin: str, text: str, status: int = 200) -> None:
        self.pages[origin + "/robots.txt"] = Page(text, status, "text/plain")

    def client(self) -> httpx.Client:
        return httpx.Client(transport=httpx.MockTransport(self._handle))

    def requested(self, url: str) -> bool:
        return any(str(r.url) == url for r in self.requests)

    def _handle(self, request: httpx.Request) -> httpx.Response:
        host = request.url.host
        with self._lock:
            self.requests.append(request)
            if self._clock:
                self.times.setdefault(host, []).append(self._clock.now())
            self._in_flight[host] = self._in_flight.get(host, 0) + 1
            peak = max(self.max_in_flight.get(host, 0), self._in_flight[host])
            self.max_in_flight[host] = peak
        try:
            if self._work_s:
                time.sleep(self._work_s)  # real time, so overlapping requests would be seen
            page = self.pages.get(str(request.url))
            if page is None:
                return httpx.Response(404, text="not found", headers={"content-type": "text/plain"})
            headers = {"content-type": page.content_type, **(page.headers or {})}
            return httpx.Response(page.status, text=page.body, headers=headers)
        finally:
            with self._lock:
                self._in_flight[host] -= 1
