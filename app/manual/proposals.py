"""Payloads of the proposals an agent can make on the Manual (contract constraint 11)."""

from __future__ import annotations

import json
from datetime import date
from typing import Any
from urllib.parse import urlsplit

from pydantic import ValidationError

from app.common.errors import ManualError
from app.common.models import Strict
from app.manual.model import Limits

TYPE_MANUAL_CHANGE = "manual_change"
TYPE_KNOWN_SOURCE = "known_source"
TYPE_DECISION = "decision"
TYPE_WEIGHTS = "weights"
URL_PREFIXES = ("http://", "https://")


class ManualChange(Strict):
    path: str
    value: Any
    reason: str
    source_ref: str


class KnownSource(Strict):
    url: str
    zone: str
    checked_on: str
    reading_allowed: bool


class Decision(Strict):
    on: str
    text: str
    source_ref: str


class Weights(Strict):
    weights: dict[str, int]
    source_ref: str


PAYLOADS: dict[str, type[Strict]] = {
    TYPE_MANUAL_CHANGE: ManualChange,
    TYPE_KNOWN_SOURCE: KnownSource,
    TYPE_DECISION: Decision,
    TYPE_WEIGHTS: Weights,
}


def parse_payload(type_name: str, payload: dict[str, Any], limits: Limits) -> Strict:
    """Validate a payload, its source link and its size; anything else is a ManualError."""
    model = PAYLOADS.get(type_name)
    if model is None:
        raise ManualError(f"unknown proposal type {type_name!r}")
    try:
        parsed = model.model_validate(payload)
    except ValidationError as exc:
        raise ManualError(f"bad {type_name} proposal: {exc}") from exc
    _check_url(source_of(parsed), limits)
    for name, value in parsed.model_dump().items():
        if isinstance(value, str) and len(value) > limits.text_chars and name != "url":
            raise ManualError(f"{name!r} of a {type_name} proposal is too long")
    if len(json.dumps(parsed.model_dump(), default=str)) > limits.value_chars:
        raise ManualError(f"a {type_name} proposal is too big")
    for name in ("on", "checked_on"):
        if hasattr(parsed, name):
            _check_date(getattr(parsed, name))
    return parsed


def _check_url(url: str, limits: Limits) -> None:
    parts = urlsplit(url)
    ok = (
        url.startswith(URL_PREFIXES)
        and bool(parts.netloc)
        and len(url) <= limits.url_chars
        and not any(c.isspace() for c in url)
    )
    if not ok:
        raise ManualError("a proposal needs the link of its source (a valid http or https address)")


def _check_date(value: str) -> None:
    try:
        date.fromisoformat(value)
    except ValueError:
        raise ManualError(f"{value!r} is not a date (YYYY-MM-DD)") from None


def source_of(parsed: Strict) -> str:
    """The source link of a proposal: the url itself for a known source."""
    if isinstance(parsed, KnownSource):
        return parsed.url
    return str(getattr(parsed, "source_ref", ""))
