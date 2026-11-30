"""M5: rehearsal tools (doc_search / grade_answer) and the figures panel."""

from __future__ import annotations

import json

import pytest

from app.rehearsal.tools import RehearsalTools
from app.retrieval.core import RetrievalCore
from tests.test_flashcards import CORRECT, PA

Q = "What is your adjusted EPS guidance for fiscal 2027 and what are the key assumptions?"


@pytest.fixture
def tools(ingested, ingested_settings):
    adapters, _ = ingested
    return RehearsalTools(RetrievalCore(adapters, ingested_settings), adapters, "sess-1")


def _internal_texts(adapters) -> list[str]:
    out: list[str] = []
    for b in adapters.store.list_blocks():
        out += adapters.store.get_block(b["id"], include_internal=True).get("internal_notes", [])
    assert out, "fixture must contain internal-only text"
    return out


def test_doc_search_returns_only_block_ids_topic_and_follow_up_triggers(tools, ingested):
    # Rai F1: the model gets no approved bullets, figures or pages; the screen gets them via figures.panel.
    adapters, _ = ingested
    res = tools.doc_search(Q)
    assert res.output["abstained"] is False
    top = res.output["matches"][0]
    assert set(top) == {"block_id", "topic", "if_pressed"}
    assert top["block_id"] == "FQ-001" and top["topic"]
    children = [c for c in adapters.store.list_blocks(kind="if_pressed") if c["parent_id"] == "FQ-001"]
    assert top["if_pressed"] == [{"block_id": c["id"], "trigger": c["trigger"]} for c in children]
    dump = json.dumps(res.output)
    block = adapters.store.get_block("FQ-001")
    assert not any(b in dump for b in block["answer_bullets"])
    assert not any(f["text"] in dump for f in tools.panel("FQ-001").data["figures"])
    assert "FQ-001" in tools.candidate_ids


def test_doc_search_emits_the_figures_panel_from_the_approved_block(tools, ingested):
    adapters, _ = ingested
    [panel] = [e for e in tools.doc_search(Q).events if e.type == "figures.panel"]
    block = adapters.store.get_block("FQ-001")
    assert panel.data["block_id"] == "FQ-001"
    assert panel.data["bullets"] == block["answer_bullets"]
    assert panel.data["pages"] == block["pages"]
    texts = {f["text"] for f in panel.data["figures"]}
    assert {"$7.40", "$7.60", "5%", "8%"} <= texts
    joined = " ".join(block["answer_bullets"])
    assert all(t in joined for t in texts)


def test_doc_search_abstains_with_a_no_answer_panel_and_no_answer_text(tools):
    res = tools.doc_search("What is the weather on Mars today?")
    assert res.output["abstained"] is True and res.output["matches"] == []
    [panel] = [e for e in res.events if e.type == "figures.panel"]
    assert panel.data == {"block_id": None, "abstained": True, "bullets": [], "figures": [], "pages": []}
    assert tools.candidate_ids == set()


def test_an_abstained_follow_up_replaces_the_previous_panel(tools):
    # #158: a follow-up with no approved answer left the previous question's answer on screen.
    [first] = tools.doc_search(Q).events
    assert first.data["block_id"] == "FQ-001"
    [after] = tools.doc_search("What is the weather on Mars today?").events
    assert after.type == "figures.panel"
    assert after.data["abstained"] is True and after.data["block_id"] is None and after.data["bullets"] == []


def test_nothing_returned_to_the_model_or_screen_contains_internal_text(tools, ingested):
    adapters, _ = ingested
    internal = _internal_texts(adapters)
    for fq in adapters.store.list_blocks(kind="focus_question"):
        res = tools.doc_search(fq["question"])
        dump = json.dumps([res.output, [e.data for e in res.events]])
        assert not any(t in dump for t in internal)


def test_grade_answer_returns_scorecard_event_and_compact_output(tools):
    tools.doc_search(Q)
    res = tools.grade_answer("FQ-001", CORRECT)
    [card] = [e for e in res.events if e.type == "scorecard"]
    assert set(card.data) == {"block_id", "score", "points", "coaching"} and card.data["score"] == 1.0
    assert res.output["score"] == 1.0
    assert {p["verdict"] for p in res.output["points"]} == {"covered"}
    assert all(c["generated"] for c in card.data["coaching"])


def test_grade_answer_rejects_a_block_outside_the_candidate_set(tools):
    tools.doc_search(Q)
    res = tools.grade_answer("FQ-011", PA["PA-026"]["answer"])
    assert res.events == [] and res.output["error"] == "unknown_block"


def test_grade_answer_uses_the_guarded_grader_for_figure_conflicts(tools):
    tools.doc_search(Q)
    res = tools.grade_answer("FQ-001", PA["PA-002"]["answer"])
    assert res.output["points"][0]["verdict"] == "incorrect"


def test_grade_answer_without_key_points_is_an_error_not_a_guess(tools, ingested, monkeypatch):
    adapters, _ = ingested
    tools.doc_search(Q)
    monkeypatch.setattr(adapters.store, "list_key_points", lambda block_id: [])
    res = tools.grade_answer("FQ-001", "anything")
    assert res.events == [] and res.output["error"] == "no_key_points"


def test_the_panel_figures_come_from_the_block_not_from_what_was_said(tools):
    tools.doc_search(Q)
    res = tools.grade_answer("FQ-001", "Guidance is $9.99 per share.")
    [card] = [e for e in res.events if e.type == "scorecard"]
    assert "9.99" not in json.dumps(card.data["points"][0]["text"])
    assert "9.99" not in json.dumps(tools.panel("FQ-001").data)


def test_doc_search_never_forwards_the_guard_swap_flag(ingested, ingested_settings):
    """#46 B1: rehearsal is open to Executives, so a swapped answer reaches the tool as the final ID only."""
    import dataclasses

    from app.models import Candidate
    from tests.test_retrieval_core import FixedPicker, FixedRetriever

    hits = [Candidate("FQ-001-P1", 0.70, "t", "variant"), Candidate("FQ-001", 0.65, "t", "variant")]
    adapters = dataclasses.replace(
        ingested[0], retrievers={"search": FixedRetriever(hits)}, picker=FixedPicker("FQ-001-P1", 0.95)
    )
    res = RehearsalTools(RetrievalCore(adapters, ingested_settings), adapters, "sess-1").doc_search(
        "a question"
    )
    assert [m["block_id"] for m in res.output["matches"]] == ["FQ-001"]
    dump = json.dumps(res.output) + json.dumps([e.data for e in res.events])
    assert not any(k in dump for k in ("guard_swapped", "picked_block_id", "low_retrieval_support"))
