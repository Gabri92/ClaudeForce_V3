"""Local-language search terms per country (reference/local_terms.toml).

The agents search the web in English AND in the language of the country of the zone: the member
lists of clusters, associations and fairs are often best found with local words ("socios",
"leden", "expositores"). The file is our own data (editable); a bad file raises ConfigError.
"""

from __future__ import annotations

import logging
import threading
import tomllib
from dataclasses import dataclass
from pathlib import Path

from app.common.errors import ConfigError
from app.common.settings import ROOT

LOCAL_TERMS_FILE = ROOT / "reference" / "local_terms.toml"
COUNTRY_LENGTH = 2

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class CountryTerms:
    language: str
    terms: tuple[str, ...]

    def line(self) -> str:
        """The context line for the agents: `local-language search: <language>; terms: ...`."""
        return f"local-language search: {self.language}; terms: {', '.join(self.terms)}"


@dataclass(frozen=True)
class LocalTerms:
    countries: dict[str, CountryTerms]

    @classmethod
    def load(cls, path: Path = LOCAL_TERMS_FILE) -> LocalTerms:
        try:
            raw = tomllib.loads(path.read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError, tomllib.TOMLDecodeError) as exc:
            raise ConfigError(f"local terms file {path.name} is unreadable: {exc!r}") from exc
        countries: dict[str, CountryTerms] = {}
        for code, entry in raw.items():
            where = f"local terms: [{code}]"
            if len(code) != COUNTRY_LENGTH or not code.isalpha() or code != code.upper():
                raise ConfigError(f"{where} is not an ISO 3166-1 alpha-2 code in capitals")
            if not isinstance(entry, dict) or set(entry) != {"language", "terms"}:
                raise ConfigError(f"{where} must have exactly `language` and `terms`")
            language, terms = entry["language"], entry["terms"]
            if not isinstance(language, str) or not language.strip():
                raise ConfigError(f"{where}: language must be a non-empty string")
            ok = isinstance(terms, list) and terms
            if not ok or not all(isinstance(t, str) and t.strip() for t in terms):
                raise ConfigError(f"{where}: terms must be a non-empty list of strings")
            clean = tuple(" ".join(t.split()) for t in terms)
            if len(set(clean)) != len(clean):
                raise ConfigError(f"{where}: terms has duplicates")
            countries[code] = CountryTerms(" ".join(language.split()), clean)
        if not countries:
            raise ConfigError(f"local terms file {path.name} has no country")
        return cls(countries)

    def lookup(self, country: str) -> CountryTerms | None:
        """The terms of an ISO country code (any case), or None if the country is unknown."""
        return self.countries.get((country or "").strip().upper())


class LazyLocalTerms:
    """The terms file, read at the first lookup. A bad file never fails the start of the program
    nor a search: it is logged once and every lookup gives None (English search only)."""

    def __init__(self, path: Path = LOCAL_TERMS_FILE) -> None:
        self._path = path
        self._terms: LocalTerms | None = None
        self._tried = False
        self._lock = threading.Lock()

    def lookup(self, country: str) -> CountryTerms | None:
        with self._lock:
            if not self._tried:
                self._tried = True
                try:
                    self._terms = LocalTerms.load(self._path)
                except ConfigError as exc:
                    log.warning("local terms not loaded, English search only: %s", exc)
        return self._terms.lookup(country) if self._terms is not None else None
