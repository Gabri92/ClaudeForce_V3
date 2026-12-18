"""Ricerca dashboard: static checks of the source files (not a browser run).

These tests read ricerca.html, ricerca.js and zones.js as text and check the rules that can be
seen in the source: no HTML built from strings, the change header from one helper, the buttons
driven by the server `can` flags, the confirm before cancel, the polling guards, Italian errors,
the same nav in the three pages, and no link built from API data. They do not run the page; the
syntax check with node is the only execution, and it is skipped without node.
"""

import json
import re
import shutil
import subprocess

import pytest
from fastapi.testclient import TestClient

from app.main import WEB_DIR, create_app

FORBIDDEN = (
    "innerHTML",
    "outerHTML",
    "insertAdjacentHTML",
    "document.write",
    "eval(",
    "new Function",
)
PAGES = ("manual.html", "zones.html", "ricerca.html", "aziende.html", "metriche.html")


def client() -> TestClient:
    return TestClient(create_app(), base_url="http://127.0.0.1")


def read(name: str) -> str:
    return (WEB_DIR / name).read_text(encoding="utf-8")


def nav_of(name: str) -> str:
    match = re.search(r"<nav[^>]*>.*?</nav>", read(name), re.DOTALL)
    assert match, f"no nav in {name}"
    # The only difference between the pages is which link carries aria-current.
    return re.sub(r' aria-current="page"', "", match.group(0))


def test_ricerca_page_and_script_are_served() -> None:
    page = client().get("/ricerca.html")
    assert page.status_code == 200
    assert re.search(r"<title>Ricerca[^<]*</title>", page.text)
    assert 'lang="it"' in page.text
    assert client().get("/ricerca.js").status_code == 200


def test_forbidden_dom_apis_are_absent_from_both_scripts() -> None:
    for name in ("ricerca.html", "ricerca.js", "zones.js"):
        text = read(name)
        for forbidden in FORBIDDEN:
            assert forbidden not in text, f"{forbidden} found in {name}"


def test_every_post_sends_the_header_from_one_helper() -> None:
    script = read("ricerca.js")
    assert script.count('"X-ClaudeForce"') == 1
    assert "function requestHeaders(" in script
    assert "headers: requestHeaders(" in script
    assert 'askProgress("POST"' in script
    assert 'api("POST"' not in script


def test_buttons_are_driven_only_by_the_can_flags() -> None:
    script = read("ricerca.js")
    for key in ("run", "pause", "resume", "cancel"):
        assert f"can.{key}" in script
    disabling = [line for line in script.splitlines() if ".disabled =" in line]
    assert len(disabling) == 4
    for line in disabling:
        assert "status" not in line and "phase" not in line, line
        assert "pending > 0" in line or "busy" in line, line


def test_cancel_asks_for_confirmation_first() -> None:
    script = read("ricerca.js")
    confirm = script.find("window.confirm(")
    assert confirm != -1
    assert confirm < script.find('command("cancel")')


def test_polling_and_request_guards_are_present() -> None:
    script = read("ricerca.js")
    assert "POLL_MS = 3000" in script
    assert "pagehide" in script
    assert "requestSeq" in script
    assert "pending" in script


def test_only_a_404_clears_the_stored_search() -> None:
    script = read("ricerca.js")
    assert "Number.isSafeInteger" in script
    assert "error.status === 404" in script
    assert script.count("clearSearch();") == 1  # only the 404 branch calls it


def test_italian_errors_are_present_and_raw_text_is_not_shown() -> None:
    script = read("ricerca.js")
    assert "Server non raggiungibile: riprova." in script
    assert "Risposta del server non valida." in script
    assert "Failed to fetch" not in script
    assert "Nessuna ricerca: scegli prima le zone." in read("ricerca.html")
    assert "Stato sconosciuto" in script


def test_nav_is_identical_in_every_page() -> None:
    navs = {name: nav_of(name) for name in PAGES}
    assert len(set(navs.values())) == 1, navs
    for name in PAGES:
        assert 'href="ricerca.html"' in read(name)
        assert 'aria-label="Principale"' in read(name)
    assert 'aria-current="page">Ricerca</a>' in read("ricerca.html")


def test_skipped_sites_are_text_and_never_links() -> None:
    script = read("ricerca.js")
    assert ".href =" not in script
    assert 'setAttribute("href"' not in script
    assert 'el("a"' not in script
    assert 'createElement("a")' not in script


def test_hash_pageshow_and_refresh_after_a_failed_command_are_handled() -> None:
    script = read("ricerca.js")
    assert 'addEventListener("hashchange"' in script
    assert "parseId(location.hash" in script
    assert 'addEventListener("pageshow"' in script
    assert "event.persisted" in script
    # A failed command reads the progress again; a failed poll keeps polling while running.
    assert "handleError(error, true)" in script
    assert "refresh(searchId, false)" in script
    assert "schedulePoll(searchId)" in script


def test_skipped_sites_show_their_status_in_italian() -> None:
    page = read("ricerca.html")
    script = read("ricerca.js")
    assert "Siti non letti" in page
    assert "Siti saltati" not in page
    for label in (
        "vietato da robots.txt",
        "nella lista dei siti vietati",
        "non raggiungibile",
        "non letto",
    ):
        assert label in script, label
    assert "Fallita: puoi riprendere" in script


NODE_HARNESS = r"""
const fs = require("fs");
const vm = require("vm");
const nodes = {};
const mk = (tag) => ({
  tag, textContent: "", hidden: false, disabled: false, children: [], listeners: {}, className: "",
  append(...items) { this.children.push(...items); },
  replaceChildren(...items) { this.children = items; },
  addEventListener(type, fn) { this.listeners[type] = fn; },
  setAttribute() {},
});
const byId = (id) => (nodes[id] ??= mk("div"));
const progress = (status, phase, can) => ({
  search: { id: 7, sector: "Software", size: "10-50", status, phase, manual_version: 1 },
  zones: [], counts: { found: 0, new: 0, to_evaluate: 0, contact_missing: 0 },
  skipped_sites: [], cost: { calls: 1, web_searches: 0, cost_usd: 0.02 }, can,
});
const off = { run: false, pause: false, resume: false, cancel: false };
const answers = [
  { status: 200, body: progress("created", "zones_selected", { ...off, run: true }) },
  { status: 409, body: { detail: "Ricerca già finita." } },
  { status: 200, body: progress("done", "companies_done", off) },
];
const calls = [];
const ctx = {
  document: { getElementById: byId, createElement: mk },
  window: { addEventListener() {}, confirm: () => true },
  location: { hash: "#7", pathname: "/ricerca.html" },
  history: { replaceState() {} },
  sessionStorage: { getItem: () => null, setItem() {}, removeItem() {} },
  fetch: async (url, options = {}) => {
    calls.push(`${options.method || "GET"} ${url}`);
    const answer = answers.shift();
    return { ok: answer.status < 400, status: answer.status, json: async () => answer.body };
  },
};
vm.createContext(ctx);
vm.runInContext(fs.readFileSync(process.argv[1], "utf8"), ctx);
const tick = () => new Promise((resolve) => setImmediate(resolve));
(async () => {
  for (let i = 0; i < 10; i++) await tick();
  byId("run-go").listeners.click();
  for (let i = 0; i < 10; i++) await tick();
  const status = byId("status").textContent;
  const error = byId("error").textContent;
  process.stdout.write(JSON.stringify({ calls, error, status }));
})();
"""


@pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")
def test_failed_run_reloads_the_progress_in_node() -> None:
    """Runs ricerca.js in node with a fake DOM: a 409 on run shows the error, then reloads."""
    result = subprocess.run(
        ["node", "-e", NODE_HARNESS, str(WEB_DIR / "ricerca.js")],
        capture_output=True,
        encoding="utf-8",
        check=False,
        timeout=30,
    )
    assert result.returncode == 0, result.stderr
    data = json.loads(result.stdout)
    assert data["calls"] == [
        "GET /api/searches/7/progress",
        "POST /api/searches/7/run",
        "GET /api/searches/7/progress",
    ]
    assert data["error"] == "Ricerca già finita."
    assert data["status"] == "Finita"


def test_zones_page_links_to_the_search_with_a_fixed_path() -> None:
    script = read("zones.js")
    assert "ricerca.html#${id}" in script
    assert "Vai alla ricerca" in script
    assert "Zone scelte:" in script
    assert "La ricerca delle aziende arriva nella prossima fase." not in script


@pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")
def test_ricerca_script_is_valid_javascript() -> None:
    result = subprocess.run(
        ["node", "--check", str(WEB_DIR / "ricerca.js")],
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stderr
