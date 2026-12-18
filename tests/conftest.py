from collections.abc import Iterator
from pathlib import Path

import pytest

from app.db.manager import DatabaseManager
from app.db.queries import Queries


@pytest.fixture
def db(tmp_path: Path) -> Iterator[DatabaseManager]:
    manager = DatabaseManager(tmp_path / "test.db", clock=lambda: "2026-12-15T10:00:00Z")
    yield manager
    manager.close()


@pytest.fixture
def queries(db: DatabaseManager) -> Iterator[Queries]:
    q = Queries(db.path)
    yield q
    q.close()
