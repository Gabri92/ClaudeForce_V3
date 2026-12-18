"""Search runner: the companies of the selected zones, in the background.

One search at a time. Inside it the zones run in parallel (at most `jobs.max_parallel_zones`),
one Companies agent call per zone, and every company is saved with its own zone (contract test
18). For each company the site is read through the Page Reader, its public contacts are saved
and its status becomes `to_evaluate` (or `contact_missing` without any contact, test 2).

When every site is read, the Evaluator scores the companies that were never evaluated (at most
`evaluator.max_per_search` calls per search, `evaluator.max_parallel` at a time), also those whose
site could not be read: they are scored on the list data. The site text of the run is kept in
memory only (it is not saved); a resumed run reads the sites again (the Reader cache answers).
A stop leaves the companies not yet evaluated as they are, `to_evaluate` (test 8). A company is
evaluated only while it is `to_evaluate` or `contact_missing`: archived, excluded and contacted
ones never are (test 12).

State lives in the database, so a stopped program can resume: zones 'done' are not redone, a
zone that already saved companies is not asked to the agent again, companies still 'new' are
read (test 9). Resuming costs money, so it is never automatic. Pause and cancel are checked
before each agent call and before each company; what is saved stays (constraint 6).
An error on a zone or a company is logged (counts and ids only) and the run goes on (constraint 8).
"""

from __future__ import annotations

import logging
import threading
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from typing import Any

from app.agents.companies import CompaniesAgent
from app.agents.evaluator import CompanyToEvaluate, EvaluatorAgent
from app.common.errors import SearchError
from app.common.models import CompanyReport, FoundCompany, ReadStatus
from app.common.settings import Settings
from app.companies.site_reader import read_company_site, status_for
from app.db.manager import EVALUABLE, PROCESSABLE, DatabaseManager
from app.db.queries import Queries
from app.manual.model import Manual
from app.manual.service import ManualService
from app.reader.reader import PageReader

log = logging.getLogger(__name__)

MSG_NOT_FOUND = "Ricerca non trovata."
MSG_NOT_STARTABLE = "Questa ricerca non è pronta: scegli prima le zone."
MSG_BUSY = "C'è già una ricerca in corso."
MSG_NOT_RESUMABLE = "Si può riprendere solo una ricerca in pausa."
MSG_NOT_RUNNING = "La ricerca non è in corso."
MSG_NOT_CANCELLABLE = "Questa ricerca non si può annullare."
MSG_NO_EVALUATOR = "Il Valutatore non è attivo: manca la chiave di Claude nel file .env."
MSG_NO_MANUAL = "Manca il Manuale: compilalo prima di valutare."
BACKLOG_KEY = 0  # the id of the evaluation of the saved companies in the runs (no search has it)

PHASE = "companies"
ACTIVE_ZONE_STATUSES = ("selected", "searching")
# (status, phase) of the searches that can be resumed: paused by the user, interrupted by a
# stopped program, failed by an unexpected error, or done with companies left unread.
RESUMABLE = (
    ("paused", PHASE),
    ("paused", "interrupted"),
    ("failed", "companies_error"),
    ("done", "companies_partial"),
)


@dataclass
class _Run:
    """The live run of one search: the stop signal and what was asked (pause or cancel)."""

    stop: threading.Event = field(default_factory=threading.Event)
    kind: str = ""
    resume: bool = False  # a resumed run also retries the zones that ended in error
    failed_ids: set[int] = field(default_factory=set)  # left 'new' by an unexpected error
    swept: bool = False  # the final sweep of 'new' companies and the evaluations completed
    eval_used: int = 0  # Evaluator calls of the search so far (cap: evaluator.max_per_search)
    eval_failed: set[int] = field(default_factory=set)  # evaluation failed in this run
    eval_done: int = 0  # companies evaluated in this run
    # Site text of the companies read in this run, by company id: never saved.
    site_text: dict[int, tuple[ReadStatus, str]] = field(default_factory=dict)


class SearchRunner:
    def __init__(
        self,
        db: DatabaseManager,
        queries: Queries,
        agent: CompaniesAgent,
        reader: PageReader,
        settings: Settings,
        manual: ManualService,
        evaluator: EvaluatorAgent | None = None,
    ) -> None:
        self._db = db
        self._queries = queries
        self._agent = agent
        self._reader = reader
        self._settings = settings
        self._manual = manual
        self._evaluator = evaluator
        self._lock = threading.RLock()
        self._query_lock = threading.Lock()  # the read connection is shared by the zone threads
        self._runs: dict[int, _Run] = {}
        self._threads: dict[int, threading.Thread] = {}

    # --- commands -------------------------------------------------------------------------------
    def begin(self, search_id: int) -> None:
        """Start the company search of a search whose zones are selected (background thread)."""
        self._start(search_id, resume=False, background=True)

    def resume(self, search_id: int) -> None:
        """Restart a paused (or interrupted) search in the background."""
        self._start(search_id, resume=True, background=True)

    def run_sync(self, search_id: int, resume: bool = False) -> None:
        """Same as begin (or resume) but in the calling thread; for tests."""
        self._start(search_id, resume=resume, background=False)

    def pause(self, search_id: int) -> None:
        """Ask the running search to stop at the next step; it becomes 'paused'."""
        self._signal(search_id, "pause")

    def cancel(self, search_id: int) -> None:
        """Stop the search for good; what is saved stays. A paused search is cancelled at once."""
        with self._lock:
            if search_id not in self._runs:
                search = self._require(search_id)
                if search["status"] != "paused":
                    raise SearchError(MSG_NOT_CANCELLABLE, "conflict")
                self._db.set_search_status(search_id, "cancelled", PHASE)
                return
        self._signal(search_id, "cancel")

    def join(self, search_id: int, timeout: float | None = None) -> None:
        """Wait for the background thread of a search (tests)."""
        thread = self._threads.get(search_id)
        if thread is not None:
            thread.join(timeout)

    def mark_interrupted(self) -> int:
        """At startup: searches left running by a stopped program become paused ('interrupted').

        Never resumed by itself: resuming costs money, the user decides. Returns the count.
        """
        with self._lock:
            return self._db.pause_running_searches(PHASE, "interrupted")

    # --- evaluation of the companies already saved ----------------------------------------------
    def begin_backlog(self) -> None:
        """Evaluate the saved companies never evaluated (background thread), like a search would.

        Only the Evaluator runs (at most `evaluator.max_per_search` calls; run it again for the
        rest). Each company is scored with the current Manual and the sector and size of the
        search that found it, and the cost goes to that search. One run at a time, searches
        included.
        """
        if self._evaluator is None:
            raise SearchError(MSG_NO_EVALUATOR, "unavailable")
        with self._lock:
            if self._runs:
                raise SearchError(MSG_BUSY, "conflict")
            self._runs[BACKLOG_KEY] = _Run()
            try:
                thread = threading.Thread(
                    target=self._run_backlog,
                    args=(self._evaluator,),
                    name="evaluate-backlog",
                    daemon=True,
                )
                self._threads[BACKLOG_KEY] = thread
                thread.start()
            except BaseException:
                self._threads.pop(BACKLOG_KEY, None)
                self._runs.pop(BACKLOG_KEY, None)
                raise

    def stop_backlog(self) -> None:
        """Ask the evaluation of the saved companies to stop at the next company."""
        with self._lock:
            run = self._runs.get(BACKLOG_KEY)
            if run is None:
                raise SearchError(MSG_NOT_RUNNING, "conflict")
            run.stop.set()

    def backlog_status(self) -> dict[str, int | bool]:
        """Whether it runs, and how many companies it evaluated or could not evaluate so far."""
        with self._lock:
            run = self._runs.get(BACKLOG_KEY)
            if run is None:
                return {"running": False, "done": 0, "failed": 0}
            return {"running": True, "done": run.eval_done, "failed": len(run.eval_failed)}

    def _run_backlog(self, evaluator: EvaluatorAgent) -> None:
        run = self._runs[BACKLOG_KEY]
        try:
            current = self._manual.current()
            if current is None:
                log.warning("evaluation of the saved companies: no Manual")
                return
            with self._query_lock:
                todo = self._queries.companies_to_evaluate()
                searches = {
                    s["id"]: s
                    for s in map(self._queries.search, {c["search_id"] for c in todo})
                    if s
                }
            todo.sort(key=lambda c: c["status"] != "to_evaluate")
            workers = max(1, min(self._settings.evaluator.max_parallel, len(todo)))
            with ThreadPoolExecutor(max_workers=workers, thread_name_prefix="backlog") as pool:
                for future in [
                    pool.submit(
                        self._evaluate_one, evaluator, searches[c["search_id"]], current, {}, c, run
                    )
                    for c in todo
                    if c["search_id"] in searches
                ]:
                    future.result()
        except BaseException as exc:  # never leave the runner busy
            log.error("evaluation of the saved companies stopped: %s", type(exc).__name__)
            raise
        finally:
            with self._lock:
                self._runs.pop(BACKLOG_KEY, None)

    # --- start and stop ---------------------------------------------------------------------
    def _start(self, search_id: int, resume: bool, background: bool) -> None:
        with self._lock:
            search = self._require(search_id)
            if self._runs and search_id not in self._runs:
                raise SearchError(MSG_BUSY, "conflict")
            if resume:
                if (search["status"], search["phase"]) not in RESUMABLE:
                    raise SearchError(MSG_NOT_RESUMABLE, "conflict")
            elif (
                search_id in self._runs
                or search["status"] != "created"
                or search["phase"] != "zones_selected"
            ):
                raise SearchError(MSG_NOT_STARTABLE, "conflict")
            self._db.set_search_status(search_id, "running", PHASE)
            self._runs[search_id] = _Run(resume=resume)
            if background:
                try:
                    thread = threading.Thread(
                        target=self._run, args=(search_id,), name=f"search-{search_id}", daemon=True
                    )
                    self._threads[search_id] = thread
                    thread.start()
                except BaseException:
                    self._threads.pop(search_id, None)
                    self._release(search_id, failed=True)
                    raise
        if not background:
            self._run(search_id)

    def _signal(self, search_id: int, kind: str) -> None:
        with self._lock:
            run = self._runs.get(search_id)
            if run is None:
                self._require(search_id)
                raise SearchError(MSG_NOT_RUNNING, "conflict")
            if kind == "cancel" or not run.kind:  # cancel always wins over a pending pause
                run.kind = kind
            run.stop.set()

    def _require(self, search_id: int) -> dict[str, Any]:
        search = self._queries.search(search_id)
        if search is None:
            raise SearchError(MSG_NOT_FOUND, "not_found")
        return search

    # --- the run --------------------------------------------------------------------------------
    def _release(self, search_id: int, failed: bool = False) -> None:
        """Free the runner for the next search; optionally leave this one failed (never raises)."""
        with self._lock:
            try:
                if failed:
                    self._db.set_search_status(search_id, "failed", "companies_error")
            except Exception as exc:
                log.error("search %d: could not mark it failed: %s", search_id, type(exc).__name__)
            finally:
                self._runs.pop(search_id, None)

    def _run(self, search_id: int) -> None:
        run = self._runs[search_id]
        try:
            self._work(search_id, run)
            with self._lock:  # status and release together: nobody sees a finished, busy search
                self._finish(search_id, run)
                self._runs.pop(search_id, None)
        except BaseException as exc:
            # A bug or a database problem: the search is left failed, never stuck 'running'.
            log.error("search %d: the run stopped unexpectedly: %s", search_id, type(exc).__name__)
            self._release(search_id, failed=True)
            raise
        finally:
            with self._lock:
                self._runs.pop(search_id, None)

    def _work(self, search_id: int, run: _Run) -> None:
        search = self._require(search_id)
        manual = self._manual.get_version(search["manual_version"])
        wanted = (*ACTIVE_ZONE_STATUSES, "error") if run.resume else ACTIVE_ZONE_STATUSES
        all_zones = self._queries.search_zones(search_id)
        zones = [z for z in all_zones if z["status"] in wanted]
        names = {z["id"]: z["name"] for z in all_zones}
        workers = max(1, min(self._settings.jobs.max_parallel_zones, len(zones)))
        pool = ThreadPoolExecutor(max_workers=workers, thread_name_prefix="zone")
        broken = True
        try:
            for future in [pool.submit(self._run_zone, search, manual, z, run) for z in zones]:
                future.result()
            broken = False
        finally:
            if broken:  # a bookkeeping failure: no other zone goes on
                run.stop.set()
            pool.shutdown(wait=True, cancel_futures=broken)
        run.swept = self._sweep(search_id, names, run)
        if run.swept and self._evaluator is not None:
            with self._query_lock:
                run.eval_used = self._queries.evaluator_calls(search_id)
            run.swept = self._evaluate_pending(self._evaluator, search, manual, names, run)

    def _sweep(self, search_id: int, names: dict[int, str], run: _Run) -> bool:
        """After the zones: read the 'new' companies of the search left by any zone (or merged)."""
        if run.stop.is_set():
            return False
        with self._query_lock:
            todo = [
                c
                for c in self._queries.companies(search_id, status="new")
                if c["id"] not in run.failed_ids  # already tried in this run
            ]
        return self._read_all(search_id, todo, names, run)

    def _finish(self, search_id: int, run: _Run) -> None:
        statuses = [z["status"] for z in self._queries.search_zones(search_id)]
        unfinished = any(s in ACTIVE_ZONE_STATUSES for s in statuses) or not run.swept
        if unfinished and run.kind == "cancel":
            self._db.set_search_status(search_id, "cancelled", PHASE)
        elif unfinished:
            self._db.set_search_status(search_id, "paused", PHASE)
        elif "done" not in statuses:
            self._db.set_search_status(search_id, "failed", "companies_failed")
        elif "error" in statuses or run.failed_ids or run.eval_failed:
            self._db.set_search_status(search_id, "done", "companies_partial")
        else:
            self._db.set_search_status(search_id, "done", "companies_done")

    # --- one zone -------------------------------------------------------------------------------
    def _run_zone(
        self, search: dict[str, Any], manual: Manual, zone: dict[str, Any], run: _Run
    ) -> None:
        """An error leaves the zone 'error' and the other zones go on.

        It raises only if even that bookkeeping fails: then every other zone is stopped.
        """
        search_id, zone_id = search["id"], zone["id"]
        if run.stop.is_set():
            return
        try:
            self._db.set_search_zone_status(search_id, zone_id, "searching")
            if run.stop.is_set():  # stopped while the status was written: no paid call
                return
            with self._query_lock:
                known = self._queries.zone_has_sources(search_id, zone_id)
            if not known:  # saved in one transaction: a zone with sources has its whole answer
                saved = self._ask_agent(search, manual, zone, run)
                log.info("search %d zone %d: %d companies saved", search_id, zone_id, saved)
            with self._query_lock:
                todo = self._queries.companies(search_id, status="new", zone_id=zone_id)
            if self._read_all(search_id, todo, {zone_id: zone["name"]}, run):
                self._db.set_search_zone_status(search_id, zone_id, "done")
        except Exception as exc:
            log.warning("search %d zone %d failed: %s", search_id, zone_id, type(exc).__name__)
            try:
                self._db.set_search_zone_status(search_id, zone_id, "error")
            except BaseException:
                run.stop.set()
                raise

    def _ask_agent(
        self, search: dict[str, Any], manual: Manual, zone: dict[str, Any], run: _Run
    ) -> int:
        result = self._agent.find_companies(
            manual,
            zone["name"],
            zone["country"],
            search["sector"],
            search["size"],
            search["id"],
            should_stop=run.stop.is_set,
        )
        saved = self._db.save_companies(result.companies, search["id"], zone["id"])
        if len(saved) < len(result.companies):
            log.warning("search %d zone %d: companies refused", search["id"], zone["id"])
        return len(saved)

    def _read_all(
        self, search_id: int, todo: list[dict[str, Any]], names: dict[int, str], run: _Run
    ) -> bool:
        """Read the sites of the companies. False if stopped before the end."""
        for row in todo:
            if run.stop.is_set():
                return False
            try:
                self._read_one(search_id, names.get(row["zone_id"], ""), row, run)
            except Exception as exc:  # the company stays 'new' and is retried on resume
                with self._lock:
                    run.failed_ids.add(row["id"])
                log.warning(
                    "search %d company %d skipped: %s", search_id, row["id"], type(exc).__name__
                )
        return True

    def _report(self, search_id: int, zone_name: str, row: dict[str, Any]) -> CompanyReport:
        company = FoundCompany(
            name=row["name"],
            website=row["website"],
            city=row["city"],
            country=row["country"],
            zone=zone_name,
            source_url=row["sources"][0],
        )
        return read_company_site(company, self._reader, self._settings, search_id)

    def _read_one(self, search_id: int, zone_name: str, row: dict[str, Any], run: _Run) -> None:
        report = self._report(search_id, zone_name, row)
        self._db.add_contacts(row["id"], report.contacts)
        # Only a company still to be processed: the user may have archived it while it was read.
        self._db.set_company_status(row["id"], status_for(report), only_from=PROCESSABLE)
        run.site_text[row["id"]] = (report.read_status, report.site_summary)

    # --- evaluation -----------------------------------------------------------------------------
    def _evaluate_pending(
        self,
        evaluator: EvaluatorAgent,
        search: dict[str, Any],
        manual: Manual,
        names: dict[int, str],
        run: _Run,
    ) -> bool:
        """Evaluate the companies of the search never evaluated. False if stopped before the end."""
        with self._query_lock:
            todo = [
                c
                for c in self._queries.companies_to_evaluate(search["id"])
                if c["id"] not in run.eval_failed
            ]
        todo.sort(key=lambda c: c["status"] != "to_evaluate")  # with a contact first (stable)
        workers = max(1, min(self._settings.evaluator.max_parallel, len(todo)))
        with ThreadPoolExecutor(max_workers=workers, thread_name_prefix="evaluate") as pool:
            futures = [
                pool.submit(self._evaluate_one, evaluator, search, manual, names, c, run)
                for c in todo
            ]
            return all([f.result() for f in futures])

    def _evaluate_one(
        self,
        evaluator: EvaluatorAgent,
        search: dict[str, Any],
        manual: Manual,
        names: dict[int, str],
        row: dict[str, Any],
        run: _Run,
    ) -> bool:
        """Evaluate one company; never raises. False if it was skipped because of a stop."""
        if run.stop.is_set():
            return False
        with self._lock:
            if run.eval_used >= self._settings.evaluator.max_per_search:
                return True  # the cap is reached: the company stays to_evaluate
            run.eval_used += 1
        search_id = search["id"]
        with self._query_lock:  # archived or excluded since the list was made: no paid call
            current = self._queries.company(row["id"])
        if current is None or current["status"] not in EVALUABLE:
            with self._lock:
                run.eval_used -= 1
            return True
        try:
            read = run.site_text.get(row["id"])
            if read is None:  # resumed run: the Reader cache answers, nothing is saved again
                report = self._report(search_id, names.get(row["zone_id"], ""), row)
                read = (report.read_status, report.site_summary)
            company = CompanyToEvaluate(
                name=row["name"],
                website=row["website"],
                city=row["city"],
                country=row["country"],
                read_status=read[0],
                site_text=read[1],
            )
            result = evaluator.evaluate(
                manual, company, search["sector"], search["size"], search_id
            )
            self._db.add_evaluation(row["id"], search_id, result)
            with self._lock:
                run.eval_done += 1
        except Exception as exc:  # the company stays unevaluated and is retried on resume
            with self._lock:
                run.eval_failed.add(row["id"])
            log.warning(
                "search %d company %d not evaluated: %s", search_id, row["id"], type(exc).__name__
            )
        return True
