"""Manual model: template, required fields, typed field updates."""

from pathlib import Path

import pytest

from app.common.errors import ManualError
from app.common.settings import ROOT
from app.manual.model import (
    Manual,
    Section,
    Template,
    field_type,
    load_template,
    missing_fields,
    set_field,
)

REQUIRED = [
    "profile.skills",
    "offer.services",
    "ideal_client.sectors",
    "ideal_client.size",
    "zones.countries",
]
SECTIONS = [
    "profile", "offer", "ideal_client", "zones", "known_sources", "criteria",
    "need_signals", "rules", "decisions",
]  # fmt: skip


@pytest.fixture
def template() -> Template:
    return load_template(ROOT / "reference" / "manual_template.json")


def empty_manual(template: Template) -> Manual:
    sections = {k: v.model_copy(deep=True) for k, v in template.sections.items()}
    return Manual(version=1, sections=sections, created_by="user", created_at="t")


def test_template_has_nine_sections_and_required_fields_in_order(template: Template) -> None:
    assert list(template.sections) == SECTIONS
    assert [f.path for f in template.required()] == REQUIRED
    assert template.date == "15/12/2026"
    assert all(f.question for f in template.required())


def test_template_defaults(template: Template) -> None:
    weights = template.sections["criteria"].fields["weights"]
    assert sum(weights.values()) == 100  # noqa: PLR2004
    assert template.sections["criteria"].sources[0].ref == "default"
    assert template.sections["need_signals"].fields["items"]
    assert "LinkedIn" in template.sections["rules"].text


def test_bad_template_is_an_error(tmp_path: Path) -> None:
    bad = tmp_path / "t.json"
    bad.write_text("{not json", encoding="utf-8")
    with pytest.raises(ManualError):
        load_template(bad)


def test_empty_manual_misses_every_required_field(template: Template) -> None:
    assert missing_fields(empty_manual(template), template) == REQUIRED


def test_set_field_fills_and_records_source(template: Template) -> None:
    manual = set_field(empty_manual(template), template, "ideal_client.size", "50-249", "user", "d")
    assert manual.sections["ideal_client"].fields["size"] == "50-249"
    assert manual.sections["ideal_client"].sources[0].ref == "user"
    assert "ideal_client.size" not in missing_fields(manual, template)


def test_unverified_field_counts_as_missing(template: Template) -> None:
    manual = set_field(
        empty_manual(template), template, "profile.skills", ["python"], "user", "d", unverified=True
    )
    assert "profile.skills" in missing_fields(manual, template)
    manual = set_field(manual, template, "profile.skills", ["python"], "user", "d")
    assert "profile.skills" not in missing_fields(manual, template)


def test_empty_values_count_as_missing(template: Template) -> None:
    manual = empty_manual(template)
    manual.sections["profile"] = Section(fields={"skills": []})
    manual.sections["ideal_client"] = Section(fields={"size": ""})
    assert "profile.skills" in missing_fields(manual, template)
    assert "ideal_client.size" in missing_fields(manual, template)


@pytest.mark.parametrize(
    ("path", "value"),
    [
        ("profile.skills", "python"),
        ("profile.skills", [1, 2]),
        ("ideal_client.size", ["50"]),
        ("criteria.weights", {"sector": "high"}),
        ("criteria.weights", {"sector": True}),
    ],
)
def test_wrong_type_is_refused(template: Template, path: str, value: object) -> None:
    with pytest.raises(ManualError):
        set_field(empty_manual(template), template, path, value, "user", "d")


def test_unknown_field_is_refused(template: Template) -> None:
    with pytest.raises(ManualError):
        set_field(empty_manual(template), template, "profile.nonsense", "x", "user", "d")
    with pytest.raises(ManualError):
        field_type(template, "nope.nope")


def test_field_type(template: Template) -> None:
    assert field_type(template, "profile.skills") == "list[str]"
    assert field_type(template, "ideal_client.size") == "str"
