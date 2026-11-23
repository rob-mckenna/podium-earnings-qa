"""Coaching figure guard (#34 L2): AI coaching tips may only carry figures that the approved block states."""

from __future__ import annotations

import json
import logging

import pytest

from app.adapters.mock_llm import MockCoach
from app.config import Settings
from app.models import CoachTip, KeyPoint, PointVerdict
from app.practice import grading_eval
from app.practice.coaching import coach_with_guard, guard_tips, tip_figures
from app.practice.figures import figure_items
from app.rehearsal.session import coach_line
from tests.test_flashcards import PA, grade


def _kp(kp_id: str, text: str) -> KeyPoint:
    return KeyPoint(kp_id, text, figures=tuple(figure_items(text)))


REVENUE = _kp("B-KP1", "Total revenue of $1.2 billion for the year")
MARGIN = _kp("B-KP2", "Operating margin of 12% on an adjusted basis")
DIVIDEND = _kp("B-KP3", "No change to the dividend or the 340B program")
KPS = [REVENUE, MARGIN, DIVIDEND]
CITE = ({"block_id": "B", "page": 4},)


def _tips(*texts: str) -> list[CoachTip]:
    return [CoachTip(tip=t, cites=CITE, generated=True) for t in texts]


def _kept(*texts: str, policy: str = "approved_only") -> list[str]:
    return [t.tip for t in guard_tips(_tips(*texts), KPS, policy)]


def test_tips_with_figures_the_block_does_not_state_are_dropped():
    assert _kept("Say revenue was $1.3 billion.", "Mention the 15% margin.", "Cover the $500K charge.") == []


@pytest.mark.parametrize(
    "tip",
    [
        "Lead with revenue of $1.2B.",
        "Lead with revenue of $1.2 billion.",
        "Lead with revenue of 1.2 billion dollars.",
        "Lead with revenue of $1,200 million.",
        "State the operating margin of 12 percent.",
        "State the operating margin of twelve percent.",
        "State the operating margin of 12 per cent.",
    ],
)
def test_equivalent_number_formats_of_an_approved_figure_are_kept(tip):
    assert _kept(tip) == [tip]


def test_page_references_years_and_approved_identifiers_are_not_unapproved_figures():
    tips = (
        "Review page 14 of the approved answer.",
        "Review pages 14-15 for the fiscal 2026 comparison.",
        "Mention that the 340B program is unchanged.",
        "Name the dividend explicitly.",
    )
    assert _kept(*tips) == list(tips)


def test_known_limitation_an_approved_figure_paired_with_the_wrong_metric_is_kept():
    """The figure-set guard checks *which numbers* a tip states, not *what they are attached to*: the block's
    revenue figure next to "operating margin" passes `approved_only` by design. The Azure grading eval
    measures how often this happens (`--coach`); if it occurs, set COACHING_FIGURE_POLICY=drop_all."""
    wrong_metric = "Quote an operating margin of $1.2 billion."
    assert _kept(wrong_metric) == [wrong_metric]
    assert _kept(wrong_metric, policy="drop_all") == []


def test_the_eval_heuristic_flags_an_approved_figure_paired_with_the_wrong_metric():
    review = grading_eval.figure_tip_review(
        _tips("Quote an operating margin of $1.2 billion.", "Lead with revenue of $1.2B."), KPS
    )
    assert [(r["figures"], r["metric_matches_block"]) for r in review] == [
        (["$1.2 billion"], False),
        (["$1.2 billion"], True),
    ]


def test_drop_all_drops_every_tip_with_a_figure_and_keeps_figure_free_tips():
    tips = (
        "Lead with revenue of $1.2 billion.",
        "Say revenue was $1.3 billion.",
        "Name the dividend explicitly.",
    )
    assert _kept(*tips, policy="drop_all") == ["Name the dividend explicitly."]


def test_an_unknown_policy_is_rejected():
    with pytest.raises(ValueError):
        guard_tips(_tips("x"), KPS, "lenient")


def test_settings_default_to_approved_only_and_accept_drop_all(monkeypatch):
    assert Settings(mock_azure=True).coaching_figure_policy == "approved_only"
    monkeypatch.setenv("COACHING_FIGURE_POLICY", "drop_all")
    assert Settings(mock_azure=True).coaching_figure_policy == "drop_all"
    monkeypatch.setenv("COACHING_FIGURE_POLICY", "lenient")
    with pytest.raises(ValueError):
        Settings(mock_azure=True)


class _FakeCoach:
    def __init__(self, texts=(), error=None):
        self.texts, self.error = texts, error

    def coach(self, block_id, verdicts, key_points=(), pages=(), topic=None):
        if self.error:
            raise self.error
        return _tips(*self.texts)


def test_empty_and_fully_dropped_tip_lists_give_no_coaching_and_log_counts_only(caplog):
    block = {"id": "B", "pages": [4], "topic": "Revenue"}
    verdicts = [PointVerdict("B-KP1", "missing", "")]
    secret = "Say revenue was $9.9 billion."
    assert guard_tips([], KPS) == []
    assert coach_with_guard(_FakeCoach(), block, verdicts, KPS) == []
    assert coach_with_guard(_FakeCoach(error=RuntimeError("x")), block, verdicts, KPS) == []
    with caplog.at_level(logging.INFO, logger="app.practice.coaching"):
        assert coach_with_guard(_FakeCoach([secret]), block, verdicts, KPS) == []
    assert caplog.records and all("9.9" not in r.getMessage() for r in caplog.records)
    assert all(secret not in json.dumps(r.__dict__, default=str) for r in caplog.records)


def test_coach_line_does_not_claim_full_coverage_when_every_tip_was_dropped():
    card = {"coaching": [], "points": [{"required": True, "verdict": "missing"}]}
    line = coach_line(card)
    assert "All required key points covered" not in line and not tip_figures(line)
    covered = {"coaching": [], "points": [{"required": True, "verdict": "covered"}]}
    assert coach_line(covered) == "All required key points covered."


def test_mock_coach_cannot_emit_figures_for_any_card():
    data = json.loads((grading_eval.DEFAULT_DATA_DIR / "focus_questions.json").read_text("utf-8"))
    verdicts = [PointVerdict("X", v, "") for v in ("missing", "partial", "incorrect")]
    for fq in data["focus_questions"]:
        tips = MockCoach().coach(fq["id"], verdicts, (), fq.get("pages") or [], topic=fq.get("topic"))
        assert tips and not any(tip_figures(t.tip) for t in tips), fq["id"]
        assert guard_tips(tips, (), "drop_all", fq.get("topic")) == tips, fq["id"]


def test_grade_api_returns_no_coaching_when_every_tip_has_an_unapproved_figure(
    role_client, ingested, monkeypatch
):
    monkeypatch.setattr(ingested[0], "coach", _FakeCoach(["Say adjusted EPS was $9.10.", "Cite 42% growth."]))
    card = grade(role_client("Executive"), "FQ-011", PA["PA-026"]["answer"]).json()
    assert card["coaching"] == [] and card["points"]


def test_eval_with_coaching_reports_figure_tips_and_the_wrong_metric_rate(monkeypatch):
    class _WrongMetricCoach:
        def coach(self, block_id, verdicts, key_points=(), pages=(), topic=None):
            figure = next((f["text"] for kp in key_points for f in kp.figures), None)
            texts = ["Unapproved: $987.65 billion."]
            if figure:
                texts.append(f"Zebra quokka {figure}.")
            return _tips(*texts)

    report = grading_eval.evaluate(coach=_WrongMetricCoach())
    coaching = report["coaching"]
    assert coaching["policy"] == "approved_only"
    assert coaching["dropped"] >= 1 and coaching["kept_with_figures"] >= 1
    assert coaching["wrong_metric_suspects"] == coaching["kept_with_figures"]
    assert coaching["wrong_metric_rate"] == 1.0
    row = next(r for r in report["rows"] if r.get("coaching", {}).get("figure_tips"))
    assert row["coaching"]["figure_tips"][0]["metric_matches_block"] is False
    assert "Unapproved" not in json.dumps(report)


def test_eval_without_coaching_has_no_coaching_section():
    assert "coaching" not in grading_eval.evaluate()
