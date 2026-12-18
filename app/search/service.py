"""Search service: create a search, find the hub zones, save the zones the user chooses.

The AI proposes, the user confirms (contract constraint 11): zones are saved as 'proposed' and
become 'selected' only through `select`, called by the user. Searching the companies of the
selected zones is phase 3.
"""

from __future__ import annotations

import threading
from typing import Any

from app.agents.hubs import HubsAgent
from app.common.errors import MSG_NO_AGENT, SearchError
from app.db.manager import DatabaseManager
from app.db.queries import Queries
from app.manual.service import ManualService

MSG_NOT_FOUND = "Ricerca non trovata."
MSG_ALREADY_FOUND = "Le zone di questa ricerca sono già state cercate."
MSG_NO_ZONES = "Non ho trovato zone: riprova o cambia settore e taglia."
MSG_BAD_CHOICE = "Scelta non valida: scegli almeno una zona tra quelle proposte."
MSG_RUNNING = "La ricerca delle zone è ancora in corso."
MSG_FAILED = "Questa ricerca è fallita: avviane una nuova."
MSG_BAD_ZONES = "Le zone trovate dall'agente non sono valide. Riprova con una nuova ricerca."
MSG_NOT_CHOOSABLE = "Le zone di questa ricerca non si possono scegliere in questo momento."


class SearchService:
    def __init__(
        self,
        manual: ManualService,
        hubs: HubsAgent | None,
        db: DatabaseManager,
        queries: Queries,
    ) -> None:
        self._manual = manual
        self._hubs = hubs
        self._db = db
        self._queries = queries
        self._lock = threading.RLock()

    def start(self, sector: str, size: str) -> int:
        """Create a search. ManualIncomplete (incomplete Manual) propagates: nothing is created."""
        with self._lock:
            search_id = self._manual.start_search(sector, size)
            self._db.set_search_status(search_id, "created", "zones")
            return search_id

    def find_zones(self, search_id: int) -> dict[str, Any]:
        """Ask the Hubs agent for the zones and save them as proposed. One time per search.

        The lock is not held during the (slow) call: the status 'running' stops a second find.
        Whatever goes wrong after 'running' leaves the search 'failed', never stuck.
        """
        with self._lock:
            search = self._require(search_id)
            if self._hubs is None:
                raise SearchError(MSG_NO_AGENT, "unavailable")
            self._require_state(search, "find")
            manual = self._manual.get_version(search["manual_version"])
            self._db.set_search_status(search_id, "running", "finding_zones")
        try:
            result = self._hubs.find_zones(manual, search["sector"], search["size"], search_id)
            if result.zones:
                with self._lock:
                    self._db.save_proposed_zones(search_id, result.zones)
        except ValueError as exc:
            self._db.set_search_status(search_id, "failed", "zones_failed")
            raise SearchError(MSG_BAD_ZONES, "upstream") from exc
        except BaseException:
            # The cost of a failed call is already recorded by the Gateway.
            self._db.set_search_status(search_id, "failed", "zones_failed")
            raise
        with self._lock:
            if not result.zones:
                self._db.set_search_status(search_id, "failed", "no_zones")
                raise SearchError(MSG_NO_ZONES)
            self._db.set_search_status(search_id, "created", "zones_proposed")
            return self.zones(search_id)

    def recover_interrupted(self) -> int:
        """At startup: searches left 'running' by a stopped program become failed. Returns count."""
        with self._lock:
            return self._db.fail_running_searches()

    def zones(self, search_id: int) -> dict[str, Any]:
        """The search, its zones with status and sources, and what it cost so far."""
        search = self._require(search_id)
        return {
            "search": {
                key: search[key]
                for key in ("id", "sector", "size", "status", "phase", "manual_version")
            },
            "zones": self._queries.search_zones(search_id),
            "cost": self._queries.search_cost(search_id),
        }

    def select(self, search_id: int, zone_ids: list[int]) -> dict[str, Any]:
        """Save the zones chosen by the user. Only the proposed zones of this search can be."""
        with self._lock:
            search = self._require(search_id)
            self._require_state(search, "select")
            try:
                self._db.select_zones(search_id, zone_ids)
            except ValueError as exc:
                raise SearchError(MSG_BAD_CHOICE, "bad_choice") from exc
            self._db.set_search_status(search_id, "created", "zones_selected")
            return self.zones(search_id)

    def _require(self, search_id: int) -> dict[str, Any]:
        search = self._queries.search(search_id)
        if search is None:
            raise SearchError(MSG_NOT_FOUND, "not_found")
        return search

    def _require_state(self, search: dict[str, Any], action: str) -> None:
        """Refuse (conflict) when the search is not in the state the action needs."""
        if search["status"] == "running":
            raise SearchError(MSG_RUNNING, "conflict")
        if search["status"] == "failed":
            raise SearchError(MSG_FAILED, "conflict")
        if action == "find":
            if search["status"] != "created" or self._queries.search_zones(search["id"]):
                raise SearchError(MSG_ALREADY_FOUND, "conflict")
        elif search["status"] != "created":
            raise SearchError(MSG_NOT_CHOOSABLE, "conflict")
