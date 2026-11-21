"""Retrieval guards: parent over if-pressed child (1), optional score/margin abstains (2), pick logging (3)."""

import copy

import pytest

from app.models import Candidate
from app.retrieval.core import RetrievalCore
from tests.conftest import make_settings
from tests.test_retrieval_core import FixedPicker, FixedRetriever


@pytest.fixture
def adapters(ingested):
    base, _ = ingested
    a = copy.copy(base)
    a.retrievers = dict(base.retrievers)
    return a


def hits(*pairs):
    return [Candidate(b, s, "t", "variant") for b, s in pairs]


def ask(adapters, pairs, pick, conf=0.9, context=None, **overrides):
    adapters.retrievers = {"search": FixedRetriever(hits(*pairs))}
    adapters.picker = FixedPicker(pick, conf)
    core = RetrievalCore(adapters, make_settings(**overrides))
    return core.ask("a question", context_block_id=context).parts[0]


def test_child_pick_with_parent_candidate_and_no_context_returns_the_parent(adapters):
    part = ask(adapters, [("FQ-001-P1", 0.70), ("FQ-001", 0.65)], "FQ-001-P1")
    assert part.match["block_id"] == "FQ-001"


def test_child_wins_when_it_clears_the_margin(adapters):
    part = ask(adapters, [("FQ-001-P1", 0.90), ("FQ-001", 0.50)], "FQ-001-P1")
    assert part.match["block_id"] == "FQ-001-P1"


def test_cold_child_without_its_parent_candidate_stays_the_child(adapters):
    part = ask(adapters, [("FQ-003-P2", 0.80), ("FQ-022", 0.78)], "FQ-003-P2")
    assert part.match["block_id"] == "FQ-003-P2"


def test_child_is_allowed_when_the_question_is_asked_in_its_parent_context(adapters):
    part = ask(adapters, [("FQ-001-P1", 0.70), ("FQ-001", 0.65)], "FQ-001-P1", context="FQ-001")
    assert part.match["block_id"] == "FQ-001-P1"


def test_guard_2_is_off_by_default(adapters):
    part = ask(adapters, [("FQ-001", 0.10), ("FQ-002", 0.09)], "FQ-001")
    assert not part.abstained


def test_min_retrieval_score_abstains_below_the_floor(adapters):
    low = ask(adapters, [("FQ-001", 0.30)], "FQ-001", min_retrieval_score=0.4)
    assert low.abstained
    ok = ask(adapters, [("FQ-001", 0.50)], "FQ-001", min_retrieval_score=0.4)
    assert not ok.abstained


def test_family_margin_abstains_when_another_family_is_too_close(adapters):
    close = ask(adapters, [("FQ-001", 0.60), ("FQ-002", 0.58)], "FQ-001", family_margin=0.05)
    assert close.abstained
    apart = ask(adapters, [("FQ-001", 0.60), ("FQ-002", 0.40)], "FQ-001", family_margin=0.05)
    assert not apart.abstained
    same_family = ask(adapters, [("FQ-001", 0.60), ("FQ-001-P1", 0.59)], "FQ-001", family_margin=0.05)
    assert not same_family.abstained


def test_match_log_records_candidates_scores_and_the_pickers_choice_without_text(adapters):
    ask(adapters, [("FQ-001", 0.80), ("FQ-002", 0.40)], "FQ-001", conf=0.8)
    record = adapters.store.match_log[-1]
    assert record["candidates"] == [
        {"block_id": "FQ-001", "score": 0.8, "picked": True},
        {"block_id": "FQ-002", "score": 0.4, "picked": False},
    ]
    assert record["confidence"] == 0.8


def test_match_log_keeps_the_models_choice_when_guard_1_swaps_to_the_parent(adapters):
    ask(adapters, [("FQ-001-P1", 0.70), ("FQ-001", 0.65)], "FQ-001-P1")
    record = adapters.store.match_log[-1]
    assert record["result_block_id"] == "FQ-001"
    assert [c["block_id"] for c in record["candidates"] if c["picked"]] == ["FQ-001-P1"]
