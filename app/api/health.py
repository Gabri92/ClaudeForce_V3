"""Health route: the dashboard and tests use it to check the server is up."""

from __future__ import annotations

from fastapi import APIRouter

from app.version import VERSION

router = APIRouter(prefix="/api")


@router.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok", "version": VERSION}
