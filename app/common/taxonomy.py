"""The options of the search parameters: sectors and size bands (reference/taxonomy.toml)."""

from __future__ import annotations

import re
import tomllib
from dataclasses import dataclass
from pathlib import Path

from app.common.errors import ConfigError, SearchError
from app.common.settings import ROOT

TAXONOMY_FILE = ROOT / "reference" / "taxonomy.toml"
MSG_BAD_SECTOR = "Settore non valido: scegli uno dei settori proposti."
MSG_BAD_SIZE = "Taglia non valida: scegli una o più fasce proposte."
_BAND = re.compile(r"^(\d+)(?:-(\d+)|(\+))$")


def _band_range(band: str) -> tuple[int, int | None]:
    match = _BAND.match(band)
    if match is None:
        raise ValueError(band)
    low = int(match.group(1))
    if match.group(3):
        return low, None
    high = int(match.group(2))
    if high < low:
        raise ValueError(band)
    return low, high


def _strings(raw: object, name: str) -> tuple[str, ...]:
    ok = isinstance(raw, list) and raw and all(isinstance(x, str) and x.strip() for x in raw)
    if not ok:
        raise ConfigError(f"taxonomy: {name} must be a non-empty list of non-empty strings")
    items = tuple(str(x).strip() for x in raw)  # type: ignore[union-attr]
    if len(set(items)) != len(items):
        raise ConfigError(f"taxonomy: {name} has duplicates")
    return items


@dataclass(frozen=True)
class Taxonomy:
    sectors: tuple[str, ...]
    size_bands: tuple[str, ...]

    @classmethod
    def load(cls, path: Path = TAXONOMY_FILE) -> Taxonomy:
        try:
            raw = tomllib.loads(path.read_text(encoding="utf-8"))
            sectors = _strings(raw.get("sectors"), "sectors")
            bands = _strings(raw.get("size_bands"), "size_bands")
        except (OSError, tomllib.TOMLDecodeError) as exc:
            raise ConfigError(f"taxonomy file {path.name} is unreadable: {exc!r}") from exc
        try:
            ranges = [_band_range(b) for b in bands]
        except ValueError as exc:
            raise ConfigError("taxonomy: size_bands must look like '11-50' or '10001+'") from exc
        lows = [low for low, _ in ranges]
        if lows != sorted(set(lows)) or any(high is None for _, high in ranges[:-1]):
            raise ConfigError("taxonomy: size_bands must be in ascending order")
        return cls(sectors, bands)

    def check_sector(self, sector: str) -> str:
        """The sector if it is one of the options; else a SearchError (never echoes the input)."""
        if sector not in self.sectors:
            raise SearchError(MSG_BAD_SECTOR, "invalid")
        return sector

    def check_sizes(self, sizes: list[str]) -> str:
        """The bands in canonical order joined by ', '; SearchError if empty or any is unknown."""
        if not sizes or any(s not in self.size_bands for s in sizes):
            raise SearchError(MSG_BAD_SIZE, "invalid")
        chosen = set(sizes)
        return ", ".join(b for b in self.size_bands if b in chosen)
