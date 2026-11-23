"""Coaching figure guard (#34): AI coaching tips may only carry figures that the approved block states.

Coaching is model-generated, so a tip could state a figure the executive never approved. Every coach (mock or
Azure) goes through `coach_with_guard`, which applies `COACHING_FIGURE_POLICY`:

* `approved_only` (default): a tip is dropped when it states a figure that is not among the block's approved
  key-point figures. Formats are normalised first ($1.2B = $1.2 billion = 1,200 million dollars, 12% =
  12 percent = twelve percent); page references, years and single digits are not figures. A digit token the
  figure parser cannot read ("$500K") is dropped unless it appears verbatim in the approved key points or
  the block topic (an identifier such as "340B").
* `drop_all`: every tip that states a figure (or an unreadable digit token) is dropped.

Known limitation: the guard checks which numbers a tip states, not which metric they are attached to, so an
approved figure next to the wrong metric passes `approved_only`. `python -m app.practice.grading_eval --coach`
measures how often that happens; if it does, switch to `drop_all`.

If no tip survives, there is no coaching. Only counts are logged, never tip text.
"""

from __future__ import annotations

import logging
import re
from collections.abc import Mapping, Sequence
from typing import Any

from app.models import CoachTip, KeyPoint, PointVerdict
from app.practice.figures import Figure, expected_figure, extract_figures

log = logging.getLogger(__name__)

POLICIES = ("approved_only", "drop_all")

_PAGE_REF = re.compile(
    r"\b(?:pages?|pp?\.|slides?)\s*\d+(?:\s*(?:-|\u2013|to|and|,|&)\s*\d+)*", re.IGNORECASE
)
_DIGIT_TOKEN = re.compile(r"\$?\d[\w.,%$]*")
_IGNORABLE = re.compile(r"\d|(?:19|20)\d{2}")


def _strip_pages(text: str) -> str:
    return _PAGE_REF.sub(" ", text)


def tip_figures(tip: str) -> list[Figure]:
    """Figures stated in a coaching tip, ignoring page references."""
    return extract_figures(_strip_pages(tip))


def _unreadable_tokens(tip: str, approved_text: str) -> list[str]:
    """Digit tokens the figure parser cannot read, that are not years/single digits or approved verbatim."""
    out = []
    for raw in _DIGIT_TOKEN.findall(_strip_pages(tip)):
        token = raw.rstrip(".,")
        if not token or _IGNORABLE.fullmatch(token) or extract_figures(token) or token in approved_text:
            continue
        out.append(token)
    return out


def _compatible(a: Figure, b: Figure) -> bool:
    # "1.2 billion" and "$1.2 billion" are the same number; only the dollar sign differs.
    return a.value == b.value and (a.kind == b.kind or {a.kind, b.kind} == {"money", "count"})


def approved_figures(key_points: Sequence[KeyPoint]) -> list[Figure]:
    figures = []
    for kp in key_points:
        for item in kp.figures:
            f = expected_figure(item) if isinstance(item, Mapping) else None
            if f is not None:
                figures.append(f)
        figures.extend(extract_figures(kp.text))
    return figures


def figure_is_approved(figure: Figure, approved: Sequence[Figure]) -> bool:
    return any(_compatible(figure, a) for a in approved)


def _keep(tip: str, approved: Sequence[Figure], approved_text: str, policy: str) -> bool:
    if _unreadable_tokens(tip, approved_text):
        return False
    figures = tip_figures(tip)
    if policy == "drop_all":
        return not figures
    return all(figure_is_approved(f, approved) for f in figures)


def guard_tips(
    tips: Sequence[CoachTip],
    key_points: Sequence[KeyPoint],
    policy: str = "approved_only",
    topic: str | None = None,
) -> list[CoachTip]:
    """Tips that pass the figure policy, in order."""
    if policy not in POLICIES:
        raise ValueError(f"unknown coaching figure policy {policy!r}")
    approved = approved_figures(key_points)
    approved_text = " ".join([topic or "", *(kp.text for kp in key_points)])
    return [t for t in tips if _keep(t.tip, approved, approved_text, policy)]


def coach_with_guard(
    coach: Any,
    block: Mapping[str, Any],
    verdicts: Sequence[PointVerdict],
    key_points: Sequence[KeyPoint],
    policy: str = "approved_only",
) -> list[CoachTip]:
    """Coach a graded block and apply the figure guard. Coaching is optional: errors give no tips."""
    try:
        tips = coach.coach(
            block["id"], verdicts, key_points, block.get("pages") or [], topic=block.get("topic")
        )
    except Exception:  # noqa: BLE001 - the scorecard stands without coaching
        return []
    kept = guard_tips(tips, key_points, policy, block.get("topic"))
    if len(kept) < len(tips):
        log.info(
            "coaching figure guard dropped %d of %d tips (policy %s)",
            len(tips) - len(kept),
            len(tips),
            policy,
        )
    return kept


__all__ = [
    "POLICIES",
    "approved_figures",
    "coach_with_guard",
    "figure_is_approved",
    "guard_tips",
    "tip_figures",
]
