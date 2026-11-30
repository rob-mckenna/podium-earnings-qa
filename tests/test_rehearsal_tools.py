"""M5: rehearsal tools (server-side question lookup / grade_answer) and the figures panel."""

from __future__ import annotations

import json

import pytest

from app.rehearsal.tools import RehearsalTools
from app.retrieval.core import RetrievalCore
from app.retrieval.topic import load_synonym_terms
from tests.test_flashcards import CORRECT, PA

Q = "What is your adjusted EPS guidance for fiscal 2027 and what are the key assumptions?"


@pytest.fixture
def tools(ingested, ingested_settings):
    adapters, _ = ingested
    return RehearsalTools(
        RetrievalCore(adapters, ingested_settings),
        adapters,
        "sess-1",
        synonyms=load_synonym_terms(ingested_settings.data_path),
    )


def _internal_texts(adapters) -> list[str]:
    out: list[str] = []
    for b in adapters.store.list_blocks():
        out += adapters.store.get_block(b["id"], include_internal=True).get("internal_notes", [])
    assert out, "fixture must contain internal-only text"
    return out


FOLLOW_UP = "Thanks. And what about the top versus the bottom of the range?"
MARS = "What is the weather on Mars today?"


NEXT_Q = "What revenue growth do you expect in fiscal 2027?"


@pytest.mark.parametrize(
    "text",
    [
        "Thanks for taking my question.",
        "Thanks, that's helpful.",
        "Okay, understood. You covered the range well.",
        "But you didn't mention the key assumptions.",
        "Update noted.",
        "Would have liked more on the assumptions.",
        "Really?",
        "Does not quite address the range.",
        "Help me understand that next time.",
        "Any number would have helped.",
        "That's not what you said last quarter, is it?",
    ],
)
def test_feedback_without_a_question_runs_no_lookup_and_keeps_the_panel(tools, text):
    # #161: reactions, feedback and a bare pushback are not new questions; they never replace the panel.
    tools.analyst_question(Q)
    assert tools.analyst_question(text) is None
    assert tools.current_block == "FQ-001"


@pytest.mark.parametrize(
    "text",
    [
        Q,
        "Hi, good morning. What is your adjusted EPS guidance for fiscal 2027?",
        "Walk us through your adjusted EPS guidance for fiscal 2027.",
        "Great, how should we think about adjusted EPS guidance for fiscal 2027",
        # Requests without "?" or a listed opener: when unsure, the sentence is a question.
        "I'd like to understand revenue growth for fiscal 2027.",
        "Curious how you're thinking about revenue growth in fiscal 2027.",
        "Let's turn to revenue growth for fiscal 2027.",
        "Maybe unpack revenue growth for fiscal 2027 for us.",
        "Moving on, what's your revenue growth outlook for fiscal 2027.",
        "My next one is on revenue growth for fiscal 2027.",
        "Sorry, just to clarify, is the range unchanged.",
        "You covered the range, but how does that square with the revenue outlook?",
    ],
)
def test_question_shaped_utterances_are_looked_up(tools, text):
    assert tools.question_text(text)


@pytest.mark.parametrize(
    "feedback",
    [
        "You're leaving out the range.",  # RULE-06 "leaving"
        "You skipped the big picture.",  # RULE-04 "the big"
        "You didn't mention the liability.",  # RULE-03 "liability"
    ],
)
def test_ir_keywords_in_feedback_never_redirect_the_next_question(tools, feedback):
    # #165 B1: only the question sentences reach the retrieval core, so the feedback cannot trip an IR rule.
    tools.analyst_question(Q)
    res = tools.analyst_question(f"{feedback} {NEXT_Q}")
    assert res.output["block_id"] == "FQ-002" and tools.current_block == "FQ-002"


def test_an_ir_rule_in_the_question_itself_still_wins(tools):
    # IR rules first: trimming the feedback never hides a rule the question triggers (FQ-R06 is a redirect,
    # which the rehearsal panel shows as "No approved answer").
    tools.analyst_question(Q)
    res = tools.analyst_question("Thanks. Is the CEO leaving?")
    assert res.output["abstained"] is True and tools.current_block is None


def test_an_analyst_question_emits_the_figures_panel_from_the_approved_block(tools, ingested):
    adapters, _ = ingested
    res = tools.analyst_question(Q)
    [panel] = [e for e in res.events if e.type == "figures.panel"]
    block = adapters.store.get_block("FQ-001")
    assert panel.data["block_id"] == "FQ-001"
    assert panel.data["bullets"] == block["answer_bullets"]
    assert panel.data["pages"] == block["pages"]
    texts = {f["text"] for f in panel.data["figures"]}
    assert {"$7.40", "$7.60", "5%", "8%"} <= texts
    joined = " ".join(block["answer_bullets"])
    assert all(t in joined for t in texts)
    assert res.output == {"abstained": False, "block_id": "FQ-001", "topic": block["topic"]}
    assert tools.current_block == "FQ-001" and "FQ-001" in tools.candidate_ids


def test_a_follow_up_after_a_reaction_gets_its_own_block(tools):
    tools.analyst_question(Q)
    [panel] = tools.analyst_question(FOLLOW_UP).events
    assert panel.data["block_id"] == "FQ-001-P1" and tools.current_block == "FQ-001-P1"


def test_a_question_matching_a_new_block_wins_over_a_pushback_on_the_current_one(tools):
    tools.analyst_question(Q)
    text = (
        "You didn't cover the adjusted EPS guidance for fiscal 2027 assumptions, did you? "
        "What revenue growth do you expect in fiscal 2027?"
    )
    [panel] = tools.analyst_question(text).events
    assert panel.data["block_id"] == "FQ-002"


def test_a_pushback_with_an_unanswered_new_question_shows_no_approved_answer(tools):
    # Rob's decision (c): the executive answers the new question, so the old answer must not stay on screen.
    tools.analyst_question(Q)
    text = (
        "You didn't cover the adjusted EPS guidance for fiscal 2027 assumptions, did you? "
        "What is the weather on Mars today?"
    )
    res = tools.analyst_question(text)
    assert res.output == {"abstained": True, "block_id": None, "topic": None}
    assert tools.current_block is None


def test_several_questions_in_one_turn_show_the_first_questions_block(tools):
    # Rob's decision (b): the panel and the grading block follow the first question only.
    tools.analyst_question(MARS)
    text = "What revenue growth do you expect in fiscal 2027? " + Q
    res = tools.analyst_question(text)
    assert res.output["block_id"] == "FQ-002" and tools.current_block == "FQ-002"
    # The later question's block is never shown, so it cannot be graded either.
    assert tools.grade_answer("FQ-001", CORRECT).output["error"] == "unknown_block"


def test_an_unanswered_first_question_abstains_even_when_a_later_one_matches(tools):
    # Rob's decision (b), literally: a later question in the turn never replaces an unanswered first one.
    tools.analyst_question(Q)
    res = tools.analyst_question(f"{MARS} {NEXT_Q}")
    assert res.output == {"abstained": True, "block_id": None, "topic": None}
    [panel] = res.events
    assert panel.data["abstained"] is True and tools.current_block is None
    assert tools.grade_answer("FQ-002", "Revenue grows.").output["error"] == "unknown_block"


def test_an_unmatched_question_abstains_with_a_no_answer_panel_and_clears_the_current_block(tools):
    # #158: a question with no approved answer never leaves the previous question's answer on screen.
    tools.analyst_question(Q)
    res = tools.analyst_question(MARS)
    assert res.output == {"abstained": True, "block_id": None, "topic": None}
    [panel] = [e for e in res.events if e.type == "figures.panel"]
    assert panel.data == {"block_id": None, "abstained": True, "bullets": [], "figures": [], "pages": []}
    assert tools.current_block is None


def test_a_lookup_failure_abstains_instead_of_keeping_the_previous_panel(tools, monkeypatch):
    tools.analyst_question(Q)

    def boom(*a, **kw):
        raise TimeoutError("upstream")

    monkeypatch.setattr(tools._core, "ask", boom)
    [panel] = tools.analyst_question(MARS).events
    assert panel.data["abstained"] is True and tools.current_block is None


def test_nothing_returned_to_the_model_or_screen_contains_internal_text(tools, ingested):
    adapters, _ = ingested
    internal = _internal_texts(adapters)
    for fq in adapters.store.list_blocks(kind="focus_question"):
        res = tools.analyst_question(fq["question"])
        dump = json.dumps([res.output, [e.data for e in res.events]])
        assert not any(t in dump for t in internal)


def test_grade_answer_returns_scorecard_event_and_compact_output(tools):
    tools.analyst_question(Q)
    res = tools.grade_answer("FQ-001", CORRECT)
    [card] = [e for e in res.events if e.type == "scorecard"]
    assert set(card.data) == {"block_id", "score", "points", "coaching"} and card.data["score"] == 1.0
    assert res.output["score"] == 1.0
    assert {p["verdict"] for p in res.output["points"]} == {"covered"}
    assert all(c["generated"] for c in card.data["coaching"])


def test_grade_answer_rejects_a_block_outside_the_candidate_set(tools):
    tools.analyst_question(Q)
    res = tools.grade_answer("FQ-011", PA["PA-026"]["answer"])
    assert res.events == [] and res.output["error"] == "unknown_block"


def test_grade_answer_without_a_current_block_declines_instead_of_guessing(tools):
    # #162: after an abstained question there is no block to grade against.
    tools.analyst_question(Q)
    tools.analyst_question(MARS)
    res = tools.grade_answer(tools.current_block, CORRECT)
    assert res.events == [] and res.output["error"] == "unknown_block"


def test_grade_answer_uses_the_guarded_grader_for_figure_conflicts(tools):
    tools.analyst_question(Q)
    res = tools.grade_answer("FQ-001", PA["PA-002"]["answer"])
    assert res.output["points"][0]["verdict"] == "incorrect"


def test_grade_answer_without_key_points_is_an_error_not_a_guess(tools, ingested, monkeypatch):
    adapters, _ = ingested
    tools.analyst_question(Q)
    monkeypatch.setattr(adapters.store, "list_key_points", lambda block_id: [])
    res = tools.grade_answer("FQ-001", "anything")
    assert res.events == [] and res.output["error"] == "no_key_points"


def test_the_panel_figures_come_from_the_block_not_from_what_was_said(tools):
    tools.analyst_question(Q)
    res = tools.grade_answer("FQ-001", "Guidance is $9.99 per share.")
    [card] = [e for e in res.events if e.type == "scorecard"]
    assert "9.99" not in json.dumps(card.data["points"][0]["text"])
    assert "9.99" not in json.dumps(tools.panel("FQ-001").data)


def test_the_question_lookup_never_forwards_the_guard_swap_flag(ingested, ingested_settings):
    """#46 B1: rehearsal is open to Executives, so a swapped answer reaches the tool as the final ID only."""
    import dataclasses

    from app.models import Candidate
    from tests.test_retrieval_core import FixedPicker, FixedRetriever

    hits = [Candidate("FQ-001-P1", 0.70, "t", "variant"), Candidate("FQ-001", 0.65, "t", "variant")]
    adapters = dataclasses.replace(
        ingested[0], retrievers={"search": FixedRetriever(hits)}, picker=FixedPicker("FQ-001-P1", 0.95)
    )
    res = RehearsalTools(RetrievalCore(adapters, ingested_settings), adapters, "sess-1").analyst_question(
        "What is a question?"
    )
    assert res.output["block_id"] == "FQ-001"
    dump = json.dumps(res.output) + json.dumps([e.data for e in res.events])
    assert not any(k in dump for k in ("guard_swapped", "picked_block_id", "low_retrieval_support"))
