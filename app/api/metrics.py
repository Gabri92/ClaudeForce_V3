"""Metrics route: the numbers of the Metriche page (read only)."""

from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, Depends

from app.api.deps import Services, get_services
from app.companies.metrics import MetricsView
from app.manual.calibration import WeightsCalibrator

router = APIRouter(prefix="/api")
ServicesDep = Annotated[Services, Depends(get_services)]


@router.get("/metrics")
def metrics(services: ServicesDep) -> dict[str, Any]:
    return MetricsView(services.queries).summary()


@router.post("/metrics/calibration")
def calibrate_weights(services: ServicesDep) -> dict[str, Any]:
    """Propose new criteria weights from the feedback; the user confirms it in the Manuale page."""
    return WeightsCalibrator(services.queries, services.manual, services.settings).propose()
