"""Grader pipeline: model verdicts -> guarded verdicts (SQUAD_BOOTSTRAP.md 3.5.2-3.5.5).

Every grader (mock or Azure) goes through `apply_guards`, so the rules below hold regardless of the model:

* evidence must be a verbatim substring of the executive's answer, else it is dropped and the credit is
  downgraded (a verdict without verifiable evidence is at most `partial`);
* the deterministic figure check runs on the evidence quote: a conflicting figure makes the point `incorrect`,
  an approximation within the stated precision is `partial`, and a point with approved figures that were not
  stated cannot be `covered`;
* false-incorrect guard: `incorrect` stands only with a figure conflict or a verbatim contradicting quote.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field

from app.adapters.protocols import Grader
from app.models import KeyPoint, PointVerdict, Verdict
from app.practice.figures import NO_FIGURES, FigureCheck, check_figures

_VERDICTS = ("covered", "partial", "missing", "incorrect")


@dataclass(frozen=True)
class GradedPoint:
    key_point_id: str
    verdict: Verdict
    evidence_quote: str = ""
    figure_check: FigureCheck = field(default=NO_FIGURES)


def _guard(kp: KeyPoint, proposed: PointVerdict | None, answer_text: str) -> GradedPoint:
    if proposed is None or proposed.verdict not in _VERDICTS or proposed.verdict == "missing":
        return GradedPoint(kp.id, "missing", "", check_figures(kp.figures, ""))
    verdict: Verdict = proposed.verdict
    quote = proposed.evidence_quote
    if not quote.strip() or quote not in answer_text:
        # No verifiable evidence: nothing here can support credit or a contradiction.
        return GradedPoint(kp.id, "partial", "", check_figures(kp.figures, ""))
    check = check_figures(kp.figures, quote)
    if check.result == "mismatch":
        verdict = "incorrect"
    elif check.result == "approximate" or check.result == "absent" and verdict == "covered":
        verdict = "partial"
    return GradedPoint(kp.id, verdict, quote, check)


def apply_guards(
    key_points: Sequence[KeyPoint], verdicts: Sequence[PointVerdict], answer_text: str
) -> list[GradedPoint]:
    """One GradedPoint per key point, in key-point order. IDs the model invented are dropped; key points it
    did not return are `missing`."""
    proposed: dict[str, PointVerdict] = {}
    for v in verdicts:
        proposed.setdefault(v.key_point_id, v)
    return [_guard(kp, proposed.get(kp.id), answer_text) for kp in key_points]


def grade_answer(grader: Grader, key_points: Sequence[KeyPoint], answer_text: str) -> list[GradedPoint]:
    return apply_guards(key_points, grader.grade(key_points, answer_text), answer_text)


def score(key_points: Sequence[KeyPoint], graded: Sequence[GradedPoint]) -> float:
    """Covered required points / required points."""
    verdicts = {g.key_point_id: g.verdict for g in graded}
    required = [kp for kp in key_points if kp.required]
    if not required:
        return 0.0
    return sum(1 for kp in required if verdicts.get(kp.id) == "covered") / len(required)
