"""Database manager: the only module that writes to the database.

It has no delete operations: the one exception is the cache (contract constraint 6).
One SQLite file, one connection, one lock.
"""

from __future__ import annotations

import json
import sqlite3
import threading
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

from app.common.clock import Clock, utc_now_iso
from app.common.models import (
    CompanyStatus,
    Contact,
    Evaluation,
    FoundCompany,
    Outcome,
    Verdict,
    Zone,
)
from app.common.normalize import normalize_name, site_domain
from app.common.urls import is_web_url

CONTACT_TYPES = ("email", "phone", "form", "linkedin_page")
PROCESSABLE = ("new", "to_evaluate", "contact_missing")  # contacted is never re-processed
EVALUABLE = ("to_evaluate", "contact_missing")  # archived, excluded, contacted: never evaluated
# Statuses the user can still act on (archive, exclude, contact): not archived, not excluded.
ACTIVE = ("new", "to_evaluate", "contact_missing", "contacted")
FALLBACK_STATUS = "to_evaluate"  # where an undo goes when the history has no earlier status
SEARCH_ZONE_STATUSES = ("proposed", "selected", "searching", "done", "error")


class VersionConflict(Exception):
    """The Manual changed between reading it and saving a change based on it."""


class StatusConflict(Exception):
    """The company is in a status from which the requested change is not allowed."""


@dataclass(frozen=True)
class SavedCompany:
    """Result of save_company. `visible` is True when the company is to be processed."""

    id: int
    created: bool
    visible: bool


SCHEMA_FILE = Path(__file__).with_name("schema.sql")


class DatabaseManager:
    def __init__(self, path: Path | str, clock: Clock = utc_now_iso) -> None:
        self.path = Path(path)
        self._clock = clock
        self._lock = threading.Lock()
        if str(path) != ":memory:":
            self.path.parent.mkdir(parents=True, exist_ok=True)
        self._conn = sqlite3.connect(str(path), check_same_thread=False)
        self._conn.execute("PRAGMA foreign_keys = ON")
        if str(path) != ":memory:":
            self._conn.execute("PRAGMA journal_mode = WAL")
        self._conn.executescript(SCHEMA_FILE.read_text(encoding="utf-8"))

    def close(self) -> None:
        with self._lock:
            self._conn.close()

    def _write(self, sql: str, params: Sequence[Any] = ()) -> int:
        """Run one write statement and commit. Returns the id of the new row."""
        with self._lock, self._conn:
            return self._conn.execute(sql, params).lastrowid or 0

    # --- Manual -----------------------------------------------------------------------------
    def add_manual_version(self, content: dict[str, Any], created_by: str) -> int:
        """Save the Manual as a new version (every change is a new row). Returns its number."""
        with self._lock, self._conn:
            return self._insert_version(content, created_by)

    def _insert_version(self, content: dict[str, Any], created_by: str) -> int:
        """Insert the next Manual version inside the caller's transaction."""
        row = self._conn.execute("SELECT COALESCE(MAX(version), 0) FROM manual_versions")
        version = row.fetchone()[0] + 1
        self._conn.execute(
            "INSERT INTO manual_versions (version, content, created_by, created_at) "
            "VALUES (?, ?, ?, ?)",
            (version, json.dumps({**content, "version": version}), created_by, self._clock()),
        )
        return version

    def confirm_proposal_with_version(
        self, proposal_id: int, content: dict[str, Any], created_by: str, base_version: int
    ) -> int | None:
        """Mark a pending proposal confirmed and save the new Manual version, in ONE transaction.

        Returns the new version number, or None if the proposal was already decided. Raises
        VersionConflict (nothing is saved) if the Manual moved on from `base_version`.
        """
        with self._lock, self._conn:
            cursor = self._conn.execute(
                "UPDATE proposals SET status = 'confirmed', decided_at = ? "
                "WHERE id = ? AND status = 'pending'",
                (self._clock(), proposal_id),
            )
            if cursor.rowcount != 1:
                return None
            row = self._conn.execute("SELECT COALESCE(MAX(version), 0) FROM manual_versions")
            if row.fetchone()[0] != base_version:
                raise VersionConflict(f"the Manual changed since version {base_version}")
            return self._insert_version(content, created_by)

    # --- Proposals --------------------------------------------------------------------------
    def add_proposal(self, type: str, payload: dict[str, Any]) -> int:  # noqa: A002
        """Store a pending proposal of an agent. Returns its id."""
        return self._write(
            "INSERT INTO proposals (type, payload, status, created_at) VALUES (?, ?, 'pending', ?)",
            (type, json.dumps(payload), self._clock()),
        )

    def decide_proposal(self, proposal_id: int, status: str) -> bool:
        """Confirm or reject a proposal that is still pending. False if it was decided already."""
        if status not in ("confirmed", "rejected"):
            raise ValueError(f"bad proposal decision {status!r}")
        with self._lock, self._conn:
            cursor = self._conn.execute(
                "UPDATE proposals SET status = ?, decided_at = ? "
                "WHERE id = ? AND status = 'pending'",
                (status, self._clock(), proposal_id),
            )
            return cursor.rowcount == 1

    # --- Searches ---------------------------------------------------------------------------
    def create_search(self, manual_version: int, sector: str, size: str) -> int:
        now = self._clock()
        return self._write(
            "INSERT INTO searches (manual_version, sector, size, status, created_at, updated_at) "
            "VALUES (?, ?, ?, 'created', ?, ?)",
            (manual_version, sector, size, now, now),
        )

    def set_search_status(self, search_id: int, status: str, phase: str = "") -> None:
        self._write(
            "UPDATE searches SET status = ?, phase = ?, updated_at = ? WHERE id = ?",
            (status, phase, self._clock(), search_id),
        )

    def fail_running_searches(self) -> int:
        """Mark as failed ('interrupted') the searches left finding zones by a stopped program."""
        with self._lock, self._conn:
            cursor = self._conn.execute(
                "UPDATE searches SET status = 'failed', phase = 'interrupted', updated_at = ? "
                "WHERE status = 'running' AND phase = 'finding_zones'",
                (self._clock(),),
            )
            return cursor.rowcount

    def pause_running_searches(self, phase_from: str, phase_to: str) -> int:
        """Pause the searches left running in `phase_from` by a stopped program."""
        with self._lock, self._conn:
            cursor = self._conn.execute(
                "UPDATE searches SET status = 'paused', phase = ?, updated_at = ? "
                "WHERE status = 'running' AND phase = ?",
                (phase_to, self._clock(), phase_from),
            )
            return cursor.rowcount

    # --- Zones ------------------------------------------------------------------------------
    def save_proposed_zones(self, search_id: int, zones: Sequence[Zone]) -> list[int]:
        """Save the zones proposed for a search, in ONE transaction. Returns ids in input order.

        Zones are unique by (name, country): an existing zone keeps its row and gets the new
        sources merged in. A zone without a valid source link refuses the whole batch.
        """
        prepared: list[tuple[str, str, str, list[dict[str, str]]]] = []
        for zone in zones:
            seen: set[str] = set()
            sources: list[dict[str, str]] = []
            for link in zone.sources:
                if is_web_url(link.url) and link.url not in seen:
                    seen.add(link.url)
                    sources.append({"url": link.url, "title": link.title})
            if not sources:
                raise ValueError(f"zone without a valid source link: {zone.name}")
            if not zone.name.strip() or not zone.country.strip():
                raise ValueError("zone without a name or a country")
            prepared.append((zone.name.strip(), zone.country.strip().upper(), zone.reason, sources))
        with self._lock, self._conn:
            self._require_search(search_id)
            existing = {
                (r[1].strip().casefold(), r[2]): r
                for r in self._conn.execute("SELECT id, name, country, reason, sources FROM zones")
            }
            ids: list[int] = []
            for name, country, reason, sources in prepared:
                key = (name.casefold(), country)
                row = existing.get(key)
                if row is None:
                    zone_id = (
                        self._conn.execute(
                            "INSERT INTO zones (name, country, reason, sources, created_at) "
                            "VALUES (?, ?, ?, ?, ?)",
                            (name, country, reason, json.dumps(sources), self._clock()),
                        ).lastrowid
                        or 0
                    )
                    existing[key] = (zone_id, name, country, reason, json.dumps(sources))
                else:
                    zone_id = row[0]
                    merged = json.loads(row[4])
                    known = {s["url"] for s in merged}
                    merged += [s for s in sources if s["url"] not in known]
                    new_reason = row[3] or reason
                    self._conn.execute(
                        "UPDATE zones SET sources = ?, reason = ? WHERE id = ?",
                        (json.dumps(merged), new_reason, zone_id),
                    )
                    existing[key] = (zone_id, row[1], row[2], new_reason, json.dumps(merged))
                self._conn.execute(
                    "INSERT OR IGNORE INTO search_zones (search_id, zone_id, status) "
                    "VALUES (?, ?, 'proposed')",
                    (search_id, zone_id),
                )
                ids.append(zone_id)
            return ids

    def select_zones(self, search_id: int, zone_ids: Sequence[int]) -> None:
        """Choose the zones to search: the given ones become 'selected', the others 'proposed'.

        Zones already searching, done or in error are never touched.
        """
        chosen = set(zone_ids)
        if not chosen:
            raise ValueError("no zone selected")
        with self._lock, self._conn:
            self._require_search(search_id)
            rows = self._conn.execute(
                "SELECT zone_id, status FROM search_zones WHERE search_id = ?", (search_id,)
            ).fetchall()
            status_of = {r[0]: r[1] for r in rows}
            for zone_id in chosen:
                if zone_id not in status_of:
                    raise ValueError(f"zone {zone_id} is not part of search {search_id}")
                if status_of[zone_id] not in ("proposed", "selected"):
                    raise ValueError(f"zone {zone_id} is already {status_of[zone_id]}")
            for zone_id, status in status_of.items():
                if status in ("proposed", "selected"):
                    new = "selected" if zone_id in chosen else "proposed"
                    self._conn.execute(
                        "UPDATE search_zones SET status = ? WHERE search_id = ? AND zone_id = ?",
                        (new, search_id, zone_id),
                    )

    def _require_search(self, search_id: int) -> None:
        row = self._conn.execute("SELECT 1 FROM searches WHERE id = ?", (search_id,)).fetchone()
        if row is None:
            raise KeyError(f"unknown search {search_id}")

    def set_search_zone_status(self, search_id: int, zone_id: int, status: str) -> None:
        if status not in SEARCH_ZONE_STATUSES:
            raise ValueError(f"bad search zone status {status!r}")
        with self._lock, self._conn:
            cursor = self._conn.execute(
                "UPDATE search_zones SET status = ? WHERE search_id = ? AND zone_id = ?",
                (status, search_id, zone_id),
            )
            if cursor.rowcount != 1:
                raise KeyError(f"zone {zone_id} is not part of search {search_id}")

    # --- Companies --------------------------------------------------------------------------
    def save_company(self, company: FoundCompany, search_id: int, zone_id: int) -> SavedCompany:
        """Save a found company with deduplication, in ONE transaction.

        Match by site domain first, then by (normalized name, country) when one of the two has
        no domain. A match keeps its row, status, search and zone: the source link is merged and
        only empty website/city are filled. Excluded domains create nothing; archived or excluded
        companies are not new (`visible=False`), nor are contacted ones.
        The excluded-domain result has id 0: that id must never be passed on to other calls.
        A company without a valid source link is refused.
        """
        with self._lock, self._conn:
            return self._save_company_tx(company, search_id, zone_id)

    def save_companies(
        self, companies: Sequence[FoundCompany], search_id: int, zone_id: int
    ) -> list[SavedCompany]:
        """Save a whole answer in ONE transaction (all or nothing).

        A company refused by validation (ValueError) is skipped and the batch goes on; any
        other error rolls the whole batch back. Returns the result of the saved ones.
        """
        saved: list[SavedCompany] = []
        with self._lock, self._conn:
            for company in companies:
                try:
                    saved.append(self._save_company_tx(company, search_id, zone_id))
                except ValueError:
                    continue  # refused before any write: the batch is intact
        return saved

    def _save_company_tx(self, company: FoundCompany, search_id: int, zone_id: int) -> SavedCompany:
        """The body of save_company, inside the caller's transaction and lock."""
        if not is_web_url(company.source_url):
            raise ValueError("company without a valid source link")
        name = company.name.strip()
        website = company.website.strip()
        city = company.city.strip()
        country = company.country.strip().upper()
        domain = site_domain(website)
        name_norm = normalize_name(name)
        if not name_norm:
            raise ValueError("company without a name")
        if (
            domain
            and self._conn.execute(
                "SELECT 1 FROM exclusions WHERE domain = ?", (domain,)
            ).fetchone()
        ):
            return SavedCompany(id=0, created=False, visible=False)
        row = None
        if domain:
            row = self._conn.execute(
                "SELECT id, status, website, city, domain FROM companies WHERE domain = ?",
                (domain,),
            ).fetchone()
        if row is None:
            sql = (
                "SELECT id, status, website, city, domain FROM companies "
                "WHERE name_norm = ? AND country = ?"
            )
            if domain:
                sql += " AND domain = ''"
            row = self._conn.execute(sql + " ORDER BY id LIMIT 1", (name_norm, country)).fetchone()
        if row is None:
            self._require_search(search_id)
            linked = self._conn.execute(
                "SELECT 1 FROM search_zones WHERE search_id = ? AND zone_id = ?",
                (search_id, zone_id),
            ).fetchone()
            if linked is None:
                raise ValueError(f"zone {zone_id} is not part of search {search_id}")
            company_id = (
                self._conn.execute(
                    "INSERT INTO companies (domain, name_norm, name, website, city, country, "
                    "status, search_id, zone_id, created_at) "
                    "VALUES (?, ?, ?, ?, ?, ?, 'new', ?, ?, ?)",
                    (domain, name_norm, name, website, city, country, search_id, zone_id,
                     self._clock()),
                ).lastrowid
                or 0
            )  # fmt: skip
            created, visible = True, True
        else:
            company_id, status = row[0], row[1]
            if domain and not row[4]:
                self._conn.execute(
                    "UPDATE companies SET domain = ? WHERE id = ?", (domain, company_id)
                )
            if website and not row[2]:
                self._conn.execute(
                    "UPDATE companies SET website = ? WHERE id = ?", (website, company_id)
                )
                if status == "contact_missing":  # it was never read: now it can be
                    # The same source URL in a new search adds no company_sources row (primary
                    # key), so the company is also re-owned by this search and zone: the runner
                    # then finds it among the 'new' companies to read.
                    self._conn.execute(
                        "UPDATE companies SET status = 'new' WHERE id = ?", (company_id,)
                    )
                    if self._conn.execute(
                        "SELECT 1 FROM search_zones WHERE search_id = ? AND zone_id = ?",
                        (search_id, zone_id),
                    ).fetchone():
                        self._conn.execute(
                            "UPDATE companies SET search_id = ?, zone_id = ? WHERE id = ?",
                            (search_id, zone_id, company_id),
                        )
                    self._conn.execute(
                        "INSERT INTO status_history "
                        "(company_id, from_status, to_status, outcome, note, at) "
                        "VALUES (?, 'contact_missing', 'new', NULL, 'website found', ?)",
                        (company_id, self._clock()),
                    )
            if city and not row[3]:
                self._conn.execute("UPDATE companies SET city = ? WHERE id = ?", (city, company_id))
            created = False
            visible = status in PROCESSABLE
        self._conn.execute(
            "INSERT OR IGNORE INTO company_sources (company_id, url, search_id, zone_id) "
            "VALUES (?, ?, ?, ?)",
            (company_id, company.source_url, search_id, zone_id),
        )
        return SavedCompany(id=company_id, created=created, visible=visible)

    @staticmethod
    def _contact_value(contact: Contact) -> str:
        value = contact.value.strip()
        return value.lower() if contact.type == "email" else value

    def add_contacts(self, company_id: int, contacts: Sequence[Contact]) -> int:
        """Save public contacts of a company (idempotent). Returns how many were new.

        Only structural checks here; the GDPR filter is done before, in app/companies.
        """
        for contact in contacts:
            if contact.type not in CONTACT_TYPES:
                raise ValueError(f"bad contact type {contact.type!r}")
            if not contact.value.strip():
                raise ValueError("contact without a value")
            if not is_web_url(contact.page):
                raise ValueError("contact without a valid page link")
        with self._lock, self._conn:
            if not self._conn.execute(
                "SELECT 1 FROM companies WHERE id = ?", (company_id,)
            ).fetchone():
                raise KeyError(f"unknown company {company_id}")
            inserted = 0
            for contact in contacts:
                cursor = self._conn.execute(
                    "INSERT OR IGNORE INTO contacts (company_id, type, value, page, created_at) "
                    "VALUES (?, ?, ?, ?, ?)",
                    (
                        company_id,
                        contact.type,
                        self._contact_value(contact),
                        contact.page,
                        self._clock(),
                    ),
                )
                inserted += cursor.rowcount
            return inserted

    def set_company_status(
        self,
        company_id: int,
        status: CompanyStatus,
        outcome: str | None = None,
        note: str = "",
        only_from: Sequence[str] | None = None,
    ) -> bool:
        """Change a company status and record it in status_history, in one transaction.

        With `only_from` the change is made only if the current status is one of those (the
        runner uses it so that it never overwrites a choice of the user); returns False when not.
        """
        with self._lock, self._conn:
            current = self._status_of(company_id)
            if only_from is not None and current not in only_from:
                return False
            self._move(company_id, current, status.value, outcome, note)
            return True

    def _status_of(self, company_id: int) -> str:
        row = self._conn.execute(
            "SELECT status FROM companies WHERE id = ?", (company_id,)
        ).fetchone()
        if row is None:
            raise KeyError(f"unknown company {company_id}")
        return str(row[0])

    def _move(
        self, company_id: int, current: str, status: str, outcome: str | None, note: str
    ) -> None:
        """Set the status and add its status_history row, inside the caller's transaction."""
        self._conn.execute("UPDATE companies SET status = ? WHERE id = ?", (status, company_id))
        self._conn.execute(
            "INSERT INTO status_history (company_id, from_status, to_status, outcome, note, at)"
            " VALUES (?, ?, ?, ?, ?, ?)",
            (company_id, current, status, outcome, note, self._clock()),
        )

    def _status_before(self, company_id: int, status: str) -> str:
        """The status the company had before it last entered `status` (never `status` itself)."""
        row = self._conn.execute(
            "SELECT from_status FROM status_history WHERE company_id = ? AND to_status = ? "
            "AND from_status IS NOT NULL AND from_status != ? ORDER BY id DESC LIMIT 1",
            (company_id, status, status),
        ).fetchone()
        return str(row[0]) if row else FALLBACK_STATUS

    def mark_contacted(self, company_id: int, outcome: Outcome, note: str = "") -> None:
        """The user contacted the company, or records its reply or that it became a client.

        Allowed from any active status; the outcome of a contacted company can move on
        (contacted, replied, client), each change a status_history row. StatusConflict if the
        company is archived or excluded, or already has this outcome.
        """
        with self._lock, self._conn:
            current = self._status_of(company_id)
            if current not in ACTIVE:
                raise StatusConflict(current)
            if current == "contacted" and self._latest_outcome(company_id) == outcome.value:
                raise StatusConflict(current)
            self._move(company_id, current, "contacted", outcome.value, note)

    def _latest_outcome(self, company_id: int) -> str | None:
        row = self._conn.execute(
            "SELECT outcome FROM status_history WHERE company_id = ? AND to_status = 'contacted' "
            "AND outcome IS NOT NULL ORDER BY id DESC LIMIT 1",
            (company_id,),
        ).fetchone()
        return str(row[0]) if row else None

    def undo_contact(self, company_id: int) -> str:
        """Bring a contacted company back to the status it had before the first contact.

        Returns that status. StatusConflict if the company is not contacted.
        """
        with self._lock, self._conn:
            current = self._status_of(company_id)
            if current != "contacted":
                raise StatusConflict(current)
            back = self._first_contact_origin(company_id)
            self._move(company_id, current, back, None, "contact undone")
            return back

    def _first_contact_origin(self, company_id: int) -> str:
        """The status before the latest contact began (a restore from the archive is no origin)."""
        row = self._conn.execute(
            "SELECT from_status FROM status_history WHERE company_id = ? "
            "AND to_status = 'contacted' AND from_status IS NOT NULL "
            "AND from_status NOT IN ('contacted', 'archived') ORDER BY id DESC LIMIT 1",
            (company_id,),
        ).fetchone()
        return str(row[0]) if row else FALLBACK_STATUS

    def archive_company(self, company_id: int, note: str = "") -> None:
        """Hide a company in the archived list (reversible). StatusConflict if not active."""
        with self._lock, self._conn:
            current = self._status_of(company_id)
            if current not in ACTIVE:
                raise StatusConflict(current)
            self._move(company_id, current, "archived", None, note)

    def restore_company(self, company_id: int) -> str:
        """Bring an archived company back to the status it had. Excluded ones stay excluded.

        Returns the new status. StatusConflict if the company is not archived.
        """
        with self._lock, self._conn:
            current = self._status_of(company_id)
            if current != "archived":
                raise StatusConflict(current)
            back = self._status_before(company_id, "archived")
            self._move(company_id, current, back, None, "restored")
            return back

    def exclude_company(self, company_id: int, reason: str = "") -> None:
        """Exclude a company for ever: its site domain goes in `exclusions`, in one transaction.

        An excluded company is never read or evaluated again and does not come back as new.
        A company without a known domain is excluded by status only. Not reversible here
        (exclusions are never deleted). StatusConflict if already excluded.
        """
        with self._lock, self._conn:
            current = self._status_of(company_id)
            if current == "excluded":
                raise StatusConflict(current)
            domain = self._conn.execute(
                "SELECT domain FROM companies WHERE id = ?", (company_id,)
            ).fetchone()[0]
            if domain:
                self._conn.execute(
                    "INSERT OR IGNORE INTO exclusions (domain, reason, at) VALUES (?, ?, ?)",
                    (domain, reason, self._clock()),
                )
            self._move(company_id, current, "excluded", None, reason)

    def add_feedback(self, company_id: int, verdict: Verdict, reason: str = "") -> int:
        """Save the user's judgement of a company (fit / not fit, with a reason) as a new row.

        Feedback is history: a new one never replaces an older one. Allowed in every status.
        Returns its id; KeyError if the company does not exist.
        """
        with self._lock, self._conn:
            self._status_of(company_id)
            return (
                self._conn.execute(
                    "INSERT INTO feedback (company_id, verdict, reason, at) VALUES (?, ?, ?, ?)",
                    (company_id, verdict.value, reason.strip(), self._clock()),
                ).lastrowid
                or 0
            )

    def add_evaluation(self, company_id: int, search_id: int, evaluation: Evaluation) -> bool:
        """Save the evaluation of a company as a new row (history). Returns False, saving
        nothing, if the company is no longer to be evaluated (archived, excluded, contacted)."""
        with self._lock, self._conn:
            row = self._conn.execute(
                "SELECT status FROM companies WHERE id = ?", (company_id,)
            ).fetchone()
            if row is None:
                raise KeyError(f"unknown company {company_id}")
            if row[0] not in EVALUABLE:
                return False
            self._require_search(search_id)
            self._conn.execute(
                "INSERT INTO evaluations (company_id, search_id, score, band, criteria, "
                "rationale, prompt_version, model, llm_cost, created_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    company_id,
                    search_id,
                    evaluation.score,
                    evaluation.band.value,
                    json.dumps([c.model_dump() for c in evaluation.criteria]),
                    evaluation.rationale,
                    evaluation.prompt_version,
                    evaluation.model,
                    evaluation.llm_cost,
                    self._clock(),
                ),
            )
            return True

    # --- Costs and readings -------------------------------------------------------------------
    def add_llm_call(
        self,
        *,
        agent: str,
        model: str,
        input_tokens: int,
        output_tokens: int,
        web_searches: int,
        cost_usd: float,
        status: str,
        error: str = "",
        search_id: int | None = None,
    ) -> int:
        return self._write(
            "INSERT INTO llm_calls (search_id, agent, model, input_tokens, output_tokens, "
            "web_searches, cost_usd, status, error, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (search_id, agent, model, input_tokens, output_tokens, web_searches, cost_usd,
             status, error, self._clock()),
        )  # fmt: skip

    def add_page_read(
        self, url: str, status: str, reason: str = "", search_id: int | None = None
    ) -> int:
        return self._write(
            "INSERT INTO page_reads (search_id, url, status, reason, at) VALUES (?, ?, ?, ?, ?)",
            (search_id, url, status, reason, self._clock()),
        )

    # --- Cache (the only deletable data) ------------------------------------------------------
    def cache_put(self, key: str, value: str, ttl_hours: float) -> None:
        now = self._clock()
        expires = datetime.fromisoformat(now.replace("Z", "+00:00")) + timedelta(hours=ttl_hours)
        self._write(
            "INSERT OR REPLACE INTO cache (key, value, created_at, expires_at) VALUES (?, ?, ?, ?)",
            (key, value, now, expires.strftime("%Y-%m-%dT%H:%M:%SZ")),
        )

    def purge_cache(self) -> int:
        """Delete expired cache rows. The only delete in the program."""
        with self._lock, self._conn:
            cur = self._conn.execute("DELETE FROM cache WHERE expires_at <= ?", (self._clock(),))
            return cur.rowcount
