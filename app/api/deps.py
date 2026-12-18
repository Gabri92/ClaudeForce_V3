"""Services used by the API: built once from the settings, or given by the tests.

The database and the agents are built lazily, at the first route that needs them, so the
server starts (and the health route works) without a database file or a key.
"""

from __future__ import annotations

import threading
from dataclasses import dataclass

from fastapi import Request

from app.agents.companies import CompaniesAgent
from app.agents.evaluator import EvaluatorAgent
from app.agents.hubs import HubsAgent
from app.common.clock import utc_now_iso
from app.common.settings import ROOT, Settings, load_settings
from app.common.taxonomy import TAXONOMY_FILE, Taxonomy
from app.db.manager import DatabaseManager
from app.db.queries import Queries
from app.gateway.gateway import Gateway
from app.jobs.runner import SearchRunner
from app.manual.agent import ManualAgent
from app.manual.model import load_template
from app.manual.service import ManualService
from app.reader.blocklist import BlockedSites
from app.reader.reader import PageReader
from app.search.service import SearchService

_build_lock = threading.Lock()


@dataclass
class Services:
    """Everything the Manual routes need. `agent` is None when there is no Claude key."""

    settings: Settings
    db: DatabaseManager
    queries: Queries
    manual: ManualService
    agent: ManualAgent | None
    searches: SearchService
    runner: SearchRunner | None = None
    taxonomy: Taxonomy | None = None

    def get_taxonomy(self) -> Taxonomy:
        """The sector and size options, read at first use: a bad file fails only the routes
        that need it (ConfigError becomes a fixed 503), never the start of the server."""
        if self.taxonomy is None:
            self.taxonomy = Taxonomy.load(TAXONOMY_FILE)
        return self.taxonomy


def build_services(settings: Settings) -> Services:
    """Open the database and build the Manual service; the agent only if a key is set."""
    path = ROOT / settings.database.path
    db = DatabaseManager(path)
    queries = Queries(path)
    template = load_template(ROOT / settings.manual.template_file)
    manual = ManualService(db, queries, utc_now_iso, template)
    agent = None
    hubs = None
    runner = None
    if settings.api_key:
        # The only place where app code reaches the real Claude backend (contract 10).
        from app.gateway.anthropic_backend import build_backend

        gateway = Gateway(build_backend(settings), settings, db)
        reader = PageReader(settings, db)
        agent = ManualAgent(gateway, manual, reader, settings)
        blocklist = BlockedSites.load(ROOT / settings.reader.blocked_sites_file)
        hubs = HubsAgent(gateway, blocklist, settings)
        companies = CompaniesAgent(gateway, blocklist, settings, reader)
        runner = SearchRunner(
            db, queries, companies, reader, settings, manual, EvaluatorAgent(gateway, settings)
        )
    searches = SearchService(manual, hubs, db, queries)
    # A search left 'running' by a stopped program would stay stuck: no key is needed for this.
    searches.recover_interrupted()
    # Same for the company search: paused ('interrupted'), never restarted by itself (it costs).
    if runner is not None:
        runner.mark_interrupted()
    else:
        db.pause_running_searches("companies", "interrupted")
    return Services(settings, db, queries, manual, agent, searches, runner)


def get_services(request: Request) -> Services:
    """FastAPI dependency: the services of this app, built at the first use."""
    state = request.app.state
    with _build_lock:
        if state.services is None:
            state.services = build_services(load_settings())
    result: Services = state.services
    return result
