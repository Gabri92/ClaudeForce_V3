"""Data formats shared by modules and agents (see docs/CONVENZIONI.md).

Agent outputs are validated against these models: anything out of schema is an error.
"""

from __future__ import annotations

from enum import StrEnum

from pydantic import BaseModel, ConfigDict, Field

from app.common.settings import BandSettings


class Strict(BaseModel):
    """Base of every model: unknown fields are errors."""

    model_config = ConfigDict(extra="forbid")


class Band(StrEnum):
    HIGH = "high"
    MEDIUM = "medium"
    LOW = "low"
    MINIMAL = "minimal"


class CompanyStatus(StrEnum):
    NEW = "new"
    TO_EVALUATE = "to_evaluate"
    CONTACTED = "contacted"
    ARCHIVED = "archived"
    EXCLUDED = "excluded"
    CONTACT_MISSING = "contact_missing"


class Outcome(StrEnum):
    CONTACTED = "contacted"
    REPLIED = "replied"
    CLIENT = "client"


class Verdict(StrEnum):
    FIT = "fit"
    NOT_FIT = "not_fit"


class ReadStatus(StrEnum):
    OK = "ok"
    BLOCKED_BY_ROBOTS = "blocked_by_robots"
    BLOCKED_BY_LIST = "blocked_by_list"
    UNREACHABLE = "unreachable"
    ERROR = "error"


def band_for_score(score: int, bands: BandSettings) -> Band:
    """Band of a 0-100 score. Scores below low_min are minimal, never discarded."""
    if score >= bands.high_min:
        return Band.HIGH
    if score >= bands.medium_min:
        return Band.MEDIUM
    if score >= bands.low_min:
        return Band.LOW
    return Band.MINIMAL


class SourceLink(Strict):
    url: str
    title: str = ""


class Zone(Strict):
    name: str
    country: str
    reason: str
    sources: list[SourceLink] = Field(min_length=1)
    estimated_companies: int | None = None


class FoundCompany(Strict):
    name: str
    website: str
    city: str
    country: str
    zone: str
    source_url: str
    sector_hint: str = ""
    size_hint: str = "unknown"


class Contact(Strict):
    type: str  # email | phone | form | linkedin_page
    value: str
    page: str


class CompanyReport(Strict):
    company: FoundCompany
    sources: list[str]
    contacts: list[Contact]
    site_summary: str
    read_status: ReadStatus
    pages_date: str


class CriterionScore(Strict):
    name: str
    value: int = Field(ge=0, le=100)


class Evaluation(Strict):
    score: int = Field(ge=0, le=100)
    band: Band
    criteria: list[CriterionScore]
    rationale: str
    prompt_version: str
    model: str
    llm_cost: float = 0.0
