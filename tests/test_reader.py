"""Page Reader: contract tests 3, 4 and 5, plus address checks, redirects and limits."""

import re
import threading
from pathlib import Path

import pytest

from app.common.models import ReadStatus
from app.common.settings import ROOT, load_settings
from app.db.manager import DatabaseManager
from app.db.queries import Queries
from app.reader.reader import PageReader
from tests.fakes.web import FakeClock, FakeWeb, Page


@pytest.fixture
def settings():
    return load_settings(ROOT / "config.toml", Path("missing.env"))


def _reader(settings, db, web: FakeWeb, clock: FakeClock | None = None, resolver=None):
    clock = clock or FakeClock()
    resolve = resolver or (lambda host: ["93.184.216.34"])  # no real DNS in tests
    return PageReader(
        settings, db, web.client(), clock=clock.now, sleep=clock.sleep, resolver=resolve
    )


def test_page_is_read_and_recorded(settings, db: DatabaseManager, queries: Queries) -> None:
    web = FakeWeb()
    web.add("https://acme.example/", "<html>Acme Srl</html>")
    result = _reader(settings, db, web).read("https://acme.example/")
    assert result.status is ReadStatus.OK and "Acme Srl" in result.text
    assert queries.page_reads()[0]["status"] == "ok"
    ua = web.requests[0].headers["user-agent"]
    assert ua.startswith("ClaudeForce (+") and settings.reader.contact in ua


def test_3_robots_txt_forbids_reading(settings, db: DatabaseManager, queries: Queries) -> None:
    """Contract test 3: a site that forbids access is not read; the stop is recorded."""
    web = FakeWeb()
    web.add_robots("https://closed.example", "User-agent: *\nDisallow: /")
    web.add("https://closed.example/", "secret")
    result = _reader(settings, db, web).read("https://closed.example/", search_id=None)
    assert result.status is ReadStatus.BLOCKED_BY_ROBOTS and result.text == ""
    assert not web.requested("https://closed.example/")
    row = queries.page_reads()[0]
    assert row["status"] == "blocked_by_robots" and row["reason"]


def test_3_robots_rules_apply_per_path_and_agent(settings, db: DatabaseManager) -> None:
    web = FakeWeb()
    web.add_robots(
        "https://mixed.example",
        "User-agent: ClaudeForce\nDisallow: /private\n\nUser-agent: *\nDisallow:",
    )
    web.add("https://mixed.example/public", "ok")
    web.add("https://mixed.example/private/x", "no")
    reader = _reader(settings, db, web)
    assert reader.read("https://mixed.example/public").status is ReadStatus.OK
    assert reader.read("https://mixed.example/private/x").status is ReadStatus.BLOCKED_BY_ROBOTS


def test_missing_robots_allows_but_broken_robots_blocks(settings, db: DatabaseManager) -> None:
    web = FakeWeb()
    web.add("https://norobots.example/", "ok")  # robots.txt answers 404: everything allowed
    web.add_robots("https://broken.example", "oops", status=503)
    web.add("https://broken.example/", "ok")
    reader = _reader(settings, db, web)
    assert reader.read("https://norobots.example/").status is ReadStatus.OK
    broken = reader.read("https://broken.example/")
    assert broken.status is ReadStatus.UNREACHABLE and not web.requested("https://broken.example/")


@pytest.mark.parametrize(
    "url",
    [
        "https://www.linkedin.com/company/acme",
        "https://linkedin.com/in/someone",
        "https://lnkd.in/abc",
        "https://www.google.com/search?q=hubs",
        "https://www.google.it/search?q=hubs",
        "https://www.bing.com/search?q=x",
        "https://duckduckgo.com/?q=x",
        "https://search.brave.com/search?q=x",
    ],
)
def test_4_blocked_sites_never_reach_the_network(settings, db, queries, url: str) -> None:
    """Contract test 4: no LinkedIn or search engine page passes through the Reader."""
    web = FakeWeb()
    web.add(url, "should never be read")
    result = _reader(settings, db, web).read(url)
    assert result.status is ReadStatus.BLOCKED_BY_LIST
    assert web.requests == []  # not even robots.txt
    assert queries.page_reads()[-1]["status"] == "blocked_by_list"


def test_4_redirect_to_a_blocked_site_is_stopped(settings, db: DatabaseManager) -> None:
    web = FakeWeb()
    web.add(
        "https://acme.example/", Page("", 302, headers={"location": "https://www.linkedin.com/x"})
    )
    result = _reader(settings, db, web).read("https://acme.example/")
    assert result.status is ReadStatus.BLOCKED_BY_LIST
    assert all("linkedin" not in str(r.url) for r in web.requests)


def test_4_plain_company_site_is_not_blocked(settings, db: DatabaseManager) -> None:
    web = FakeWeb()
    web.add("https://googlefan.example/", "ok")  # the label is "googlefan", not "google"
    assert _reader(settings, db, web).read("https://googlefan.example/").status is ReadStatus.OK


def test_5_one_request_at_a_time_per_domain_with_pause(settings, db: DatabaseManager) -> None:
    """Contract test 5: parallel readers never overlap on a domain and keep the pause."""
    clock = FakeClock()
    web = FakeWeb(clock, work_s=0.01)
    for i in range(6):
        web.add(f"https://busy.example/p{i}", "x")
    reader = _reader(settings, db, web, clock)
    threads = [
        threading.Thread(target=reader.read, args=(f"https://busy.example/p{i}",)) for i in range(6)
    ]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert len(web.requests) == 7  # six pages and robots.txt
    assert web.max_in_flight["busy.example"] == 1
    starts = sorted(web.times["busy.example"])
    pause = settings.reader.domain_pause_s
    assert all(b - a >= pause - 1e-9 for a, b in zip(starts, starts[1:], strict=False))


def test_5_different_domains_do_not_wait_for_each_other(settings, db: DatabaseManager) -> None:
    clock = FakeClock()
    web = FakeWeb(clock)
    web.add("https://a.example/", "x")
    web.add("https://b.example/", "x")
    reader = _reader(settings, db, web, clock)
    reader.read("https://a.example/")  # robots.txt, pause, page
    before = clock.now()
    reader.read("https://b.example/")  # waits only for its own robots.txt, not for a.example
    assert clock.now() - before == settings.reader.domain_pause_s


@pytest.mark.parametrize(
    "url",
    [
        "ftp://x.example/f", "file:///etc/passwd", "http://localhost/", "http://127.0.0.1/",
        "http://10.0.0.5/", "http://0x7f000001/", "http://2130706433/", "http://127.1/",
        "http://[::ffff:127.0.0.1]/", "http://169.254.169.254/", "http://192.168.1.1/", "http://[::1]/",
        "http://printer.local/",
        "nonsense",
    ],
)  # fmt: skip
def test_local_and_non_web_addresses_are_refused(settings, db, url: str) -> None:
    web = FakeWeb()
    result = _reader(settings, db, web).read(url)
    assert result.status is ReadStatus.ERROR and web.requests == []


def test_redirects_are_followed_and_limited(settings, db: DatabaseManager) -> None:
    web = FakeWeb()
    web.add("https://acme.example/old", Page("", 301, headers={"location": "/new"}))
    web.add("https://acme.example/new", "arrived")
    web.add("https://loop.example/", Page("", 302, headers={"location": "/"}))
    reader = _reader(settings, db, web)
    assert reader.read("https://acme.example/old").text == "arrived"
    assert reader.read("https://loop.example/").reason == "too many redirects"


def test_errors_and_limits_do_not_raise(settings, db: DatabaseManager) -> None:
    web = FakeWeb()
    web.add("https://acme.example/gone", Page("no", 404, "text/plain"))
    web.add("https://acme.example/file.pdf", Page("%PDF", 200, "application/pdf"))
    web.add("https://acme.example/big", "x" * (settings.reader.max_bytes + 500))
    reader = _reader(settings, db, web)
    assert reader.read("https://acme.example/gone").reason == "HTTP 404"
    assert "content type" in reader.read("https://acme.example/file.pdf").reason
    big = reader.read("https://acme.example/big")
    assert big.truncated and len(big.text) == settings.reader.max_bytes


def test_only_the_reader_imports_httpx() -> None:
    """Only the Reader is a web client (STRUTTURA.md rule 4)."""
    pattern = re.compile(r"^\s*(import|from)\s+httpx\b", re.MULTILINE)
    offenders = [
        str(p)
        for p in Path("app").rglob("*.py")
        if "reader" not in p.parts and pattern.search(p.read_text(encoding="utf-8"))
    ]
    assert offenders == []


def test_host_resolving_to_an_internal_address_is_refused(settings, db: DatabaseManager) -> None:
    web = FakeWeb()
    web.add("https://sneaky.example/", "internal")
    reader = _reader(settings, db, web, resolver=lambda host: ["10.1.2.3"])
    result = reader.read("https://sneaky.example/")
    assert result.status is ReadStatus.ERROR and web.requests == []


def test_3_redirected_robots_txt_is_followed(settings, db: DatabaseManager) -> None:
    """A robots.txt that redirects (e.g. to www) must still be obeyed."""
    web = FakeWeb()
    web.add(
        "https://acme.example/robots.txt",
        Page("", 301, headers={"location": "https://www.acme.example/robots.txt"}),
    )
    web.add_robots("https://www.acme.example", "User-agent: *\nDisallow: /")
    web.add(
        "https://acme.example/", Page("", 301, headers={"location": "https://www.acme.example/"})
    )
    web.add("https://www.acme.example/", "secret")
    assert _reader(settings, db, web).read("https://acme.example/").status is (
        ReadStatus.BLOCKED_BY_ROBOTS
    )
    assert not web.requested("https://www.acme.example/")


def test_robots_redirect_to_a_blocked_site_means_not_read(settings, db: DatabaseManager) -> None:
    web = FakeWeb()
    web.add(
        "https://acme.example/robots.txt",
        Page("", 302, headers={"location": "https://www.linkedin.com/robots.txt"}),
    )
    web.add("https://acme.example/", "page")
    assert _reader(settings, db, web).read("https://acme.example/").status is ReadStatus.UNREACHABLE
    assert not web.requested("https://acme.example/")


def test_5_trailing_dot_and_userinfo_share_the_domain_lock(settings, db: DatabaseManager) -> None:
    clock = FakeClock()
    web = FakeWeb(clock)
    web.add("https://acme.example/a", "x")
    web.add("https://acme.example./b", "x")
    reader = _reader(settings, db, web, clock)
    reader.read("https://acme.example/a")
    reader.read("https://user:pw@acme.example./b")
    times = sorted(web.times["acme.example"] + web.times.get("acme.example.", []))
    assert len(web.requests) == 3  # one robots.txt, two pages
    assert all(
        b - a >= settings.reader.domain_pause_s for a, b in zip(times, times[1:], strict=False)
    )


def test_malformed_address_does_not_raise(settings, db: DatabaseManager, queries: Queries) -> None:
    web = FakeWeb()
    result = _reader(settings, db, web).read("https://acme.example:99999999/")
    assert result.status is not ReadStatus.OK
    assert queries.page_reads()[-1]["url"] == "https://acme.example:99999999/"


def test_userinfo_is_not_stored_in_page_reads(settings, db, queries: Queries) -> None:
    web = FakeWeb()
    web.add("https://acme.example/", "x")
    _reader(settings, db, web).read("https://user:secret@acme.example/")
    assert "secret" not in queries.page_reads()[-1]["url"]
