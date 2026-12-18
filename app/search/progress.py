"""Run control and progress of the company search: what the "Ricerca" page shows and does.

The routes only call this service (STRUTTURA.md, rule 6). The progress is read-only and cheap
(a few queries), so the page can poll it every few seconds. The `can` flags are computed here
so that the page has no logic of its own.
"""

from __future__ import annotations

from typing import Any

from app.common.errors import MSG_NO_AGENT, SearchError
from app.db.queries import Queries
from app.jobs.runner import PHASE, RESUMABLE, SearchRunner

MSG_NOT_FOUND = "Ricerca non trovata."
MSG_COMMAND_FAILED = "Non sono riuscito a eseguire il comando. Riprova."
COUNTED = ("new", "to_evaluate", "contact_missing")


class ProgressService:
    def __init__(self, queries: Queries, runner: SearchRunner | None) -> None:
        self._queries = queries
        self._runner = runner

    def run(self, search_id: int) -> dict[str, Any]:
        return self._command(search_id, "begin")

    def resume(self, search_id: int) -> dict[str, Any]:
        return self._command(search_id, "resume")

    def pause(self, search_id: int) -> dict[str, Any]:
        return self._command(search_id, "pause")

    def cancel(self, search_id: int) -> dict[str, Any]:
        return self._command(search_id, "cancel")

    def progress(self, search_id: int) -> dict[str, Any]:
        search = self._queries.search(search_id)
        if search is None:
            raise SearchError(MSG_NOT_FOUND, "not_found")
        data = self._queries.search_progress(search_id)
        counts = {"found": data["found"]}
        counts.update({k: data["counts"].get(k, 0) for k in COUNTED})
        counts["evaluated"] = data["evaluated"]
        return {
            "search": {
                key: search[key]
                for key in ("id", "sector", "size", "status", "phase", "manual_version")
            },
            "zones": data["zones"],
            "counts": counts,
            "skipped_sites": data["skipped_sites"],
            "cost": self._queries.search_cost(search_id),
            "can": self._can(search["status"], search["phase"]),
        }

    def _command(self, search_id: int, name: str) -> dict[str, Any]:
        if self._runner is None:
            raise SearchError(MSG_NO_AGENT, "unavailable")
        try:
            getattr(self._runner, name)(search_id)
        except SearchError:
            raise
        except Exception as exc:  # never echo the text of an unexpected error
            raise SearchError(MSG_COMMAND_FAILED, "upstream") from exc
        return self.progress(search_id)

    def _can(self, status: str, phase: str) -> dict[str, bool]:
        if self._runner is None:
            return {"run": False, "pause": False, "resume": False, "cancel": False}
        running = status == "running" and phase == PHASE
        return {
            "run": status == "created" and phase == "zones_selected",
            "pause": running,
            "resume": (status, phase) in RESUMABLE,
            "cancel": running or status == "paused",
        }
