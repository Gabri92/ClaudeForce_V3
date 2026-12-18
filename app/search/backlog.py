"""Evaluation of the companies already saved: start, stop and state, for the Aziende page."""

from __future__ import annotations

from typing import Any

from app.common.errors import MSG_NO_AGENT, SearchError
from app.db.queries import Queries
from app.jobs.runner import SearchRunner

MSG_COMMAND_FAILED = "Non sono riuscito a eseguire il comando. Riprova."


class BacklogService:
    def __init__(self, queries: Queries, runner: SearchRunner | None) -> None:
        self._queries = queries
        self._runner = runner

    def start(self) -> dict[str, Any]:
        return self._command("begin_backlog")

    def stop(self) -> dict[str, Any]:
        return self._command("stop_backlog")

    def status(self) -> dict[str, Any]:
        """Whether it runs, what it did so far, and how many companies still wait."""
        state: dict[str, Any] = (
            self._runner.backlog_status()
            if self._runner is not None
            else {"running": False, "done": 0, "failed": 0}
        )
        state["left"] = self._queries.company_view_counts()["to_evaluate"]
        state["available"] = self._runner is not None
        return state

    def _command(self, name: str) -> dict[str, Any]:
        if self._runner is None:
            raise SearchError(MSG_NO_AGENT, "unavailable")
        try:
            getattr(self._runner, name)()
        except SearchError:
            raise
        except Exception as exc:  # never echo the text of an unexpected error
            raise SearchError(MSG_COMMAND_FAILED, "upstream") from exc
        return self.status()
