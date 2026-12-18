"""Calibration of the criteria weights from the user's feedback (a proposal, never automatic).

For each criterion: the mean value the Evaluator gave to the companies the user marked "fit"
minus the mean for "not_fit". A criterion that tells them apart gets more weight, one that does
not gets less; the weights move only part of the way (`calibration.step`) and keep their total.
The result is a `weights` proposal: it becomes real only when the user confirms it (contract
constraint 11). There is no LLM call here.
"""

from __future__ import annotations

from typing import Any

from app.common.errors import SearchError
from app.common.settings import Settings
from app.db.queries import Queries
from app.manual.service import ManualService

MSG_NO_MANUAL = "Il Manuale non esiste ancora: crealo prima."
MSG_NO_WEIGHTS = "Il Manuale non ha pesi dei criteri da calibrare."
MSG_PENDING = "C'è già una proposta di pesi in attesa: confermala o rifiutala dalla pagina Manuale."
WEIGHTS_TYPE = "weights"


def _mean(values: list[float]) -> float:
    return sum(values) / len(values)


def calibrate(
    weights: dict[str, int], samples: list[dict[str, Any]], step: float
) -> tuple[dict[str, int], list[dict[str, Any]]]:
    """New weights (same total) and the evidence: per criterion the two means.

    Criteria without a value in both groups keep their weight; the rest share what is left.
    """
    evidence: list[dict[str, Any]] = []
    gap: dict[str, float] = {}
    for name in sorted(weights):
        fit = [
            s["criteria"][name] for s in samples if s["verdict"] == "fit" and name in s["criteria"]
        ]
        no = [
            s["criteria"][name]
            for s in samples
            if s["verdict"] == "not_fit" and name in s["criteria"]
        ]
        if fit and no:
            gap[name] = max(0.0, _mean(fit) - _mean(no))
            evidence.append({"criterion": name, "fit_mean": _mean(fit), "not_fit_mean": _mean(no)})
    total_gap = sum(gap.values())
    if total_gap <= 0:
        return dict(weights), evidence
    pool = sum(weights[name] for name in gap)
    target = {
        name: (1 - step) * weights[name] + step * pool * gap[name] / total_gap for name in gap
    }
    floors = {name: int(value) for name, value in target.items()}
    left = pool - sum(floors.values())
    by_fraction = sorted(target, key=lambda n: (-(target[n] - floors[n]), n))
    for name in by_fraction[:left]:
        floors[name] += 1
    return {**weights, **floors}, evidence


class WeightsCalibrator:
    def __init__(self, queries: Queries, manual: ManualService, settings: Settings) -> None:
        self._queries = queries
        self._manual = manual
        self._settings = settings

    def propose(self) -> dict[str, Any]:
        """Make a `weights` proposal if the feedback is enough and would change the weights."""
        manual = self._manual.current()
        if manual is None:
            raise SearchError(MSG_NO_MANUAL, "conflict")
        criteria = manual.sections.get("criteria")
        weights = criteria.fields.get("weights") if criteria else None
        if not isinstance(weights, dict) or not weights:
            raise SearchError(MSG_NO_WEIGHTS, "conflict")
        if any(p["type"] == WEIGHTS_TYPE for p in self._manual.pending_proposals()):
            raise SearchError(MSG_PENDING, "conflict")
        samples = self._queries.calibration_samples()
        counts = {
            verdict: sum(1 for s in samples if s["verdict"] == verdict)
            for verdict in ("fit", "not_fit")
        }
        needed = self._settings.calibration.min_per_verdict
        result: dict[str, Any] = {
            "proposed": False,
            "counts": counts,
            "needed": needed,
            "current": weights,
        }
        if min(counts.values()) < needed:
            return {**result, "reason": "not_enough"}
        new, evidence = calibrate(weights, samples, self._settings.calibration.step)
        result["evidence"] = evidence
        if new == weights:
            return {**result, "reason": "no_change"}
        server = self._settings.server
        payload = {"weights": new, "source_ref": f"http://{server.host}:{server.port}/aziende.html"}
        proposal_id = self._manual.propose(WEIGHTS_TYPE, payload)
        return {**result, "proposed": True, "proposal_id": proposal_id, "weights": new}
