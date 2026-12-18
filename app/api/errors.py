"""Errors of the API: each kind of error becomes one fixed Italian answer.

Raw text from the model, the web or the key never reaches a response (contract tests 13, 17).
"""

from __future__ import annotations

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

from app.common.errors import (
    ConfigError,
    GatewayError,
    ManualError,
    ManualIncomplete,
    SchemaViolation,
    SearchError,
)

MSG_BAD_ANSWER = "L'agente non ha dato una risposta valida. Riprova."
MSG_CONFIG = "Configurazione mancante."
MSG_BAD_REQUEST = "Richiesta non valida: controlla i dati inviati."
SEARCH_STATUS = {
    "not_found": 404,
    "conflict": 409,
    "unavailable": 503,
    "upstream": 502,
    "invalid": 422,
    "bad_choice": 400,
}
MSG_INCOMPLETE = "Il Manuale è incompleto: mancano alcuni campi obbligatori."


def install_error_handlers(app: FastAPI) -> None:
    app.add_exception_handler(ManualError, _manual_error)
    app.add_exception_handler(ManualIncomplete, _incomplete)
    app.add_exception_handler(SearchError, _search_error)
    app.add_exception_handler(SchemaViolation, _bad_answer)
    app.add_exception_handler(GatewayError, _bad_answer)
    app.add_exception_handler(ConfigError, _config)
    app.add_exception_handler(RequestValidationError, _bad_request)


def _manual_error(request: Request, exc: ManualError) -> JSONResponse:
    # The message is written by the Manual modules for the user; it holds no secret.
    return JSONResponse({"detail": str(exc)}, status_code=422)


def _search_error(request: Request, exc: SearchError) -> JSONResponse:
    # Written by the search service for the user (Italian); it holds no secret.
    return JSONResponse({"detail": str(exc)}, status_code=SEARCH_STATUS.get(exc.kind, 422))


def _incomplete(request: Request, exc: ManualIncomplete) -> JSONResponse:
    return JSONResponse({"detail": MSG_INCOMPLETE, "missing": exc.missing}, status_code=409)


def _bad_answer(request: Request, exc: Exception) -> JSONResponse:
    return JSONResponse({"detail": MSG_BAD_ANSWER}, status_code=502)


def _config(request: Request, exc: ConfigError) -> JSONResponse:
    return JSONResponse({"detail": MSG_CONFIG}, status_code=503)


def _bad_request(request: Request, exc: RequestValidationError) -> JSONResponse:
    # Pydantic errors echo the input (a whole PDF, for instance): only a fixed message is sent.
    return JSONResponse({"detail": MSG_BAD_REQUEST}, status_code=422)
