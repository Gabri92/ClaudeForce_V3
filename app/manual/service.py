"""Manual service: versions, required fields, next question, start of a search (ADR 0005)."""

from __future__ import annotations

import json
import threading
from typing import Any

from app.common.clock import Clock
from app.common.errors import ManualError, ManualIncomplete
from app.common.models import Strict
from app.db.manager import DatabaseManager, VersionConflict
from app.db.queries import Queries
from app.manual.model import (
    DATE_LENGTH,
    RULES_SECTION,
    TYPE_DICT_LIST,
    TYPE_WEIGHTS,
    Manual,
    Section,
    Template,
    check_value,
    is_filled,
    missing_fields,
    set_field,
    split_path,
)
from app.manual.proposals import (
    TYPE_KNOWN_SOURCE,
    TYPE_MANUAL_CHANGE,
    parse_payload,
    source_of,
)
from app.manual.proposals import (
    TYPE_WEIGHTS as PROPOSAL_WEIGHTS,
)

CREATORS = ("user", "manual_agent")
WEIGHTS_PATH = "criteria.weights"
KNOWN_SOURCES_PATH = "known_sources.items"
DECISIONS_PATH = "decisions.items"


class FieldChange(Strict):
    """One field to set, with its source: the unit of `update_fields`."""

    path: str
    value: Any
    ref: str
    unverified: bool = False


class VersionInfo(Strict):
    version: int
    created_by: str
    created_at: str


class ManualService:
    def __init__(
        self, db: DatabaseManager, queries: Queries, clock: Clock, template: Template
    ) -> None:
        self._db = db
        self._queries = queries
        self._clock = clock
        self._template = template
        # One writer at a time in this process: read, compute and save form one step, so two
        # edits cannot start from the same version and drop each other.
        self._lock = threading.RLock()

    @property
    def template(self) -> Template:
        return self._template

    # --- reading ------------------------------------------------------------------------------
    def current(self) -> Manual | None:
        """The latest version, or None before the first one."""
        row = self._queries.latest_manual()
        return self._from_row(row) if row else None

    def versions(self) -> list[VersionInfo]:
        return [VersionInfo(**row) for row in self._queries.manual_versions()]

    def get_version(self, number: int) -> Manual:
        row = self._queries.manual_version(number)
        if row is None:
            raise ManualError(f"La versione {number} del Manuale non esiste.")
        return self._from_row(row)

    def missing(self) -> list[str]:
        manual = self.current()
        if manual is None:
            return [f.path for f in self._template.required()]
        return missing_fields(manual, self._template)

    def next_question(self) -> tuple[str, str] | None:
        """First missing required field and its Italian question, or None when complete."""
        missing = self.missing()
        if not missing:
            return None
        return missing[0], self._template.field(missing[0]).question

    def is_complete(self) -> bool:
        return self.current() is not None and not self.missing()

    # --- writing ------------------------------------------------------------------------------
    def create_from_template(self, created_by: str) -> Manual:
        """Version 1 from the template. If a Manual already exists it is returned unchanged."""
        with self._lock:
            existing = self.current()
            if existing is not None:
                return existing
            sections = {k: v.model_copy(deep=True) for k, v in self._template.sections.items()}
            return self._save(sections, created_by)

    def update_field(
        self,
        path: str,
        value: Any,
        ref: str,
        created_by: str,
        unverified: bool = False,
        note: str | None = None,
    ) -> Manual:
        """Set one field with its source. A change that alters nothing creates no version."""
        with self._lock:
            manual = self._require_manual()
            updated = self._changed(manual, path, value, ref, unverified, note)
            if updated is None:
                return manual
            return self._save(updated.sections, created_by)

    def update_fields(
        self, changes: list[FieldChange], created_by: str, only_empty: bool = False
    ) -> Manual:
        """Apply several field changes as ONE new version, if any of them changes something.

        Every change is checked like `update_field`; if one is refused nothing is saved.
        """
        with self._lock:
            manual = self._require_manual()
            current, changed = manual, False
            for change in changes:
                if only_empty and is_filled(manual, change.path):
                    continue  # decided under the lock: a field filled meanwhile is kept
                updated = self._changed(
                    current, change.path, change.value, change.ref, change.unverified
                )
                if updated is not None:
                    current, changed = updated, True
            if not changed:
                return manual
            return self._save(current.sections, created_by)

    def _changed(
        self,
        manual: Manual,
        path: str,
        value: Any,
        ref: str,
        unverified: bool = False,
        note: str | None = None,
    ) -> Manual | None:
        """The Manual with one field set, or None if that changes nothing (not even a source)."""
        section_name = split_path(path)[0]
        if section_name == RULES_SECTION:
            raise ManualError("La sezione «Regole» è fissata dall'app e non si modifica.")
        if self._template.field(path).type == TYPE_WEIGHTS:
            self._check_weights(path, value)
        on = self._clock()[:DATE_LENGTH]
        updated = set_field(manual, self._template, path, value, ref, on, unverified, note)
        # A new value or a new source is a change; the same value with a known source is not.
        known_source = any(s.ref == ref for s in manual.sections[section_name].sources)
        if self._same_content(manual, updated) and known_source:
            return None
        return updated

    def _check_weights(self, path: str, value: Any) -> None:
        """Weights are not negative and add up to the total of the template defaults."""
        section_name, name = split_path(path)
        total = sum(self._template.sections[section_name].fields[name].values())
        if not isinstance(value, dict) or any(
            not isinstance(v, int) or isinstance(v, bool) or v < 0 for v in value.values()
        ):
            raise ManualError(f"Il campo {path} richiede pesi interi e non negativi.")
        if sum(value.values()) != total:
            raise ManualError(f"I pesi di {path} devono sommare a {total}.")

    def update_text(self, section: str, text: str, created_by: str) -> Manual:
        with self._lock:
            manual = self._require_manual()
            if section == RULES_SECTION:
                raise ManualError("La sezione «Regole» è fissata dall'app e non si modifica.")
            if section not in self._template.sections:
                raise ManualError(f"Sezione del Manuale sconosciuta: {section}.")
            if not isinstance(text, str):
                raise ManualError("Il testo di una sezione deve essere una stringa.")
            text = text.strip()
            sections = {k: v.model_copy(deep=True) for k, v in manual.sections.items()}
            target = sections.setdefault(section, Section())
            if target.text == text:
                return manual
            target.text = text
            return self._save(sections, created_by)

    # --- proposals: an agent proposes, only the user's confirmation changes the Manual -------
    def propose(self, type_name: str, payload: dict[str, Any]) -> int:
        """Validate and store a pending proposal. The Manual is not touched."""
        with self._lock:
            parsed = parse_payload(type_name, payload, self._template.limits)
            self._check_applicable(type_name, parsed)
            return self._db.add_proposal(type_name, parsed.model_dump())

    def pending_proposals(self) -> list[dict[str, Any]]:
        return self._queries.proposals("pending")

    def confirm_proposal(self, proposal_id: int) -> Manual:
        """Apply a pending proposal as one new version made by the user, then mark it."""
        with self._lock:
            row = self._pending(proposal_id)
            parsed = parse_payload(row["type"], row["payload"], self._template.limits)
            manual = self._require_manual()
            updated = self._build(manual, row["type"], parsed, f"proposal {proposal_id}")
            if updated is None:
                raise ManualError(f"La proposta {proposal_id} non cambierebbe nulla nel Manuale.")
            try:
                # The proposal is marked and the version saved in one transaction: no half state.
                version = self._db.confirm_proposal_with_version(
                    proposal_id, self._content(updated.sections), "user", manual.version
                )
            except VersionConflict as exc:
                raise ManualError("Il Manuale è cambiato nel frattempo: riprova.") from exc
            if version is None:
                raise ManualError(f"La proposta {proposal_id} è già stata decisa.")
            return self.get_version(version)

    def reject_proposal(self, proposal_id: int) -> None:
        with self._lock:
            self._pending(proposal_id)
            if not self._db.decide_proposal(proposal_id, "rejected"):
                raise ManualError(f"La proposta {proposal_id} è già stata decisa.")

    def _pending(self, proposal_id: int) -> dict[str, Any]:
        row = self._queries.proposal(proposal_id)
        if row is None:
            raise ManualError(f"La proposta {proposal_id} non esiste.")
        if row["status"] != "pending":
            raise ManualError(f"La proposta {proposal_id} è già stata decisa ({row['status']}).")
        return row

    def _check_applicable(self, type_name: str, parsed: Any) -> None:
        """Refuse at propose time what could never be applied (rules, bad type, bad weights)."""
        if type_name == TYPE_MANUAL_CHANGE:
            section_name = split_path(parsed.path)[0]
            if section_name == RULES_SECTION:
                raise ManualError("La sezione «Regole» è fissata dall'app e non si modifica.")
            spec = self._template.field(parsed.path)
            if spec.type == TYPE_DICT_LIST:
                raise ManualError("Le liste di voci cambiano solo con le loro proposte.")
            check_value(spec.type, parsed.value, parsed.path)
            if spec.type == TYPE_WEIGHTS:
                self._check_weights(parsed.path, parsed.value)
        elif type_name == PROPOSAL_WEIGHTS:
            self._check_weights(WEIGHTS_PATH, parsed.weights)

    def _build(self, manual: Manual, type_name: str, parsed: Any, note: str) -> Manual | None:
        """The Manual with the proposal applied, or None if it would change nothing."""
        ref = source_of(parsed)
        if type_name == TYPE_MANUAL_CHANGE:
            return self._changed(manual, parsed.path, parsed.value, ref, note=note)
        if type_name == PROPOSAL_WEIGHTS:
            return self._changed(manual, WEIGHTS_PATH, parsed.weights, ref, note=note)
        if type_name == TYPE_KNOWN_SOURCE:
            path, item = KNOWN_SOURCES_PATH, parsed.model_dump()
        else:
            path = DECISIONS_PATH
            item = {"on": parsed.on, "text": parsed.text}
        current = manual.sections[split_path(path)[0]].fields.get(split_path(path)[1], [])
        if len(current) >= self._template.limits.items:
            raise ManualError(f"{path} contiene già il massimo di voci consentito.")
        return self._changed(manual, path, [*current, item], ref, note=note)

    def start_search(self, sector: str, size: str) -> int:
        """Create a search only when every required field is filled."""
        with self._lock:
            manual = self.current()
            if manual is None:
                raise ManualIncomplete([f.path for f in self._template.required()])
            missing = missing_fields(manual, self._template)
            if missing:
                raise ManualIncomplete(missing)
            if not sector.strip() or not size.strip():
                raise ManualError("Per cercare servono un settore e una taglia.")
            return self._db.create_search(manual.version, sector.strip(), size.strip())

    # --- internals ----------------------------------------------------------------------------
    def _require_manual(self) -> Manual:
        manual = self.current()
        if manual is None:
            raise ManualError("Il Manuale non esiste ancora: crealo dal template.")
        return manual

    @staticmethod
    def _same_content(old: Manual, new: Manual) -> bool:
        """True when values are equal: a changed source log alone makes no new version."""
        without_sources = {k: v.model_copy(update={"sources": []}) for k, v in new.sections.items()}
        return without_sources == {
            k: v.model_copy(update={"sources": []}) for k, v in old.sections.items()
        }

    def _save(self, sections: dict[str, Section], created_by: str) -> Manual:
        """Save a new version, always re-imposing the fixed rules."""
        if created_by not in CREATORS:
            raise ManualError(f"unknown author {created_by!r}")
        version = self._db.add_manual_version(self._content(sections), created_by)
        return self.get_version(version)

    def _content(self, sections: dict[str, Section]) -> dict[str, Any]:
        """Content to store: the fixed rules are always put back."""
        sections[RULES_SECTION] = self._template.sections[RULES_SECTION].model_copy(deep=True)
        return {"sections": {k: v.model_dump() for k, v in sections.items()}}

    @staticmethod
    def _from_row(row: dict[str, Any]) -> Manual:
        content = json.loads(row["content"])
        return Manual(
            version=row["version"],
            sections={k: Section(**v) for k, v in content["sections"].items()},
            created_by=row["created_by"],
            created_at=row["created_at"],
        )
