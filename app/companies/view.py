"""What the Aziende page shows: the dashboard lists and the card of a company (read only)."""

from __future__ import annotations

from typing import Any

from app.common.errors import SearchError
from app.db.queries import VIEWS, Queries

MSG_BAD_VIEW = "Elenco non valido."
MSG_NOT_FOUND = "Azienda non trovata."
HIDDEN_FIELDS = ("domain", "name_norm", "search_id", "zone_id")  # internal, not for the page


class CompanyViews:
    def __init__(self, queries: Queries) -> None:
        self._queries = queries

    def listing(self, view: str) -> dict[str, Any]:
        """One list with the counts of all of them (the tabs of the page)."""
        if view not in VIEWS:
            raise SearchError(MSG_BAD_VIEW, "invalid")
        companies, truncated = self._queries.company_view(view)
        return {
            "view": view,
            "counts": self._queries.company_view_counts(),
            "companies": companies,
            "truncated": truncated,
        }

    def detail(self, company_id: int) -> dict[str, Any]:
        company = self._queries.company_detail(company_id)
        if company is None:
            raise SearchError(MSG_NOT_FOUND, "not_found")
        return {k: v for k, v in company.items() if k not in HIDDEN_FIELDS}
