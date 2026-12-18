"""What the user does with a company: contact, archive, exclude (no logic in the routes).

Each action is one transaction of the database manager. The AI never calls these: they are
choices of the user (contract constraint 11), and nothing is deleted (constraint 6).
"""

from __future__ import annotations

from app.common.errors import SearchError
from app.common.models import Outcome, Verdict
from app.db.manager import DatabaseManager, StatusConflict

MSG_NOT_FOUND = "Azienda non trovata."
MSG_CONFLICT = "Questa azione non è possibile nello stato attuale dell'azienda."


class CompanyActions:
    def __init__(self, db: DatabaseManager) -> None:
        self._db = db

    def contact(self, company_id: int, outcome: Outcome, note: str = "") -> None:
        self._run(self._db.mark_contacted, company_id, outcome, note)

    def undo_contact(self, company_id: int) -> None:
        self._run(self._db.undo_contact, company_id)

    def archive(self, company_id: int) -> None:
        self._run(self._db.archive_company, company_id)

    def restore(self, company_id: int) -> None:
        self._run(self._db.restore_company, company_id)

    def exclude(self, company_id: int, reason: str = "") -> None:
        self._run(self._db.exclude_company, company_id, reason)

    def feedback(self, company_id: int, verdict: Verdict, reason: str = "") -> None:
        self._run(self._db.add_feedback, company_id, verdict, reason)

    @staticmethod
    def _run(action, *args) -> None:  # type: ignore[no-untyped-def]
        try:
            action(*args)
        except KeyError:
            raise SearchError(MSG_NOT_FOUND, "not_found") from None
        except StatusConflict:
            raise SearchError(MSG_CONFLICT, "conflict") from None
