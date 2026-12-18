"""The numbers of the Metriche page: how the work on the companies goes over time."""

from __future__ import annotations

from typing import Any

from app.db.queries import BANDS, Queries

OUTCOMES = ("contacted", "replied", "client")


class MetricsView:
    def __init__(self, queries: Queries) -> None:
        self._queries = queries

    def summary(self) -> dict[str, Any]:
        """Everything the page shows, from one place.

        `funnel`: companies contacted now by their latest outcome (replied includes clients in
        `replied_or_client`); `weeks`: events recorded each week; `feedback`: the user's verdict
        against the band the Evaluator gave; `costs`: totals so far.
        """
        by_outcome = self._queries.contacted_by_outcome()
        contacted = sum(by_outcome.values())
        answered = by_outcome.get("replied", 0) + by_outcome.get("client", 0)
        return {
            "statuses": self._queries.status_counts(),
            "funnel": {
                "contacted": contacted,
                "replied": by_outcome.get("replied", 0),
                "client": by_outcome.get("client", 0),
                "replied_or_client": answered,
                "reply_rate": round(answered / contacted, 3) if contacted else None,
            },
            "weeks": self._weeks(),
            "feedback": self._queries.feedback_by_band(),
            "bands": list(BANDS),
            "costs": self._queries.cost_totals(),
        }

    def _weeks(self) -> list[dict[str, Any]]:
        weeks: dict[str, dict[str, Any]] = {}
        for row in self._queries.outcome_events_by_week():
            week = weeks.setdefault(
                row["week"], {"week": row["week"], **dict.fromkeys(OUTCOMES, 0)}
            )
            if row["outcome"] in OUTCOMES:
                week[row["outcome"]] = row["n"]
        return [weeks[key] for key in sorted(weeks)]
