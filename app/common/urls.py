"""URL checks shared by modules."""

from __future__ import annotations

from urllib.parse import urlsplit

MAX_URL_LENGTH = 2000


def is_web_url(url: str) -> bool:
    """True only for a plain http(s) URL with a host, no whitespace and no userinfo."""
    try:
        if not isinstance(url, str) or not url or len(url) > MAX_URL_LENGTH:
            return False
        if any(ch.isspace() for ch in url):
            return False
        parts = urlsplit(url)
        if parts.scheme.lower() not in ("http", "https"):
            return False
        if not parts.hostname or "@" in parts.netloc:
            return False
        parts.port  # noqa: B018 - raises ValueError on a bad port
        return True
    except (ValueError, TypeError):
        return False
