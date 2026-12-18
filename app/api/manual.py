"""Manual routes: read and edit the Manual, fill it from a profile, answer, proposals.

The routes only call the services: no logic lives here (STRUTTURA.md, rule 6).
"""

from __future__ import annotations

import base64
import binascii
import json
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import Field

from app.api.deps import Services, get_services
from app.common.errors import MSG_NO_AGENT, ManualError
from app.common.models import Strict
from app.manual.agent import ManualAgent
from app.manual.profile_input import ProfileSource

router = APIRouter(prefix="/api")
ServicesDep = Annotated[Services, Depends(get_services)]
USER = "user"
PATH_CHARS = 100
MSG_BAD_PDF = "Il PDF non è valido: il file non è in formato base64."


class FieldIn(Strict):
    path: str = Field(min_length=1, max_length=PATH_CHARS)
    value: Any


class TextIn(Strict):
    text: str


class ProfileIn(Strict):
    kind: Literal["text", "url", "pdf"]
    data: str


class AnswerIn(Strict):
    path: str = Field(min_length=1, max_length=PATH_CHARS)
    text: str


def manual_state(services: Services) -> dict[str, Any]:
    """What the dashboard shows: the Manual, what is missing, the next question, if complete."""
    manual = services.manual.current()
    missing = services.manual.missing()
    question = services.manual.next_question()
    return {
        "manual": manual.model_dump() if manual else None,
        "missing": missing,
        "next_question": {"path": question[0], "question": question[1]} if question else None,
        "complete": manual is not None and not missing,
    }


def _agent(services: Services) -> ManualAgent:
    if services.agent is None:
        raise HTTPException(status_code=503, detail=MSG_NO_AGENT)
    return services.agent


def _profile_source(body: ProfileIn) -> ProfileSource:
    if body.kind != "pdf":
        return ProfileSource(body.kind, body.data)
    try:
        # validate=True refuses anything that is not base64; the size is checked by the agent
        # on the decoded bytes (profile.max_pdf_bytes), before any model call.
        return ProfileSource("pdf", base64.b64decode(body.data, validate=True))
    except (binascii.Error, ValueError) as exc:
        raise ManualError(MSG_BAD_PDF) from exc


def _check_size(text: str, limit: int) -> None:
    if len(text) > limit:
        raise ManualError(f"Il testo è troppo lungo (massimo {limit} caratteri).")


@router.get("/manual")
def get_manual(services: ServicesDep) -> dict[str, Any]:
    return manual_state(services)


@router.post("/manual")
def create_manual(services: ServicesDep) -> dict[str, Any]:
    services.manual.create_from_template(USER)
    return manual_state(services)


@router.get("/manual/versions")
def list_versions(services: ServicesDep) -> list[dict[str, Any]]:
    return [version.model_dump() for version in services.manual.versions()]


@router.get("/manual/versions/{number}")
def get_version(number: int, services: ServicesDep) -> dict[str, Any]:
    try:
        return services.manual.get_version(number).model_dump()
    except ManualError as exc:
        raise HTTPException(status_code=404, detail="Versione del Manuale non trovata.") from exc


@router.put("/manual/fields")
def update_field(body: FieldIn, services: ServicesDep) -> dict[str, Any]:
    limit = services.manual.template.limits.value_chars
    _check_size(json.dumps(body.value, ensure_ascii=False, default=str), limit)
    services.manual.update_field(body.path, body.value, USER, USER)
    return manual_state(services)


@router.put("/manual/sections/{section}/text")
def update_section_text(section: str, body: TextIn, services: ServicesDep) -> dict[str, Any]:
    _check_size(body.text, services.manual.template.limits.text_chars)
    services.manual.update_text(section, body.text, USER)
    return manual_state(services)


@router.post("/manual/profile")
def fill_from_profile(body: ProfileIn, services: ServicesDep) -> dict[str, Any]:
    agent = _agent(services)
    agent.build_from_profile(_profile_source(body))
    return manual_state(services)


@router.post("/manual/answer")
def answer(body: AnswerIn, services: ServicesDep) -> dict[str, Any]:
    agent = _agent(services)
    agent.answer(body.path, body.text)
    return manual_state(services)


@router.get("/manual/proposals")
def pending_proposals(services: ServicesDep) -> list[dict[str, Any]]:
    return services.manual.pending_proposals()


@router.post("/proposals/{proposal_id}/confirm")
def confirm_proposal(proposal_id: int, services: ServicesDep) -> dict[str, Any]:
    services.manual.confirm_proposal(proposal_id)
    return manual_state(services)


@router.post("/proposals/{proposal_id}/reject")
def reject_proposal(proposal_id: int, services: ServicesDep) -> dict[str, Any]:
    services.manual.reject_proposal(proposal_id)
    return manual_state(services)
