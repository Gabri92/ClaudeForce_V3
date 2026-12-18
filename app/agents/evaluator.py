"""Evaluator agent: scores ONE company against the Manual. It has no tools.

One call to Claude through the Gateway, on the Manual (profile, offer, ideal client, criteria,
signals of need) and on the text of the company's site, which the caller already read through
the Page Reader. The site text and every company value are untrusted: they enter the prompt only
between the Gateway delimiters (contract constraint 12). The answer is validated against a
schema; an answer out of schema is an error recorded by the Gateway, never a result (test 17).

The model only scores each criterion (0-100). The final score is the weighted mean of the
criteria with the weights of the Manual, computed here, and the band comes from the thresholds
of config.toml, so the numbers never depend on the model's own arithmetic. A criterion the model
leaves out is left out of the mean; unknown criteria are ignored. The agent never writes to the
database.
"""

from __future__ import annotations

from dataclasses import dataclass

from pydantic import field_validator

from app.agents.prompts import EVALUATOR_PROMPT_VERSION, EVALUATOR_REQUEST, EVALUATOR_SYSTEM
from app.common.errors import ConfigError
from app.common.models import CriterionScore, Evaluation, ReadStatus, Strict, band_for_score
from app.common.settings import Settings
from app.gateway.gateway import Gateway
from app.gateway.types import LLMRequest
from app.manual.model import Manual

AGENT_NAME = "evaluator"
NONE_TEXT = "none"
NO_SITE_TEXT = "No site text is available for this company."
MAX_CRITERION_NAME = 40


class EvaluatorOutput(Strict):
    criteria: list[CriterionScore]
    rationale: str


@dataclass(frozen=True)
class CompanyToEvaluate:
    """What the Evaluator knows of a company: the list data and the site text already read."""

    name: str
    website: str
    city: str
    country: str
    read_status: ReadStatus
    site_text: str = ""


def _one_line(value: object, limit: int) -> str:
    """A short one-line text from a string or a list of strings; 'none' if empty."""
    items = value if isinstance(value, list) else [value]
    parts = [" ".join(str(v).split()) for v in items if v is not None]
    text = ", ".join(p for p in parts if p)
    return text[:limit] if text else NONE_TEXT


def _output_schema(names: frozenset[str]) -> type[EvaluatorOutput]:
    """The answer schema for the criteria of this Manual: at least one known criterion."""

    class Output(EvaluatorOutput):
        @field_validator("criteria")
        @classmethod
        def _known(cls, criteria: list[CriterionScore]) -> list[CriterionScore]:
            if not any(c.name in names for c in criteria):
                raise ValueError("no known criterion")
            return criteria

    return Output


class EvaluatorAgent:
    def __init__(self, gateway: Gateway, settings: Settings) -> None:
        self._gateway = gateway
        self._settings = settings

    def evaluate(
        self,
        manual: Manual,
        company: CompanyToEvaluate,
        sector: str,
        size: str,
        search_id: int | None = None,
    ) -> Evaluation:
        """Score a company. A GatewayError or SchemaViolation propagates to the caller."""
        cfg = self._settings.evaluator
        weights = self._weights(manual)
        result = self._gateway.run(
            LLMRequest(
                agent=AGENT_NAME,
                system=EVALUATOR_SYSTEM,
                prompt=EVALUATOR_REQUEST.format(criteria=", ".join(weights)),
                external=[self._context(manual, company, sector, size), self._site(company)],
                model=cfg.model,
                max_tokens=cfg.max_tokens,
                search_id=search_id,
            ),
            _output_schema(frozenset(weights)),
        )
        scores: dict[str, int] = {}
        for item in result.data.criteria:
            if item.name in weights and item.name not in scores:
                scores[item.name] = item.value
        total = sum(weights[name] for name in scores)
        score = int(sum(weights[n] * v for n, v in scores.items()) / total + 0.5)
        return Evaluation(
            score=score,
            band=band_for_score(score, self._settings.bands),
            criteria=[CriterionScore(name=n, value=v) for n, v in scores.items()],
            rationale=" ".join(result.data.rationale.split())[: cfg.max_rationale_chars],
            prompt_version=EVALUATOR_PROMPT_VERSION,
            model=result.model,
            llm_cost=result.cost_usd,
        )

    # --- context ------------------------------------------------------------------------------
    @staticmethod
    def _weights(manual: Manual) -> dict[str, int]:
        """The criteria of the Manual with a positive weight (names kept short)."""
        section = manual.sections.get("criteria")
        raw = section.fields.get("weights") if section else None
        weights = {
            name[:MAX_CRITERION_NAME]: weight
            for name, weight in (raw if isinstance(raw, dict) else {}).items()
            if isinstance(name, str) and isinstance(weight, int) and weight > 0
        }
        if not weights:
            raise ConfigError("the Manual has no criteria weights to evaluate with")
        return weights

    def _context(self, manual: Manual, company: CompanyToEvaluate, sector: str, size: str) -> str:
        """The freelance and the company as `key: value` lines (delimited by the Gateway)."""

        def field(section: str, name: str) -> object:
            found = manual.sections.get(section)
            return found.fields.get(name) if found else None

        limit = self._settings.evaluator.max_context_chars
        lines = {
            "freelance skills": field("profile", "skills"),
            "freelance summary": field("profile", "summary"),
            "freelance services": field("offer", "services"),
            "ideal client sectors": field("ideal_client", "sectors"),
            "ideal client size": field("ideal_client", "size"),
            "ideal client, to avoid": field("ideal_client", "avoid"),
            "signs of need": field("need_signals", "items"),
            "search sector": sector,
            "search size": size,
            "company": company.name,
            "city": company.city,
            "country": company.country,
            "website": company.website,
            "site": "read" if company.read_status is ReadStatus.OK else "not read",
        }
        return "\n".join(f"{key}: {_one_line(value, limit)}" for key, value in lines.items())

    @staticmethod
    def _site(company: CompanyToEvaluate) -> str:
        return company.site_text.strip() or NO_SITE_TEXT
