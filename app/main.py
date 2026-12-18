"""Entry point: FastAPI app, listening only on the local machine (contract constraint 13)."""

from __future__ import annotations

from pathlib import Path

import uvicorn
from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles

from app.api import companies, health, manual, metrics, searches
from app.api.deps import Services
from app.api.errors import install_error_handlers
from app.api.security import install_security
from app.common.settings import Settings, load_settings

WEB_DIR = Path(__file__).resolve().parent / "web"


def create_app(services: Services | None = None, settings: Settings | None = None) -> FastAPI:
    """The app. Tests pass their own services; otherwise they are built at the first use."""
    app = FastAPI(title="ClaudeForce", docs_url=None, redoc_url=None)
    settings = settings or (services.settings if services else load_settings())
    app.state.services = services
    install_security(app, settings.server)
    install_error_handlers(app)
    app.include_router(health.router)
    app.include_router(manual.router)
    app.include_router(searches.router)
    app.include_router(companies.router)
    app.include_router(metrics.router)
    # Mounted last: the API routes above win, the dashboard files are served for the rest.
    app.mount("/", StaticFiles(directory=WEB_DIR, html=True), name="web")
    return app


def server_config(settings: Settings) -> uvicorn.Config:
    """Uvicorn configuration; the host comes from settings, which refuse non-loopback hosts."""
    return uvicorn.Config(
        create_app(settings=settings),
        host=settings.server.host,
        port=settings.server.port,
        log_level="info",
    )


def main() -> None:
    uvicorn.Server(server_config(load_settings())).run()


if __name__ == "__main__":
    main()
