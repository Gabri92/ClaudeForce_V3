"""Zones dashboard: static checks of the source files (not a browser run).

These tests read zones.html and zones.js as text and check the rules that can be seen in the
source: no HTML built from strings, the change header on every POST/PUT, only http(s) links,
the checkboxes set only from the server status, Italian text, and the nav links. They do not
run the page; the syntax check with node is the only execution, and it is skipped without node.
"""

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


def client() -> TestClient:
    return TestClient(create_app(), base_url="http://127.0.0.1")


def read(name: str) -> str:
    return (WEB_DIR / name).read_text(encoding="utf-8")


def test_zones_page_and_script_are_served() -> None:
    page = client().get("/zones.html")
    assert page.status_code == 200
    assert re.search(r"<title>Zone[^<]*</title>", page.text)
    assert 'lang="it"' in page.text
    assert client().get("/zones.js").status_code == 200


def test_zones_files_never_build_html_from_strings() -> None:
    for name in ("zones.html", "zones.js"):
        text = read(name)
        for forbidden in FORBIDDEN:
            assert forbidden not in text, f"{forbidden} found in {name}"


def test_every_change_sends_the_header_from_one_helper() -> None:
    script = read("zones.js")
    assert script.count('"X-ClaudeForce"') == 1
    assert "function requestHeaders(" in script
    assert "headers: requestHeaders(" in script
    assert 'api("POST"' in script and 'api("PUT"' in script


def test_checkboxes_are_set_only_from_the_server_status() -> None:
    script = read("zones.js")
    assert not re.search(r"checked\s*[:=]\s*true", script)
    assignments = [line for line in script.splitlines() if ".checked =" in line]
    assert assignments, "the checkbox state must come from somewhere"
    for line in assignments:
        assert 'zone.status === "selected"' in line


def test_only_http_and_https_sources_become_links() -> None:
    script = read("zones.js")
    lines = script.splitlines()
    assert ".href =" not in script
    # Two hrefs exist: the fixed link to manual.html in the error box, and the source link.
    # The source link (the one with the variable url) must follow the http(s) check.
    href_lines = [i for i, line in enumerate(lines) if 'setAttribute("href", url)' in line]
    assert len(href_lines) == 1
    guard = href_lines[0]
    assert any(r"/^https?:\/\//.test(url)" in lines[j] for j in range(max(0, guard - 5), guard)), (
        "the href must be set only after the http(s) check"
    )
    assert 'setAttribute("target", "_blank")' in script
    assert 'setAttribute("rel", "noopener noreferrer")' in script


def test_ids_are_checked_and_only_a_404_clears_the_stored_search() -> None:
    script = read("zones.js")
    assert "Number.isSafeInteger" in script
    assert "error.status === 404" in script


def test_polling_and_request_guards_are_present() -> None:
    script = read("zones.js")
    assert "POLL_MS = 3000" in script
    assert "pagehide" in script
    assert "requestSeq" in script


def test_no_raw_technical_text_is_shown() -> None:
    script = read("zones.js")
    assert "Campi mancanti" not in script
    assert "USD" in script


def test_zones_page_text_is_italian() -> None:
    page = read("zones.html")
    script = read("zones.js")
    assert "Cerca i poli" in page
    assert "Conferma le zone scelte" in page
    assert "Sto cercando nel web, può servire un minuto…" in script
    assert "Ricerca fallita: avviane una nuova." in script
    assert "Server non raggiungibile: riprova." in script


def test_nav_links_both_pages_with_accessible_current_page() -> None:
    for name, current in (("manual.html", "Manuale"), ("zones.html", "Zone")):
        text = read(name)
        assert 'href="manual.html"' in text and 'href="zones.html"' in text
        assert 'aria-label="Principale"' in text
        assert 'aria-current="page"' in text
        assert re.search(rf'aria-current="page">{current}</a>|>{current}</a>', text)


def test_status_lines_are_live_regions() -> None:
    page = read("zones.html")
    assert 'id="status" aria-live="polite"' in page
    assert 'id="cost" aria-live="polite"' in page


def test_company_phases_show_the_link_and_only_zone_search_waits() -> None:
    script = read("zones.js")
    assert 'search.phase === "zones_selected"' in script
    assert 'search.phase.startsWith("companies")' in script
    assert 'search.phase === "finding_zones"' in script
    # The wait text and the polling come only from the zone search.
    assert "currentFinding" in script
    assert "if (currentFinding) schedulePoll" in script


@pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")
def test_zones_script_is_valid_javascript() -> None:
    result = subprocess.run(
        ["node", "--check", str(WEB_DIR / "zones.js")],
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stderr


def test_sector_and_size_are_chosen_from_the_server_options() -> None:
    page = read("zones.html")
    script = read("zones.js")
    assert '<select id="sector">' in page and "Scegli un settore" in page
    assert re.search(r"<fieldset[^>]*>\s*<legend>Taglia \(dipendenti\): una o più fasce", page)
    assert "Le fasce sono quelle dei profili LinkedIn." in page
    assert 'type="text"' not in page
    assert 'api("GET", "/taxonomy")' in script
    assert "Impossibile caricare le opzioni: riprova." in script
    assert "{ sector, sizes }" in script


def test_search_button_waits_for_a_sector_and_a_band() -> None:
    page = read("zones.html")
    script = read("zones.js")
    assert re.search(r'id="search-go"[^>]*\bdisabled\b', page)
    assert "!optionsLoaded || !chosenSector() || chosenSizes().length === 0" in script


def test_options_failure_keeps_the_error_and_offers_a_retry() -> None:
    page = read("zones.html")
    script = read("zones.js")
    assert re.search(r'id="options-retry"[^>]*hidden[^>]*>Riprova</button>', page)
    assert 'addEventListener("click", start)' in script
    # No stored search is loaded over the error when the options failed.
    assert "if (!(await loadOptions())) return;" in script


def test_old_free_text_sector_shows_a_hint() -> None:
    page = read("zones.html")
    script = read("zones.js")
    assert 'id="form-hint"' in page
    assert "Ricerca precedente con settore libero: scegli un settore dalla lista." in script
