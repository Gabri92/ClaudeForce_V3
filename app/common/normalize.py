"""Normalization used to deduplicate companies: site domain and company name (pure functions)."""

from __future__ import annotations

import re
import unicodedata
from urllib.parse import urlsplit

from app.common.urls import is_web_url

LEGAL_FORMS = frozenset(
    "bv gmbh srl spa ag ltd llc inc sa sas oy ab as nv plc".split(),
)

_INNER_DOT = re.compile(r"(?<=\w)\.(?=\w)")  # b.v. -> bv., s.r.l. -> srl.
_NOT_WORD = re.compile(r"[\W_]+")


def site_domain(url: str) -> str:
    """Lowercase host of a web URL without a leading 'www.'; '' if it is not a valid web URL."""
    if not is_web_url(url):
        return ""
    host = (urlsplit(url).hostname or "").lower().rstrip(".")
    bare = host.removeprefix("www.")
    return bare if "." in bare else host


def normalize_name(name: str) -> str:
    """Name for deduplication: no case, accents, punctuation or legal form (bv, gmbh, srl, ...)."""
    text = unicodedata.normalize("NFKD", name.casefold())
    text = "".join(ch for ch in text if not unicodedata.combining(ch))
    text = _INNER_DOT.sub("", text)
    tokens = _NOT_WORD.sub(" ", text).split()
    end = len(tokens)
    while end > 0 and tokens[end - 1] in LEGAL_FORMS:
        end -= 1
    return " ".join(tokens[:end] or tokens)
