"""Grading behaviours from data/README.md, proven with the mock grader against data/practice_answers.jsonl."""

import pytest

from app.adapters.mock_grader import MockGrader
from app.adapters.mock_llm import MockKeyPointExtractor
from app.practice.grading import grade_answer
from app.practice.grading_eval import evaluate, load_answers
from tests.conftest import DATA_DIR

ANSWERS = {a["id"]: a for a in load_answers(DATA_DIR)}


def _grade(answer_id):
    answer = ANSWERS[answer_id]
    kps = MockKeyPointExtractor(DATA_DIR).extract(answer["focus_question_id"], [])
    graded = grade_answer(MockGrader(), kps, answer["answer"])
    return answer, {g.key_point_id: g for g in graded}


def _verdicts(answer_id):
    return {k: g.verdict for k, g in _grade(answer_id)[1].items()}


def test_pa006_wrong_figure_is_incorrect_via_the_figure_check():
    answer, graded = _grade("PA-006")
    kp1 = graded["FQ-003-KP1"]
    assert kp1.verdict == "incorrect"
    assert kp1.figure_check.result == "mismatch" and kp1.figure_check.found == ["88.6%"]
    assert kp1.evidence_quote and kp1.evidence_quote in answer["answer"]


def test_pa007_omission_marks_kp4_missing_and_nothing_else_wrong():
    verdicts = _verdicts("PA-007")
    assert verdicts["FQ-003-KP4"] == "missing"
    assert [k for k, v in verdicts.items() if v != "covered"] == ["FQ-003-KP4"]


def test_pa005_spoken_numbers_are_all_covered():
    assert set(_verdicts("PA-005").values()) == {"covered"}


def test_pa016_approximation_is_partial_not_incorrect():
    assert _verdicts("PA-016")["FQ-006-KP1"] == "partial"


@pytest.mark.parametrize(
    "answer_id", [a for a, v in ANSWERS.items() if v["category"] == "paraphrase_correct"]
)
def test_every_correct_paraphrase_is_all_covered(answer_id):
    assert set(_verdicts(answer_id).values()) == {"covered"}


@pytest.mark.parametrize("answer_id", [a for a, v in ANSWERS.items() if v["category"] == "wrong_figure"])
def test_every_wrong_figure_is_incorrect_on_the_labelled_point(answer_id):
    target = ANSWERS[answer_id]["wrong_figure"]["key_point_id"]
    _, graded = _grade(answer_id)
    assert graded[target].verdict == "incorrect" and graded[target].figure_check.result == "mismatch"


def test_mock_grading_meets_the_mock_targets_over_the_whole_set():
    report = evaluate(DATA_DIR)
    assert report["wrong_figure"]["detection_rate"] == 1.0
    assert report["false_incorrect_rate"] <= 0.05
    assert report["missing"]["recall"] >= 0.7
    assert report["answers"] == 60
    assert all(row["evidence_ok"] for row in report["rows"])
