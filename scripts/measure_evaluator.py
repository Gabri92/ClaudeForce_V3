"""Measure the Evaluator agent on the quality set with REAL Claude (it costs money).

Run it only on request or at the end of a phase (docs/SVILUPPO.md):
    .venv\\Scripts\\python.exe scripts/measure_evaluator.py
It needs the Claude key in .env. Nothing is saved in the project database: it uses a temporary
one. It prints, for each case, the expected band and score range against the real answer, and
the average cost per evaluated company.
"""

from __future__ import annotations

import json
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from app.agents.evaluator import CompanyToEvaluate, EvaluatorAgent  # noqa: E402
from app.common.errors import ClaudeForceError  # noqa: E402
from app.common.models import ReadStatus  # noqa: E402
from app.common.settings import load_settings  # noqa: E402
from app.db.manager import DatabaseManager  # noqa: E402
from app.db.queries import Queries  # noqa: E402
from app.gateway.anthropic_backend import build_backend  # noqa: E402
from app.gateway.gateway import Gateway  # noqa: E402
from app.manual.model import load_template  # noqa: E402
from app.manual.service import FieldChange, ManualService  # noqa: E402

SET_FILE = ROOT / "tests" / "quality" / "evaluator_set.json"


def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8")  # type: ignore[union-attr]
    settings = load_settings()
    quality = json.loads(SET_FILE.read_text(encoding="utf-8"))
    with tempfile.TemporaryDirectory() as tmp:
        db = DatabaseManager(Path(tmp) / "measure.db")
        queries = Queries(db.path)
        service = ManualService(
            db,
            queries,
            lambda: "2026-12-16T10:00:00Z",
            load_template(ROOT / settings.manual.template_file),
        )
        service.create_from_template("user")
        service.update_fields(
            [FieldChange(path=p, value=v, ref="user") for p, v in quality["manual"].items()], "user"
        )
        manual = service.current()
        assert manual is not None
        agent = EvaluatorAgent(Gateway(build_backend(settings), settings, db), settings)
        total, done, hits = 0.0, 0, 0
        for case in quality["cases"]:
            company = CompanyToEvaluate(
                **case["company"],
                read_status=ReadStatus(case["read_status"]),
                site_text=case["site_text"],
            )
            try:
                result = agent.evaluate(manual, company, quality["sector"], quality["size"])
            except ClaudeForceError as exc:
                print(f"{case['name']}: ERROR {type(exc).__name__}")
                continue
            low, high = case["score_range"]
            ok = low <= result.score <= high and result.band.value == case["expected_band"]
            hits += ok
            done += 1
            total += result.llm_cost
            print(
                f"{case['name']}: score {result.score} band {result.band.value} "
                f"(expected {case['expected_band']} {low}-{high}) {'OK' if ok else 'MISS'} "
                f"cost {result.llm_cost:.5f} USD"
            )
            print(f"    {result.rationale}")
        if done:
            print(
                f"{hits}/{len(quality['cases'])} as expected; average cost {total / done:.5f} USD"
            )
        queries.close()
        db.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
