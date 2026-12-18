"""The list of sites that are never read (reference/blocked_sites.toml)."""

from __future__ import annotations

import tomllib
from dataclasses import dataclass
from pathlib import Path

from app.common.errors import ConfigError


@dataclass(frozen=True)
class BlockGroup:
    name: str
    reason: str
    domains: tuple[str, ...]
    labels: tuple[str, ...]


class BlockedSites:
    def __init__(self, groups: list[BlockGroup]) -> None:
        self._groups = groups

    @classmethod
    def load(cls, path: Path) -> BlockedSites:
        try:
            raw = tomllib.loads(path.read_text(encoding="utf-8"))
            groups = [
                BlockGroup(
                    g["name"],
                    g["reason"],
                    tuple(d.lower() for d in g["domains"]),
                    tuple(label.lower() for label in g["labels"]),
                )
                for g in raw["group"]
            ]
        except (OSError, KeyError, tomllib.TOMLDecodeError) as exc:
            raise ConfigError(f"blocked sites list {path.name} is unreadable: {exc!r}") from exc
        return cls(groups)

    def reason_for(self, host: str) -> str | None:
        """Why this host is blocked, or None if it may be read."""
        host = host.lower().rstrip(".")
        labels = host.split(".")[:-1]
        for group in self._groups:
            if any(host == d or host.endswith("." + d) for d in group.domains):
                return group.reason
            if any(label in group.labels for label in labels):
                return group.reason
        return None
