"""Grader pipeline: model verdicts -> guarded verdicts (SQUAD_BOOTSTRAP.md 3.5.2-3.5.5).

Every grader (mock or Azure) goes through `apply_guards`, so the rules below hold regardless of the model:

* evidence must be a verbatim substring of the executive's answer, else it is dropped and the credit is
  downgraded (a verdict without verifiable evidence is at most `partial`);
* the deterministic figure check runs on the evidence quote: a conflicting figure makes the point `incorrect`,
  an approximation within the stated precision is `partial`, and a point with approved figures that were not
  stated cannot be `covered`;
* missing vs partial: a `partial` needs a verbatim quote that shares a content word with the key point (or an
  approximate figure), otherwise the point was not addressed and is `missing`;
* covered without figures: for a key point with no checkable figure, `covered` needs a verbatim quote that
  shares a content word with the key point, otherwise it is `partial`;
* false-incorrect guard: a model `incorrect` needs a verbatim evidence quote (else `partial`). With one, it
  stands unless the figure check finds every approved figure of the key point stated correctly in the quote,
  in which case it is `partial`. A verbatim quote is not checked for actually contradicting the key point; a
  figure conflict makes the point `incorrect` whatever the model said.
"""

from __future__ import annotations

import re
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


_WORD = re.compile(r"[a-z]{4,}")
_STOP = frozenset(
    [
        "that",
        "this",
        "with",
        "from",
        "have",
        "been",
        "were",
        "their",
        "there",
        "will",
        "about",
        "into",
        "over",
        "more",
        "than",
        "also",
        "which",
        "what",
        "when",
        "some",
        "very",
        "only",
        "just",
        "most",
        "much",
        "many",
        "year",
        "years",
        "each",
        "other",
        "these",
        "those",
        "them",
        "then",
        "they",
        "would",
        "could",
        "should",
        "being",
        "does",
        "done",
        "make",
        "made",
        "like",
        "said",
    ]
)


def content_stems(text: str) -> set[str]:
    return {w[:5] for w in _WORD.findall(text.lower()) if w not in _STOP}


def _shares_content_word(key_point_text: str, quote: str) -> bool:
    return bool(content_stems(key_point_text) & content_stems(quote))


def _guard(kp: KeyPoint, proposed: PointVerdict | None, answer_text: str) -> GradedPoint:
    if proposed is None or proposed.verdict not in _VERDICTS or proposed.verdict == "missing":
        return GradedPoint(kp.id, "missing", "", check_figures(kp.figures, ""))
    verdict: Verdict = proposed.verdict
    quote = proposed.evidence_quote
    if not quote.strip() or quote not in answer_text:
        # No verifiable evidence: nothing here can support credit or a contradiction. Credit the model
        # claimed becomes at most partial, and a bare partial with no quote is just missing.
        return GradedPoint(
            kp.id, "missing" if verdict == "partial" else "partial", "", check_figures(kp.figures, "")
        )
    check = check_figures(kp.figures, quote)
    if verdict == "partial" and check.result != "approximate" and not _shares_content_word(kp.text, quote):
        # Partial credit needs evidence about this key point; an unrelated quote means it was not addressed.
        return GradedPoint(kp.id, "missing", "", check_figures(kp.figures, ""))
    if check.result == "mismatch":
        verdict = "incorrect"
    elif check.result == "approximate" or check.result == "absent" and verdict == "covered":
        verdict = "partial"
    elif verdict == "incorrect" and check.result == "match":
        # The approved figures were stated correctly: whatever the model saw, it is not a clear contradiction.
        verdict = "partial"
    elif verdict == "covered" and check.result == "none" and not _shares_content_word(kp.text, quote):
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
