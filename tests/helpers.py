"""Test helpers shared by the agent tests: an environment with a Manual service and a backend."""

from pathlib import Path
from typing import Any

from app.agents.companies import CompaniesAgent
from app.agents.hubs import HubsAgent, HubsResult
from app.common.settings import ROOT, load_settings
from app.db.manager import DatabaseManager
from app.db.queries import Queries
from app.gateway.fake import FakeBackend
from app.gateway.gateway import Gateway
from app.manual.model import Manual, load_template
from app.manual.service import FieldChange, ManualService
from app.reader.blocklist import BlockedSites

PROFILE_TEXT = "PROFILE-TEXT-NEVER-SENT private cv of the freelance"


class Env:
    def __init__(self, db: DatabaseManager, queries: Queries) -> None:
        self.settings = load_settings(ROOT / "config.toml", Path("missing.env"))
        self.db, self.queries = db, queries
        template = load_template(ROOT / "reference" / "manual_template.json")
        self.service = ManualService(db, queries, lambda: "2026-12-15T10:00:00Z", template)
        self.blocklist = BlockedSites.load(ROOT / self.settings.reader.blocked_sites_file)
        self.backend = FakeBackend()

    def agent(self, backend: FakeBackend) -> HubsAgent:
        self.backend = backend
        return HubsAgent(Gateway(backend, self.settings, self.db), self.blocklist, self.settings)

    def run(
        self, manual: Manual, sector: str, size: str, answer: Any, search_id: int | None = None
    ) -> HubsResult:
        return self.agent(FakeBackend([answer])).find_zones(manual, sector, size, search_id)

    def companies_agent(self, backend: FakeBackend) -> CompaniesAgent:
        self.backend = backend
        gateway = Gateway(backend, self.settings, self.db)
        return CompaniesAgent(gateway, self.blocklist, self.settings)

    def calls(self) -> list[dict[str, Any]]:
        rows = self.queries._conn.execute("SELECT * FROM llm_calls ORDER BY id").fetchall()
        return [dict(r) for r in rows]


def build_manual(env: Env, fields: dict[str, Any] | None = None) -> Manual:
    env.service.create_from_template("user")
    changes = [FieldChange(path=p, value=v, ref="user") for p, v in (fields or {}).items()]
    env.service.update_text("profile", PROFILE_TEXT, "user")
    if changes:
        env.service.update_fields(changes, "user")
    manual = env.service.current()
    assert manual is not None
    return manual
