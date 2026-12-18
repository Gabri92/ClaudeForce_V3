"""Companies dashboard page: static checks of the source and one run in node with a fake DOM.

The page only reads: no change request, no HTML built from strings, links only from http(s)
addresses, the guards against stale answers, English texts.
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


def read(name: str) -> str:
    return (WEB_DIR / name).read_text(encoding="utf-8")


def test_the_page_and_its_script_are_served() -> None:
    client = TestClient(create_app(), base_url="http://127.0.0.1")
    page = client.get("/companies.html")
    assert page.status_code == 200 and 'lang="en"' in page.text
    assert re.search(r"<title>Companies[^<]*</title>", page.text)
    assert client.get("/companies.js").status_code == 200


def test_no_html_is_built_from_strings() -> None:
    for name in ("companies.html", "companies.js"):
        for forbidden in FORBIDDEN:
            assert forbidden not in read(name), f"{forbidden} found in {name}"


def test_the_page_changes_only_through_request_and_the_header_comes_from_one_place() -> None:
    script = read("companies.js")
    assert script.count('"X-ClaudeForce"') == 1 and "function request(" in script
    for verb in ("PUT", "DELETE", "PATCH"):
        assert f'"{verb}"' not in script
    posts = re.findall(r'"POST", "([^"]+)"', script)
    assert posts == ["/companies/evaluation", "/companies/evaluation/stop"]
    assert script.count('request("POST", `/companies/${') == 1  # company actions: one place
    actions = set(re.findall(r'runAction\(id, "([a-z/]+)"', script))
    assert actions == {"restore", "contact", "contact/undo", "archive", "exclude"}
    assert 'runAction(shownCard, "feedback"' in script
    assert "confirmExclude" in script  # exclusion needs a second click
    assert "pagehide" in script and "evalPending" in script  # polling guards


def test_links_are_made_in_one_place_from_http_addresses_only() -> None:
    script = read("companies.js")
    assert script.count(".href =") == 1
    assert script.count('"http:"') == 1 and script.count('"https:"') == 1
    assert script.index('parsed.protocol !== "http:"') < script.index(".href =")
    assert 'rel = "noopener noreferrer"' in script
    assert 'setAttribute("href"' not in script


def test_the_lists_of_the_contract_and_english_texts_are_there() -> None:
    script = read("companies.js")
    for name in ("High", "Medium", "Low", "Minimal", "Contacted", "No contact", "Archived"):
        assert f'"{name}"' in script, name
    for text in (
        "Server not reachable: try again.",
        "Invalid response from the server.",
        "No company in this list.",
        "Not evaluated yet.",
    ):
        assert text in script, text
    assert "Failed to fetch" not in script


def test_stale_answers_are_ignored() -> None:
    script = read("companies.js")
    assert "listSeq" in script and "cardSeq" in script
    assert script.count("token === listSeq") + script.count("token !== listSeq") >= 2
    assert "token === cardSeq" in script


NODE_HARNESS = r"""
const fs = require("fs");
const vm = require("vm");
const created = [];
const nodes = {};
const mk = (tag) => {
  const node = {
    tag, textContent: "", hidden: false, children: [], listeners: {}, className: "", attrs: {},
    append(...items) { this.children.push(...items); },
    replaceChildren(...items) { this.children = items; },
    addEventListener(type, fn) { this.listeners[type] = fn; },
    setAttribute(name, value) { this.attrs[name] = value; },
  };
  created.push(node);
  return node;
};
const byId = (id) => (nodes[id] ??= mk("div"));
const EVIL = "<img src=x onerror=alert(1)> BV";
const list = {
  view: "high", truncated: false,
  counts: { high: 1, medium: 0, low: 0, minimal: 0, to_evaluate: 0, contacted: 0,
            contact_missing: 0, archived: 0 },
  companies: [{ id: 5, name: EVIL, website: "javascript:alert(1)", city: "Delft", country: "NL",
                status: "to_evaluate", zone: "Delft", score: 91, band: "high", contacts: 1 }],
};
const card = {
  id: 5, name: EVIL, website: "javascript:alert(1)", city: "Delft", country: "NL",
  status: "to_evaluate", zone: "Delft",
  sources: ["https://cluster.example/members", "data:text/html,x"],
  contacts: [{ type: "form", value: "javascript:alert(2)", page: "https://acme.example/contact" },
             { type: "email", value: "info@acme.example", page: "https://acme.example/" }],
  evaluation: { score: 91, band: "high", rationale: "<b>Ottima</b> aderenza.",
                criteria: [{ name: "sector", value: 91 }], model: "claude-haiku-5-5",
                created_at: "2026-12-16T10:00:00Z" },
};
const calls = [];
const ctx = {
  URL, setTimeout, clearTimeout,
  window: { addEventListener() {} },
  document: { getElementById: byId, createElement: mk },
  history: { replaceState() {} },
  location: { hash: "" },
  fetch: async (url, options = {}) => {
    calls.push(`${options.method} ${url}`);
    const evaluation = { running: false, done: 0, failed: 0, left: 0, available: true };
    const body = url.includes("view=") ? list : url.includes("evaluation") ? evaluation : card;
    return { ok: true, status: 200, json: async () => body };
  },
};
vm.createContext(ctx);
vm.runInContext(fs.readFileSync(process.argv[1], "utf8"), ctx);
const tick = () => new Promise((resolve) => setImmediate(resolve));
(async () => {
  for (let i = 0; i < 10; i++) await tick();
  const open = created.find((n) => n.tag === "button" && n.textContent === EVIL);
  open.listeners.click();
  for (let i = 0; i < 10; i++) await tick();
  const links = created.filter((n) => n.tag === "a").map((n) => n.href);
  process.stdout.write(JSON.stringify({
    calls, links, title: byId("card-title").textContent,
    rationale: byId("card-rationale").textContent,
    score: byId("card-score").textContent, error: byId("error").textContent,
  }));
})();
"""


@pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")
def test_the_page_shows_server_text_as_text_and_never_links_a_bad_address() -> None:
    result = subprocess.run(
        ["node", "-e", NODE_HARNESS, str(WEB_DIR / "companies.js")],
        capture_output=True,
        encoding="utf-8",
        check=False,
        timeout=30,
    )
    assert result.returncode == 0, result.stderr
    data = json.loads(result.stdout)
    assert data["calls"] == [
        "GET /api/companies?view=high",
        "GET /api/companies/evaluation",
        "GET /api/companies/5",
    ]
    assert data["title"] == "<img src=x onerror=alert(1)> BV"  # as text, through textContent
    assert data["rationale"] == "<b>Ottima</b> aderenza."
    assert data["score"] == "Score: 91/100 — band High"
    assert data["error"] == ""
    # Only the http(s) addresses became links; javascript: and data: stayed plain text.
    assert data["links"] == [
        "https://acme.example/contact",
        "https://acme.example/",
        "https://cluster.example/members",
    ]


ACTIONS_TAIL = r"""
(async () => {
  for (let i = 0; i < 10; i++) await tick();
  created.find((n) => n.tag === "button" && n.textContent === EVIL).listeners.click();
  for (let i = 0; i < 10; i++) await tick();
  const buttons = (text) => created.filter((n) => n.tag === "button" && n.textContent === text);
  const latest = (text) => buttons(text).pop();
  const labels = created.filter((n) => n.tag === "button").map((n) => n.textContent);
  latest("Exclude for good").listeners.click(); // armed only: nothing is sent
  for (let i = 0; i < 10; i++) await tick();
  const afterFirst = calls.length;
  latest("Confirm: exclude for good").listeners.click();
  for (let i = 0; i < 10; i++) await tick();
  latest("Mark as contacted").listeners.click();
  for (let i = 0; i < 10; i++) await tick();
  process.stdout.write(JSON.stringify({ calls, afterFirst, labels, bodies }));
})();
"""


@pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")
def test_the_actions_of_the_card_send_the_right_requests_and_exclusion_needs_two_clicks() -> None:
    head = NODE_HARNESS.split("(async () => {")[0]
    head = head.replace(
        "calls.push(`${options.method} ${url}`);",
        "calls.push(`${options.method} ${url}`); bodies.push(options.body || null);",
    ).replace("const calls = [];", "const calls = []; const bodies = [];")
    result = subprocess.run(
        ["node", "-e", head + ACTIONS_TAIL, str(WEB_DIR / "companies.js")],
        capture_output=True,
        encoding="utf-8",
        check=False,
        timeout=30,
    )
    assert result.returncode == 0, result.stderr
    data = json.loads(result.stdout)
    assert data["afterFirst"] == 3  # list, evaluation, card: the first exclude click sends nothing
    posts = [c for c in data["calls"] if c.startswith("POST")]
    assert posts == ["POST /api/companies/5/exclude", "POST /api/companies/5/contact"]
    assert '{"outcome":"contacted"}' in data["bodies"] and "{}" in data["bodies"]
    for text in ("Mark as contacted", "Archive", "Exclude for good"):
        assert text in data["labels"], text
    assert "Restore" not in data["labels"]  # a company that is not archived


@pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")
def test_the_script_is_valid_javascript() -> None:
    result = subprocess.run(
        ["node", "--check", str(WEB_DIR / "companies.js")],
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stderr
