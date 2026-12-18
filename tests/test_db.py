"""Database schema and manager: versions, history, costs, read-only queries, no deletion."""

import re
import sqlite3
from pathlib import Path

import pytest

from app.common.models import CompanyStatus
from app.db.manager import DatabaseManager
from app.db.queries import Queries

EXPECTED_TABLES = {
    "manual_versions", "searches", "zones", "search_zones", "companies", "company_sources",
    "contacts", "evaluations", "status_history", "feedback", "exclusions", "proposals",
    "llm_calls", "page_reads", "cache",
}  # fmt: skip


def _add_company(db: DatabaseManager, search_id: int) -> int:
    zone = db._write(
        "INSERT INTO zones (name, country, reason, sources, created_at) VALUES (?,?,?,?,?)",
        ("Eindhoven", "NL", "cluster", "[]", "2026-12-15T10:00:00Z"),
    )
    return db._write(
        "INSERT INTO companies (domain, name_norm, name, website, city, country, status, "
        "search_id, zone_id, created_at) VALUES (?,?,?,?,?,?,?,?,?,?)",
        ("a.example", "a", "A", "https://a.example", "Eindhoven", "NL", "new", search_id, zone,
         "2026-12-15T10:00:00Z"),
    )  # fmt: skip


def test_schema_has_all_tables(queries: Queries) -> None:
    rows = queries._conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'").fetchall()
    assert EXPECTED_TABLES <= {r["name"] for r in rows}


def test_every_manual_change_is_a_new_version(db: DatabaseManager, queries: Queries) -> None:
    """Contract test 10 (storage part)."""
    assert db.add_manual_version({"sections": {}}, "user") == 1
    assert db.add_manual_version({"sections": {"a": 1}}, "manual_agent") == 2
    assert queries.count("manual_versions") == 2
    latest = queries.latest_manual()
    assert latest is not None and latest["version"] == 2


def test_status_change_is_recorded_in_history(db: DatabaseManager, queries: Queries) -> None:
    """Contract test 14 (storage part): status, date and outcome land in status_history."""
    db.add_manual_version({}, "user")
    company = _add_company(db, db.create_search(1, "62", "50-249"))
    db.set_company_status(company, CompanyStatus.CONTACTED, outcome="contacted")
    db.set_company_status(company, CompanyStatus.NEW, note="undo")
    rows = queries._conn.execute("SELECT * FROM status_history ORDER BY id").fetchall()
    assert [(r["from_status"], r["to_status"]) for r in rows] == [
        ("new", "contacted"),
        ("contacted", "new"),
    ]
    assert rows[0]["outcome"] == "contacted" and rows[0]["at"] == "2026-12-15T10:00:00Z"


def test_search_cost_sums_calls_and_web_searches(db: DatabaseManager, queries: Queries) -> None:
    """Contract test 20 (storage part)."""
    db.add_manual_version({}, "user")
    sid = db.create_search(1, "62", "50-249")
    for cost in (0.01, 0.02):
        db.add_llm_call(agent="hubs", model="m", input_tokens=10, output_tokens=5,
                        web_searches=2, cost_usd=cost, status="ok", search_id=sid)  # fmt: skip
    cost = queries.search_cost(sid)
    assert cost["calls"] == 2 and cost["web_searches"] == 4
    assert cost["cost_usd"] == pytest.approx(0.03)


def test_queries_connection_cannot_write(db: DatabaseManager, queries: Queries) -> None:
    with pytest.raises(sqlite3.OperationalError):
        queries._conn.execute("DELETE FROM llm_calls")
    with pytest.raises(sqlite3.OperationalError):
        queries._conn.execute("INSERT INTO exclusions (domain, at) VALUES ('x', 'y')")


def test_cache_is_the_only_deletable_data(db: DatabaseManager, queries: Queries) -> None:
    db.cache_put("k", "v", ttl_hours=-1)
    db.cache_put("fresh", "v", ttl_hours=1)
    assert db.purge_cache() == 1
    assert queries.count("cache") == 1


def test_1_manager_has_no_deletion_except_cache() -> None:
    """Contract test 1 (static part): the only DELETE statement is on the cache table."""
    source = Path("app/db/manager.py").read_text(encoding="utf-8")
    deletes = re.findall(r"DELETE\s+FROM\s+(\w+)", source, flags=re.IGNORECASE)
    assert deletes == ["cache"]
    assert not re.search(r"DROP\s+TABLE|TRUNCATE", source, flags=re.IGNORECASE)
    schema = Path("app/db/schema.sql").read_text(encoding="utf-8")
    schema = re.sub(r"--[^\n]*", "", schema)  # comments may say "deleted"
    assert not re.search(r"DELETE|DROP\s+TABLE|ON\s+DELETE\s+CASCADE", schema, re.IGNORECASE)
