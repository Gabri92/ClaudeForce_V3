"""Company routes: the lists and the card of the Aziende page (no logic here)."""

from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, Depends, Query
from pydantic import Field

from app.api.deps import Services, get_services
from app.common.models import Outcome, Strict, Verdict
from app.companies.actions import CompanyActions
from app.companies.view import CompanyViews
from app.search.backlog import BacklogService

router = APIRouter(prefix="/api")
ServicesDep = Annotated[Services, Depends(get_services)]
VIEW_CHARS = 30
NOTE_CHARS = 500


class ContactIn(Strict):
    outcome: Outcome
    note: str = Field(default="", max_length=NOTE_CHARS)


class FeedbackIn(Strict):
    verdict: Verdict
    reason: str = Field(default="", max_length=NOTE_CHARS)


class ReasonIn(Strict):
    reason: str = Field(default="", max_length=NOTE_CHARS)


@router.get("/companies/evaluation")
def evaluation_status(services: ServicesDep) -> dict[str, Any]:
    return BacklogService(services.queries, services.runner).status()


@router.post("/companies/evaluation")
def start_evaluation(services: ServicesDep) -> dict[str, Any]:
    return BacklogService(services.queries, services.runner).start()


@router.post("/companies/evaluation/stop")
def stop_evaluation(services: ServicesDep) -> dict[str, Any]:
    return BacklogService(services.queries, services.runner).stop()


@router.get("/companies")
def list_companies(
    services: ServicesDep, view: Annotated[str, Query(max_length=VIEW_CHARS)] = "high"
) -> dict[str, Any]:
    return CompanyViews(services.queries).listing(view)


@router.get("/companies/{company_id}")
def company_card(company_id: int, services: ServicesDep) -> dict[str, Any]:
    return CompanyViews(services.queries).detail(company_id)


def _done(company_id: int, services: Services) -> dict[str, Any]:
    """After an action: the updated card (and the counts of the lists)."""
    views = CompanyViews(services.queries)
    return {**views.detail(company_id), "counts": services.queries.company_view_counts()}


@router.post("/companies/{company_id}/contact")
def contact(company_id: int, body: ContactIn, services: ServicesDep) -> dict[str, Any]:
    CompanyActions(services.db).contact(company_id, body.outcome, body.note)
    return _done(company_id, services)


@router.post("/companies/{company_id}/contact/undo")
def undo_contact(company_id: int, services: ServicesDep) -> dict[str, Any]:
    CompanyActions(services.db).undo_contact(company_id)
    return _done(company_id, services)


@router.post("/companies/{company_id}/archive")
def archive(company_id: int, services: ServicesDep) -> dict[str, Any]:
    CompanyActions(services.db).archive(company_id)
    return _done(company_id, services)


@router.post("/companies/{company_id}/restore")
def restore(company_id: int, services: ServicesDep) -> dict[str, Any]:
    CompanyActions(services.db).restore(company_id)
    return _done(company_id, services)


@router.post("/companies/{company_id}/exclude")
def exclude(company_id: int, body: ReasonIn, services: ServicesDep) -> dict[str, Any]:
    CompanyActions(services.db).exclude(company_id, body.reason)
    return _done(company_id, services)


@router.post("/companies/{company_id}/feedback")
def feedback(company_id: int, body: FeedbackIn, services: ServicesDep) -> dict[str, Any]:
    CompanyActions(services.db).feedback(company_id, body.verdict, body.reason)
    return _done(company_id, services)
