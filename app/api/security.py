"""Protection of the local API: only loopback host names, a header on every change, a size cap.

The server listens on 127.0.0.1, but the user's browser can still be made to call it from another
page (cross-site form posts, DNS rebinding). Constraint 11 needs the confirm routes to be reached
only by the dashboard.
"""

from __future__ import annotations

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from starlette.middleware.trustedhost import TrustedHostMiddleware

from app.common.settings import ServerSettings

CLIENT_HEADER = "x-claudeforce"
CLIENT_HEADER_VALUE = "1"
SAFE_METHODS = ("GET", "HEAD", "OPTIONS")
MSG_FORBIDDEN = "Richiesta non consentita: usa la dashboard di ClaudeForce."
MSG_TOO_BIG = "La richiesta è troppo grande."


def install_security(app: FastAPI, server: ServerSettings) -> None:
    max_body = server.max_body_bytes

    @app.middleware("http")
    async def guard(request: Request, call_next):  # type: ignore[no-untyped-def]
        if request.method not in SAFE_METHODS:
            if request.headers.get(CLIENT_HEADER) != CLIENT_HEADER_VALUE:
                return JSONResponse({"detail": MSG_FORBIDDEN}, status_code=403)
            length = request.headers.get("content-length")
            chunked = "transfer-encoding" in request.headers
            if chunked or (length is not None and (not length.isdigit() or int(length) > max_body)):
                return JSONResponse({"detail": MSG_TOO_BIG}, status_code=413)
        return await call_next(request)

    # Added last, so it runs first: a request for another host name never reaches the routes.
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=server.loopback_hosts)
