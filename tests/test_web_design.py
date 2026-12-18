"""The shared look of the dashboard: one stylesheet, the same top bar on every page."""

import re

import pytest

from app.main import WEB_DIR

PAGES = ("manual.html", "zones.html", "search.html", "companies.html", "metrics.html")
LINKS = ("manual.html", "zones.html", "search.html", "companies.html", "metrics.html")


@pytest.mark.parametrize("name", PAGES)
def test_every_page_has_the_brand_the_five_links_and_the_shared_stylesheet(name: str) -> None:
    page = (WEB_DIR / name).read_text(encoding="utf-8")
    assert 'class="brand">ClaudeForce<span>_</span>' in page
    assert 'href="tokens.css"' in page
    assert 'href="style.css"' in page
    assert page.index("tokens.css") < page.index("style.css")
    for link in LINKS:
        assert f'href="{link}"' in page
    assert page.count('aria-current="page"') == 1
    assert "<style" not in page and ' style="' not in page.replace(
        'id="chat-bar" style="width: 0"', ""
    )


def test_the_tokens_are_the_dark_theme_with_the_lime_accent() -> None:
    tokens = (WEB_DIR / "tokens.css").read_text(encoding="utf-8")
    assert "prefers-color-scheme" not in tokens
    assert "--bg: #0c0e12" in tokens and "--accent: #bef264" in tokens
    assert "--danger-bg: #2b1616" in tokens


def test_the_stylesheet_uses_the_tokens_and_defines_no_colour_variables() -> None:
    css = (WEB_DIR / "style.css").read_text(encoding="utf-8")
    assert ":root" not in css and "prefers-color-scheme" not in css
    assert "var(--accent)" in css


@pytest.mark.parametrize(
    "name", ["manual.js", "zones.js", "search.js", "companies.js", "metrics.js"]
)
def test_scripts_put_server_text_in_the_page_as_text_only(name: str) -> None:
    script = (WEB_DIR / name).read_text(encoding="utf-8")
    assert not re.search(r"innerHTML|outerHTML|insertAdjacentHTML|document\.write", script)


def test_the_manual_page_sends_the_marker_header_and_links_only_http() -> None:
    script = (WEB_DIR / "manual.js").read_text(encoding="utf-8")
    assert '"X-ClaudeForce": "1"' in script
    assert r"/^https?:\/\//i" in script
