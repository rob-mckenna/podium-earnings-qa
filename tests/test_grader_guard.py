"""The false-incorrect guard and evidence checks that wrap every grader (SQUAD_BOOTSTRAP.md 3.5.3-3.5.5)."""

from app.models import KeyPoint, PointVerdict
from app.practice.grading import GradedPoint, apply_guards, score

MBR = KeyPoint(
    "FQ-003-KP1",
    "Q4 medical benefit ratio of 88.9%",
    figures=({"text": "88.9%", "number": "88.9", "value": 88.9, "unit": "percent"},),
)
TREND = KeyPoint("FQ-003-KP2", "Pressure concentrated in outpatient services and behavioral health")
NO_MODERATION = KeyPoint("FQ-003-KP4", "No moderation in utilization assumed")
OPTIONAL = KeyPoint("FQ-003-KP5", "A prudent range", required=False)

ANSWER = (
    "The fourth-quarter MBR came in at 88.6%. Pressure was in outpatient and behavioral health. "
    "We do assume utilization moderates."
)


def _one(key_point, verdict, quote="", answer=ANSWER) -> GradedPoint:
    return apply_guards([key_point], [PointVerdict(key_point.id, verdict, quote)], answer)[0]


def test_figure_conflict_makes_the_point_incorrect_even_if_the_model_says_covered():
    got = _one(MBR, "covered", "The fourth-quarter MBR came in at 88.6%.")
    assert got.verdict == "incorrect"
    assert got.figure_check.result == "mismatch" and got.figure_check.found == ["88.6%"]
    assert got.evidence_quote == "The fourth-quarter MBR came in at 88.6%."


def test_incorrect_without_a_figure_conflict_or_verbatim_quote_is_downgraded_to_partial():
    assert _one(TREND, "incorrect", "").verdict == "partial"
    assert _one(TREND, "incorrect", "text the executive never said").verdict == "partial"


def test_incorrect_with_a_verbatim_contradicting_quote_stands():
    got = _one(NO_MODERATION, "incorrect", "We do assume utilization moderates.")
    assert got.verdict == "incorrect" and got.evidence_quote == "We do assume utilization moderates."


def test_a_model_incorrect_on_a_matching_figure_needs_a_verbatim_quote_to_stand():
    answer = "MBR came in at 88.9% in the fourth quarter."
    assert _one(MBR, "incorrect", "", answer).verdict == "partial"
    assert _one(MBR, "incorrect", "invented quote 88.9%", answer).verdict == "partial"


def test_evidence_quote_must_be_a_verbatim_substring_else_it_is_dropped_and_credit_downgraded():
    got = _one(TREND, "covered", "Pressure was in outpatient and behavioural health.")
    assert got.evidence_quote == "" and got.verdict == "partial"


def test_a_verbatim_quote_keeps_covered():
    got = _one(TREND, "covered", "Pressure was in outpatient and behavioral health.")
    assert (
        got.verdict == "covered" and got.evidence_quote == "Pressure was in outpatient and behavioral health."
    )


def test_missing_needs_no_evidence_and_is_never_upgraded():
    got = _one(TREND, "missing", "")
    assert got.verdict == "missing" and got.evidence_quote == ""


def test_matching_spoken_figure_stays_covered():
    answer = "MBR came in at eighty-eight point nine percent."
    got = _one(MBR, "covered", answer, answer)
    assert got.verdict == "covered" and got.figure_check.result == "match"


def test_vague_answer_for_a_point_with_figures_is_capped_at_partial():
    answer = "MBR was elevated, as we signalled."
    assert _one(MBR, "covered", answer, answer).verdict == "partial"


def test_approximation_within_precision_is_partial_not_incorrect():
    kp = KeyPoint(
        "FQ-006-KP1",
        "26.4 million medical members",
        figures=({"text": "26.4 million", "number": "26.4", "value": 26.4, "unit": "million"},),
    )
    answer = "We closed the year with a little over 26 million medical members."
    for model_verdict in ("covered", "incorrect"):
        got = _one(kp, model_verdict, answer, answer)
        assert got.verdict == "partial" and got.figure_check.result == "approximate"


def test_unknown_ids_are_dropped_and_unreturned_points_are_missing():
    verdicts = [PointVerdict("FQ-999-KP1", "covered", "x"), PointVerdict(TREND.id, "covered", "Pressure")]
    graded = apply_guards([TREND, NO_MODERATION], verdicts, "Pressure was in outpatient.")
    assert [(g.key_point_id, g.verdict) for g in graded] == [
        (TREND.id, "covered"),
        (NO_MODERATION.id, "missing"),
    ]


def test_score_is_covered_required_points_over_required_points():
    points = [MBR, TREND, NO_MODERATION, OPTIONAL]
    graded = [
        GradedPoint(MBR.id, "covered"),
        GradedPoint(TREND.id, "partial"),
        GradedPoint(NO_MODERATION.id, "covered"),
        GradedPoint(OPTIONAL.id, "covered"),
    ]
    assert score(points, graded) == 2 / 3
    assert score([OPTIONAL], [GradedPoint(OPTIONAL.id, "covered")]) == 0.0


# N2 (#34): a model `incorrect` on a key point whose figures all match the quote is at most `partial`.


def test_incorrect_with_a_verbatim_quote_whose_figures_match_is_downgraded_to_partial():
    answer = "MBR came in at 88.9% in the fourth quarter."
    got = _one(MBR, "incorrect", answer, answer)
    assert got.verdict == "partial" and got.figure_check.result == "match"
    assert got.evidence_quote == answer


def test_incorrect_with_a_verbatim_quote_and_no_figure_match_stays_incorrect():
    answer = "MBR came in higher than we planned in the fourth quarter."
    got = _one(MBR, "incorrect", answer, answer)
    assert got.verdict == "incorrect" and got.figure_check.result == "absent"
    assert _one(MBR, "incorrect", "The fourth-quarter MBR came in at 88.6%.").verdict == "incorrect"


# L1 (#34): `covered` on a key point without figures needs a quote that shares a content word with it.


def test_covered_without_figures_and_with_content_word_overlap_stays_covered():
    got = _one(TREND, "covered", "Pressure was in outpatient and behavioral health.")
    assert got.verdict == "covered" and got.figure_check.result == "none"


def test_covered_without_figures_and_without_content_word_overlap_is_partial():
    got = _one(TREND, "covered", "We do assume utilization moderates.")
    assert got.verdict == "partial" and got.evidence_quote == "We do assume utilization moderates."


def test_covered_on_a_figure_bearing_point_is_unaffected_by_the_overlap_rule():
    answer = "It was 88.9% for the period."
    got = _one(MBR, "covered", answer, answer)
    assert got.verdict == "covered" and got.figure_check.result == "match"
