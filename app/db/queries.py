"""Read-only access to the database: a separate connection that cannot write."""

from __future__ import annotations

import json
import sqlite3
import threading
import weakref
from pathlib import Path
from typing import Any

from app.common.normalize import site_domain
from app.db.manager import EVALUABLE

PROGRESS_ZONES = 200
PROGRESS_SKIPPED = 50
PROGRESS_TEXT = 300
LIST_LIMIT = 500  # companies of one dashboard list (the list says when it was cut)
BANDS = ("high", "medium", "low", "minimal")
# Dashboard lists: view -> WHERE clause on companies `c` and its latest evaluation `e`.
_EVALUABLE_SQL = "c.status IN ('to_evaluate', 'contact_missing')"
VIEWS: dict[str, str] = {
    **{band: f"{_EVALUABLE_SQL} AND e.band = '{band}'" for band in BANDS},
    "to_evaluate": f"{_EVALUABLE_SQL} AND e.id IS NULL",
    "contacted": "c.status = 'contacted'",
    "contact_missing": "c.status = 'contact_missing'",
    "archived": "c.status IN ('archived', 'excluded')",
}
# Latest outcome of a company that is contacted now (replied, client...), else NULL.
_OUTCOME_SQL = (
    "CASE WHEN c.status = 'contacted' THEN (SELECT outcome FROM status_history "
    "WHERE company_id = c.id AND to_status = 'contacted' AND outcome IS NOT NULL "
    "ORDER BY id DESC LIMIT 1) END"
)
_LATEST = (
    "LEFT JOIN evaluations e ON e.id = (SELECT MAX(id) FROM evaluations WHERE company_id = c.id)"
)


_LATEST_INNER = (
    "JOIN evaluations e ON e.id = (SELECT MAX(id) FROM evaluations WHERE company_id = c.id)"
)


class _Holder:
    """The connection of one thread: closed when the thread ends (its local data is freed)."""

    def __init__(self, conn: sqlite3.Connection) -> None:
        self.conn = conn

    def close(self) -> None:
        try:
            self.conn.close()
        except sqlite3.Error:
            pass

    def __del__(self) -> None:
        self.close()


class Queries:
    """Read-only queries. Each thread has its own connection: the API threads and the job
    runner threads read at the same time, and one sqlite connection must not be shared by
    threads that use it at once. A thread's connection closes when the thread ends."""

    def __init__(self, path: Path | str) -> None:
        self._uri = f"file:{Path(path).as_posix()}?mode=ro"
        self._local = threading.local()
        self._holders: weakref.WeakSet[_Holder] = weakref.WeakSet()
        self._lock = threading.Lock()
        self._closed = False

    @property
    def _conn(self) -> sqlite3.Connection:
        """The connection of the calling thread, opened at its first use."""
        holder: _Holder | None = getattr(self._local, "holder", None)
        if holder is None:
            with self._lock:
                if self._closed:
                    raise sqlite3.ProgrammingError("Cannot operate on a closed database.")
                conn = sqlite3.connect(self._uri, uri=True, check_same_thread=False)
                conn.row_factory = sqlite3.Row
                holder = _Holder(conn)
                self._holders.add(holder)
            self._local.holder = holder
        return holder.conn

    def close(self) -> None:
        with self._lock:
            self._closed = True
            for holder in list(self._holders):
                holder.close()

    def count(self, table: str) -> int:
        if not table.isidentifier():
            raise ValueError(f"bad table name {table!r}")
        return self._conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]  # noqa: S608

    def search_cost(self, search_id: int) -> dict[str, float]:
        """Cost of a search: calls, web searches and dollars."""
        row = self._conn.execute(
            "SELECT COUNT(*) AS calls, COALESCE(SUM(web_searches), 0) AS web_searches, "
            "COALESCE(SUM(cost_usd), 0) AS cost_usd FROM llm_calls WHERE search_id = ?",
            (search_id,),
        ).fetchone()
        return dict(row)

    def search_progress(self, search_id: int) -> dict[str, Any]:
        """Zones, company counts and skipped sites of a search: ONE snapshot, read-only, cheap.

        It uses its own short connection (one read transaction), so it is safe to call while a
        run writes and never shares a cursor with the threads of the runner.
        """
        conn = sqlite3.connect(self._uri, uri=True, isolation_level=None)
        conn.row_factory = sqlite3.Row
        try:
            conn.execute("BEGIN")
            zones = conn.execute(
                "SELECT z.id, z.name, z.country, sz.status FROM search_zones sz "
                "JOIN zones z ON z.id = sz.zone_id WHERE sz.search_id = ? "
                "AND sz.status != 'proposed' "
                "ORDER BY z.name COLLATE NOCASE, z.country, z.id LIMIT ?",
                (search_id, PROGRESS_ZONES),
            ).fetchall()
            by_status = conn.execute(
                "SELECT c.status, COUNT(DISTINCT c.id) FROM companies c "
                "JOIN company_sources s ON s.company_id = c.id WHERE s.search_id = ? "
                "GROUP BY c.status",
                (search_id,),
            ).fetchall()
            evaluated = conn.execute(
                "SELECT COUNT(DISTINCT company_id) FROM evaluations WHERE search_id = ?",
                (search_id,),
            ).fetchone()[0]
            skipped = conn.execute(
                "SELECT substr(url, 1, ?) AS url, status, substr(reason, 1, ?) AS reason "
                "FROM page_reads WHERE search_id = ? AND status != 'ok' ORDER BY id DESC LIMIT ?",
                (PROGRESS_TEXT, PROGRESS_TEXT, search_id, PROGRESS_SKIPPED),
            ).fetchall()
        finally:
            conn.close()
        counts = {status: n for status, n in by_status}
        return {
            "zones": [dict(r) for r in zones],
            "found": sum(counts.values()),
            "counts": counts,
            "evaluated": evaluated,
            "skipped_sites": [dict(r) for r in skipped],
        }

    def llm_calls(self, search_id: int) -> list[dict[str, Any]]:
        """The calls to Claude of a search, oldest first."""
        rows = self._conn.execute(
            "SELECT * FROM llm_calls WHERE search_id = ? ORDER BY id", (search_id,)
        ).fetchall()
        return [dict(r) for r in rows]

    def search(self, search_id: int) -> dict[str, Any] | None:
        row = self._conn.execute("SELECT * FROM searches WHERE id = ?", (search_id,)).fetchone()
        return dict(row) if row else None

    def search_zones(self, search_id: int) -> list[dict[str, Any]]:
        """Zones of a search with their status, ordered by name, country, id."""
        rows = self._conn.execute(
            "SELECT z.id, z.name, z.country, z.reason, z.sources, sz.status "
            "FROM search_zones sz JOIN zones z ON z.id = sz.zone_id WHERE sz.search_id = ?",
            (search_id,),
        ).fetchall()
        zones = [{**dict(r), "sources": json.loads(r["sources"])} for r in rows]
        return sorted(zones, key=lambda z: (z["name"].casefold(), z["country"], z["id"]))

    def company(self, company_id: int) -> dict[str, Any] | None:
        row = self._conn.execute("SELECT * FROM companies WHERE id = ?", (company_id,)).fetchone()
        return self._company(row) if row else None

    def companies(
        self,
        search_id: int | None = None,
        status: str | None = None,
        zone_id: int | None = None,
    ) -> list[dict[str, Any]]:
        """Companies ordered by normalized name, id; optionally of one search, status, zone.

        `zone_id` is the zone that first found the company (its own zone).

        A company belongs to a search if it was found by it or one of its sources was.
        """
        sql, where, params = "SELECT * FROM companies c", [], []
        if search_id is not None:
            where.append(
                "(c.search_id = ? OR EXISTS (SELECT 1 FROM company_sources s "
                "WHERE s.company_id = c.id AND s.search_id = ?))"
            )
            params += [search_id, search_id]
        if status is not None:
            where.append("c.status = ?")
            params.append(status)
        if zone_id is not None:
            where.append("c.zone_id = ?")
            params.append(zone_id)
        if where:
            sql += " WHERE " + " AND ".join(where)
        rows = self._conn.execute(sql + " ORDER BY c.name_norm, c.id", params).fetchall()
        return [self._company(r) for r in rows]

    def companies_to_evaluate(self, search_id: int | None = None) -> list[dict[str, Any]]:
        """Companies (of the search, if given) that can be evaluated and never were."""
        return [
            c
            for c in self.companies(search_id)
            if c["status"] in EVALUABLE and not self._has_evaluation(c["id"])
        ]

    def _has_evaluation(self, company_id: int) -> bool:
        row = self._conn.execute(
            "SELECT 1 FROM evaluations WHERE company_id = ? LIMIT 1", (company_id,)
        ).fetchone()
        return row is not None

    def evaluation(self, company_id: int) -> dict[str, Any] | None:
        """The latest evaluation of a company, or None."""
        row = self._conn.execute(
            "SELECT * FROM evaluations WHERE company_id = ? ORDER BY id DESC LIMIT 1",
            (company_id,),
        ).fetchone()
        if row is None:
            return None
        data = dict(row)
        data["criteria"] = json.loads(data["criteria"])
        return data

    def evaluator_calls(self, search_id: int) -> int:
        """Calls of the Evaluator made for a search (failed ones too: they cost as well)."""
        return self._conn.execute(
            "SELECT COUNT(*) FROM llm_calls WHERE search_id = ? AND agent = 'evaluator'",
            (search_id,),
        ).fetchone()[0]

    def company_view_counts(self) -> dict[str, int]:
        """How many companies each dashboard list holds (the lists of VIEWS)."""
        return {
            view: self._conn.execute(
                f"SELECT COUNT(*) FROM companies c {_LATEST} WHERE {where}"  # noqa: S608
            ).fetchone()[0]
            for view, where in VIEWS.items()
        }

    def company_view(self, view: str) -> tuple[list[dict[str, Any]], bool]:
        """One dashboard list, best score first (then name, id); True if it was cut at LIST_LIMIT.

        Each item: the company, its zone name, its latest score and band, how many contacts.
        """
        if view not in VIEWS:
            raise ValueError(f"unknown view {view!r}")
        rows = self._conn.execute(
            "SELECT c.id, c.name, c.website, c.city, c.country, c.status, z.name AS zone, "  # noqa: S608
            "e.score, e.band, (SELECT COUNT(*) FROM contacts WHERE company_id = c.id) AS contacts, "
            f"{_OUTCOME_SQL} AS outcome "
            f"FROM companies c JOIN zones z ON z.id = c.zone_id {_LATEST} WHERE {VIEWS[view]} "
            "ORDER BY e.score IS NULL, e.score DESC, c.name_norm, c.id LIMIT ?",
            (LIST_LIMIT + 1,),
        ).fetchall()
        return [dict(r) for r in rows[:LIST_LIMIT]], len(rows) > LIST_LIMIT

    def company_detail(self, company_id: int) -> dict[str, Any] | None:
        """The card of a company: data, contacts, source links and its latest evaluation."""
        company = self.company(company_id)
        if company is None:
            return None
        zone = self._conn.execute("SELECT name FROM zones WHERE id = ?", (company["zone_id"],))
        company["zone"] = zone.fetchone()[0]
        company["evaluation"] = self.evaluation(company_id)
        company["history"] = self.status_history(company_id)
        company["outcome"] = self._current_outcome(company)
        company["feedback"] = self.feedback(company_id)
        return company

    def _current_outcome(self, company: dict[str, Any]) -> str | None:
        """The latest outcome of a company that is contacted now, else None."""
        if company["status"] != "contacted":
            return None
        row = self._conn.execute(
            "SELECT outcome FROM status_history WHERE company_id = ? AND to_status = 'contacted' "
            "AND outcome IS NOT NULL ORDER BY id DESC LIMIT 1",
            (company["id"],),
        ).fetchone()
        return str(row[0]) if row else None

    def feedback(self, company_id: int) -> list[dict[str, Any]]:
        """The feedback of a company, newest first."""
        rows = self._conn.execute(
            "SELECT verdict, reason, at FROM feedback WHERE company_id = ? ORDER BY id DESC",
            (company_id,),
        ).fetchall()
        return [dict(r) for r in rows]

    def status_history(self, company_id: int) -> list[dict[str, Any]]:
        """The status changes of a company, newest first."""
        rows = self._conn.execute(
            "SELECT from_status, to_status, outcome, note, at FROM status_history "
            "WHERE company_id = ? ORDER BY id DESC",
            (company_id,),
        ).fetchall()
        return [dict(r) for r in rows]

    def calibration_samples(self) -> list[dict[str, Any]]:
        """For each company with a feedback and an evaluation: its latest verdict and the value
        of each criterion in its latest evaluation. Companies never evaluated are left out."""
        rows = self._conn.execute(
            "SELECT f.verdict, e.criteria FROM companies c "
            "JOIN feedback f ON f.id = (SELECT MAX(id) FROM feedback WHERE company_id = c.id) "
            f"{_LATEST_INNER} ORDER BY c.id"
        ).fetchall()
        return [
            {"verdict": r["verdict"], "criteria": {i["name"]: i["value"] for i in json.loads(r[1])}}
            for r in rows
        ]

    def status_counts(self) -> dict[str, int]:
        """How many companies are in each status."""
        rows = self._conn.execute("SELECT status, COUNT(*) FROM companies GROUP BY status")
        return {status: n for status, n in rows}

    def outcome_events_by_week(self) -> list[dict[str, Any]]:
        """What the user recorded, week by week (the Monday of the week): outcome and count.

        Each row of status_history with an outcome is one event; an undone contact stays here
        (it is history), the totals on the page come from the current statuses instead.
        """
        rows = self._conn.execute(
            "SELECT date(at, '-6 days', 'weekday 1') AS week, outcome, COUNT(*) AS n "
            "FROM status_history WHERE outcome IS NOT NULL GROUP BY week, outcome "
            "ORDER BY week, outcome"
        ).fetchall()
        return [dict(r) for r in rows]

    def contacted_by_outcome(self) -> dict[str, int]:
        """The companies contacted now, by their latest outcome."""
        rows = self._conn.execute(
            "SELECT h.outcome, COUNT(*) FROM companies c JOIN status_history h ON h.id = ("
            "SELECT MAX(id) FROM status_history WHERE company_id = c.id AND to_status = "
            "'contacted' AND outcome IS NOT NULL) WHERE c.status = 'contacted' GROUP BY h.outcome"
        ).fetchall()
        return {outcome: n for outcome, n in rows}

    def feedback_by_band(self) -> dict[str, dict[str, int]]:
        """The latest verdict of each company with feedback, counted by the band of its latest
        evaluation ('none' if never evaluated): {band: {fit: n, not_fit: n}}."""
        rows = self._conn.execute(
            "SELECT COALESCE(e.band, 'none') AS band, f.verdict, COUNT(*) FROM companies c "
            "JOIN feedback f ON f.id = (SELECT MAX(id) FROM feedback WHERE company_id = c.id) "
            f"{_LATEST} GROUP BY band, f.verdict"
        ).fetchall()
        result: dict[str, dict[str, int]] = {}
        for band, verdict, n in rows:
            result.setdefault(band, {"fit": 0, "not_fit": 0})[verdict] = n
        return result

    def cost_totals(self) -> dict[str, Any]:
        """Money and work so far: searches, companies evaluated, calls, web searches, dollars."""
        calls = self._conn.execute(
            "SELECT COUNT(*) AS calls, COALESCE(SUM(web_searches), 0) AS web_searches, "
            "COALESCE(SUM(cost_usd), 0) AS cost_usd FROM llm_calls"
        ).fetchone()
        return {
            **dict(calls),
            "searches": self.count("searches"),
            "evaluated": self._conn.execute(
                "SELECT COUNT(DISTINCT company_id) FROM evaluations"
            ).fetchone()[0],
        }

    def zone_has_sources(self, search_id: int, zone_id: int) -> bool:
        """True if the zone already saved at least one company of this search (own or merged)."""
        row = self._conn.execute(
            "SELECT 1 FROM company_sources WHERE search_id = ? AND zone_id = ? LIMIT 1",
            (search_id, zone_id),
        ).fetchone()
        return row is not None

    def is_excluded_domain(self, domain: str) -> bool:
        """True if the host (a bare host or a URL) is excluded.

        Exclusion is by exact normalized host (lower case, no www, no trailing dot); subdomains
        are separate (known limit).
        """
        host = site_domain(domain) or site_domain(f"https://{domain.strip()}")
        row = self._conn.execute("SELECT 1 FROM exclusions WHERE domain = ?", (host,))
        return row.fetchone() is not None

    def _company(self, row: sqlite3.Row) -> dict[str, Any]:
        data = dict(row)
        data["sources"] = sorted(
            r[0]
            for r in self._conn.execute(
                "SELECT url FROM company_sources WHERE company_id = ?", (row["id"],)
            )
        )
        data["contacts"] = [
            dict(r)
            for r in self._conn.execute(
                "SELECT type, value, page FROM contacts WHERE company_id = ? ORDER BY id",
                (row["id"],),
            )
        ]
        return data

    def latest_manual(self) -> dict[str, Any] | None:
        row = self._conn.execute(
            "SELECT * FROM manual_versions ORDER BY version DESC LIMIT 1"
        ).fetchone()
        return dict(row) if row else None

    def page_reads(self, search_id: int | None = None) -> list[dict[str, Any]]:
        sql = "SELECT * FROM page_reads"
        params: tuple[Any, ...] = ()
        if search_id is not None:
            sql += " WHERE search_id = ?"
            params = (search_id,)
        return [dict(r) for r in self._conn.execute(sql + " ORDER BY id", params)]

    def manual_versions(self) -> list[dict[str, Any]]:
        """Every Manual version, oldest first, without the content."""
        rows = self._conn.execute(
            "SELECT version, created_by, created_at FROM manual_versions ORDER BY version"
        )
        return [dict(r) for r in rows]

    def manual_version(self, version: int) -> dict[str, Any] | None:
        row = self._conn.execute(
            "SELECT * FROM manual_versions WHERE version = ?", (version,)
        ).fetchone()
        return dict(row) if row else None

    def proposals(self, status: str | None = None) -> list[dict[str, Any]]:
        """Proposals, oldest first, optionally only those with one status."""
        sql, params = "SELECT * FROM proposals", ()
        if status is not None:
            sql, params = sql + " WHERE status = ?", (status,)
        return [self._proposal(r) for r in self._conn.execute(sql + " ORDER BY id", params)]

    def proposal(self, proposal_id: int) -> dict[str, Any] | None:
        row = self._conn.execute("SELECT * FROM proposals WHERE id = ?", (proposal_id,)).fetchone()
        return self._proposal(row) if row else None

    @staticmethod
    def _proposal(row: sqlite3.Row) -> dict[str, Any]:
        data = dict(row)
        data["payload"] = json.loads(data["payload"])
        return data
