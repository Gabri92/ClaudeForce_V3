"""Manual agent: fills the Manual from a profile and turns one answer into one field value.

All model calls go through the Gateway. The agent never writes to the database itself: it
changes the Manual only through ManualService, in one version per step.
"""

from __future__ import annotations

import logging
import re
from typing import Any

from pydantic import Field

from app.agents.prompts import (
    ANSWER_REQUEST,
    FILL_REQUEST,
    MANUAL_ANSWER_SYSTEM,
    MANUAL_FILL_SYSTEM,
)
from app.common.errors import ManualError
from app.common.models import Strict
from app.common.settings import Settings
from app.gateway.gateway import Gateway
from app.gateway.types import LLMRequest
from app.manual.model import (
    RULES_SECTION,
    TYPE_STR,
    TYPE_STR_LIST,
    Manual,
    check_value,
    is_filled,
    split_path,
)
from app.manual.profile_input import ProfileSource, extract_profile_text
from app.manual.service import FieldChange, ManualService
from app.reader.reader import PageReader

log = logging.getLogger(__name__)

AGENT_NAME = "manual"
CREATED_BY = "manual_agent"
USER_REF = "user"
# Lists of items and weights change only through proposals the user confirms (constraint 11).
FILLABLE_TYPES = (TYPE_STR, TYPE_STR_LIST)


class FieldUpdate(Strict):
    path: str
    value: Any
    unverified: bool = False
    evidence: str = ""


class ManualFill(Strict):
    updates: list[FieldUpdate] = Field(default_factory=list)


class FieldValue(Strict):
    value: Any = None
    understood: bool = False


class ManualAgent:
    def __init__(
        self, gateway: Gateway, service: ManualService, reader: PageReader, settings: Settings
    ) -> None:
        self._gateway = gateway
        self._service = service
        self._reader = reader
        self._settings = settings
        self.last_dropped = 0  # updates of the last fill that were refused, never applied

    # --- fill from a profile ------------------------------------------------------------------
    def build_from_profile(self, source: ProfileSource) -> Manual:
        """Fill the Manual from a profile: one model call, one new version at most."""
        profile = extract_profile_text(source, self._reader, self._settings)
        template = self._service.template
        allowed = {f.path: f.type for f in template.fields if f.type in FILLABLE_TYPES}
        fields = "\n".join(f"- {path} ({kind})" for path, kind in allowed.items())
        result = self._gateway.run(
            LLMRequest(
                agent=AGENT_NAME,
                system=MANUAL_FILL_SYSTEM,
                prompt=FILL_REQUEST.format(fields=fields),
                external=[profile.text],
            ),
            ManualFill,
        )
        # The model answered: only now the Manual is created (a failed call leaves no empty v1).
        manual = self._service.create_from_template(CREATED_BY)
        seen = _normalize(profile.text)
        changes: dict[str, FieldChange] = {}
        dropped = 0
        for update in result.data.updates:
            value = self._fitting(update.path, update.value, allowed)
            # A profile only fills what is empty: a value the user already has is never replaced.
            if value is None or is_filled(manual, update.path):
                dropped += 1
                continue
            evidence = _normalize(update.evidence)
            unverified = update.unverified or not evidence or evidence not in seen
            changes[update.path] = FieldChange(
                path=update.path, value=value, ref=profile.ref, unverified=unverified
            )
        self.last_dropped = dropped
        if dropped:
            # Only a count: the refused content is untrusted text and stays out of the log.
            log.warning("manual agent: %d update(s) refused and not applied", dropped)
        return self._service.update_fields(list(changes.values()), CREATED_BY, only_empty=True)

    def _fitting(self, path: str, value: Any, allowed: dict[str, str]) -> Any | None:
        """The value if it can go in that field, else None (the update is refused)."""
        if path not in allowed or split_path(path)[0] == RULES_SECTION:
            return None
        try:
            value = check_value(allowed[path], value, path)
        except ManualError:
            return None
        limits = self._service.template.limits
        if allowed[path] == TYPE_STR_LIST:
            fits = len(value) <= limits.items and all(len(v) <= limits.value_chars for v in value)
        else:
            fits = len(value) <= limits.value_chars
        return value if fits and value else None

    # --- answer to a question -----------------------------------------------------------------
    def answer(self, path: str, text: str) -> Manual:
        """Turn the user's free answer into the value of one missing required field."""
        if path not in self._service.missing():
            raise ManualError("Questo campo non è tra quelli ancora da compilare.")
        text = text.strip()
        if not text:
            raise ManualError("La risposta è vuota: scrivi qualcosa.")
        if len(text) > self._settings.profile.max_answer_chars:
            raise ManualError(
                f"La risposta è troppo lunga (massimo {self._settings.profile.max_answer_chars} "
                "caratteri): accorciala."
            )
        spec = self._service.template.field(path)
        if spec.type not in FILLABLE_TYPES:
            raise ManualError("Questo campo non si compila con una risposta libera.")
        result = self._gateway.run(
            LLMRequest(
                agent=AGENT_NAME,
                system=MANUAL_ANSWER_SYSTEM,
                prompt=ANSWER_REQUEST.format(path=path, type=spec.type, question=spec.question),
                external=[text],
            ),
            FieldValue,
        )
        value = result.data.value if result.data.understood else None
        value = self._fitting(path, value, {path: spec.type})
        if value is None:
            raise ManualError("Non ho capito la risposta: riformulala in modo più chiaro.")
        return self._service.update_field(path, value, USER_REF, CREATED_BY)

    def next_question(self) -> tuple[str, str] | None:
        return self._service.next_question()


def _normalize(text: str) -> str:
    """Lower case with single spaces, to look for a quoted evidence in the profile text."""
    return re.sub(r"\s+", " ", text).strip().lower()
