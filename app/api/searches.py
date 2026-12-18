"""Search routes: create a search, find the hub zones, save the choice, run and follow the search.

The routes only call the search service: no logic lives here (STRUTTURA.md, rule 6).
"""

from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, Depends
from pydantic import Field

from app.api.deps import Services, get_services
from app.common.models import Strict
from app.search.progress import ProgressService
from app.search.service import SearchService

router = APIRouter(prefix="/api")
ServicesDep = Annotated[Services, Depends(get_services)]
TEXT_CHARS = 200
MAX_ZONES = 50
MAX_BANDS = 16
BAND_CHARS = 20


class SearchIn(Strict):
    sector: str = Field(min_length=1, max_length=TEXT_CHARS)
    sizes: list[Annotated[str, Field(max_length=BAND_CHARS)]] = Field(
        min_length=1, max_length=MAX_BANDS
    )


class SelectionIn(Strict):
    zone_ids: list[int] = Field(min_length=1, max_length=MAX_ZONES)


def _service(services: Services) -> SearchService:
    return services.searches


@router.get("/taxonomy")
def taxonomy(services: ServicesDep) -> dict[str, list[str]]:
    options = services.get_taxonomy()
    return {"sectors": list(options.sectors), "size_bands": list(options.size_bands)}


@router.post("/searches")
def create_search(body: SearchIn, services: ServicesDep) -> dict[str, int]:
    # Only the API is limited to the options; SearchService.start stays free for internal use.
    options = services.get_taxonomy()
    sector = options.check_sector(body.sector)
    size = options.check_sizes(body.sizes)
    return {"id": _service(services).start(sector, size)}


@router.post("/searches/{search_id}/zones/find")
def find_zones(search_id: int, services: ServicesDep) -> dict[str, Any]:
    # Synchronous for now: the call to the agent with web search can take up to a minute.
    # The job runner of phase 3 will make it a background step.
    return _service(services).find_zones(search_id)


@router.get("/searches/{search_id}/zones")
def list_zones(search_id: int, services: ServicesDep) -> dict[str, Any]:
    return _service(services).zones(search_id)


@router.put("/searches/{search_id}/zones/selection")
def select_zones(search_id: int, body: SelectionIn, services: ServicesDep) -> dict[str, Any]:
    return _service(services).select(search_id, body.zone_ids)


def _progress(services: Services) -> ProgressService:
    return ProgressService(services.queries, services.runner)


@router.post("/searches/{search_id}/run")
def run_search(search_id: int, services: ServicesDep) -> dict[str, Any]:
    return _progress(services).run(search_id)


@router.post("/searches/{search_id}/pause")
def pause_search(search_id: int, services: ServicesDep) -> dict[str, Any]:
    return _progress(services).pause(search_id)


@router.post("/searches/{search_id}/cancel")
def cancel_search(search_id: int, services: ServicesDep) -> dict[str, Any]:
    return _progress(services).cancel(search_id)


@router.post("/searches/{search_id}/resume")
def resume_search(search_id: int, services: ServicesDep) -> dict[str, Any]:
    return _progress(services).resume(search_id)


@router.get("/searches/{search_id}/progress")
def search_progress(search_id: int, services: ServicesDep) -> dict[str, Any]:
    return _progress(services).progress(search_id)
