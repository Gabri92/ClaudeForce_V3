"""The Manual: sections, template, required fields and typed field updates (ADR 0005)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from app.common.errors import ManualError
from app.common.models import Strict

RULES_SECTION = "rules"
TYPE_STR = "str"
TYPE_STR_LIST = "list[str]"
TYPE_WEIGHTS = "dict[str,int]"
TYPE_DICT_LIST = "list[dict]"
FIELD_TYPES = (TYPE_STR, TYPE_STR_LIST, TYPE_WEIGHTS, TYPE_DICT_LIST)
UNVERIFIED_TEXT = "non verificato"
DATE_LENGTH = 10  # YYYY-MM-DD, the date part of an ISO timestamp


class SourceRef(Strict):
    ref: str  # url, "user" or "default"
    on: str
    note: str = ""


class Section(Strict):
    text: str = ""
    fields: dict[str, Any] = {}
    sources: list[SourceRef] = []
    unverified: list[str] = []


class Manual(Strict):
    version: int
    sections: dict[str, Section]
    created_by: str
    created_at: str


class TemplateField(Strict):
    path: str
    type: str
    required: bool
    question: str = ""


class Limits(Strict):
    """Bounds on what an agent can put in a proposal (its text comes from outside)."""

    text_chars: int
    url_chars: int
    value_chars: int
    items: int


class Template(Strict):
    source: str
    date: str
    limits: Limits
    fields: list[TemplateField]
    sections: dict[str, Section]

    def field(self, path: str) -> TemplateField:
        for item in self.fields:
            if item.path == path:
                return item
        raise ManualError(f"Campo del Manuale sconosciuto: {path}.")

    def required(self) -> list[TemplateField]:
        return [f for f in self.fields if f.required]


def load_template(path: Path | str) -> Template:
    """Read the template file; a malformed template is an error."""
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
        template = Template.model_validate(data)
    except (OSError, ValueError) as exc:
        raise ManualError(f"cannot load the Manual template: {exc}") from exc
    for item in template.fields:
        section, _, name = item.path.partition(".")
        if item.type not in FIELD_TYPES or section not in template.sections or not name:
            raise ManualError(f"bad template field {item.path!r}")
    return template


def split_path(path: str) -> tuple[str, str]:
    section, _, name = path.partition(".")
    return section, name


def field_type(template: Template, path: str) -> str:
    """Type of a field (str, list[str], dict[str,int], list[dict]); unknown path is an error."""
    return template.field(path).type


def _is_empty(value: Any) -> bool:
    """Absent, empty, or only the words "non verificato": the value is not really there."""
    if value is None or value == "" or value == [] or value == {}:
        return True
    items = value if isinstance(value, list) else [value]
    return all(isinstance(i, str) and i.strip().lower() == UNVERIFIED_TEXT for i in items)


def is_filled(manual: Manual, path: str) -> bool:
    """True if the field has a real value that is not marked "non verificato"."""
    section_name, name = split_path(path)
    section = manual.sections.get(section_name)
    return (
        section is not None
        and name not in section.unverified
        and not _is_empty(section.fields.get(name))
    )


def missing_fields(manual: Manual, template: Template) -> list[str]:
    """Required fields that are absent, empty or marked unverified, in template order."""
    missing: list[str] = []
    for item in template.required():
        section_name, name = split_path(item.path)
        section = manual.sections.get(section_name)
        if section is None or name in section.unverified or _is_empty(section.fields.get(name)):
            missing.append(item.path)
    return missing


def check_value(type_name: str, value: Any, path: str) -> Any:
    """Return the value if it fits the field type, else raise ManualError."""
    if type_name == TYPE_STR:
        ok = isinstance(value, str)
        value = value.strip() if ok else value
    elif type_name == TYPE_DICT_LIST:
        ok = isinstance(value, list) and all(
            isinstance(v, dict) and all(isinstance(k, str) for k in v) for v in value
        )
    elif type_name == TYPE_STR_LIST:
        ok = isinstance(value, list) and all(isinstance(v, str) and v.strip() for v in value)
        value = [v.strip() for v in value] if ok else value
    else:
        ok = isinstance(value, dict) and all(
            isinstance(k, str) and isinstance(v, int) and not isinstance(v, bool)
            for k, v in value.items()
        )
    if not ok:
        raise ManualError(f"Il campo {path} richiede un valore di tipo {type_name}.")
    return value


def set_field(
    manual: Manual,
    template: Template,
    path: str,
    value: Any,
    ref: str,
    on: str,
    unverified: bool = False,
    note: str | None = None,
) -> Manual:
    """Copy of the Manual with one field set and its source added.

    The path must exist in the template and the value must fit its type.
    """
    spec = template.field(path)
    value = check_value(spec.type, value, path)
    section_name, name = split_path(path)
    updated = manual.model_copy(deep=True)
    section = updated.sections.setdefault(section_name, Section())
    section.fields[name] = value
    if unverified and name not in section.unverified:
        section.unverified.append(name)
    if not unverified and name in section.unverified:
        section.unverified.remove(name)
    section.sources.append(SourceRef(ref=ref, on=on, note=path if note is None else note))
    return updated
