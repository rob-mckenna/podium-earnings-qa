"""Retrieval guards: child-over-parent (1), optional score/margin abstains (2), pick logging (3)."""

import copy
import json

import pytest

from app.models import Candidate, PickResult
from app.retrieval.core import RetrievalCore
from tests.conftest import make_settings
from tests.test_retrieval_core import FixedPicker, FixedRetriever, keep_only


@pytest.fixture
def adapters(ingested):
    base, _ = ingested
    a = copy.copy(base)
    a.retrievers = dict(base.retrievers)
    return a


def hits(*pairs):
    return [Candidate(b, s, "t", "variant") for b, s in pairs]


def ask(
    adapters, pairs, pick, conf=0.9, context=None, question="a question", retriever="search", **overrides
):
    adapters.retrievers = {retriever: FixedRetriever(hits(*pairs))}
    adapters.picker = FixedPicker(pick, conf)
    core = RetrievalCore(adapters, make_settings(**overrides))
    return core.ask(question, context_block_id=context, retriever=retriever).parts[0]


def test_child_pick_with_parent_candidate_and_no_context_returns_the_parent(adapters):
    part = ask(adapters, [("FQ-001-P1", 0.70), ("FQ-001", 0.65)], "FQ-001-P1")
    assert part.match["block_id"] == "FQ-001"


def test_child_wins_when_it_clears_the_margin(adapters):
    part = ask(adapters, [("FQ-001-P1", 0.90), ("FQ-001", 0.50)], "FQ-001-P1")
    assert part.match["block_id"] == "FQ-001-P1"
    pgvector = ask(adapters, [("FQ-001-P1", 0.80), ("FQ-001", 0.65)], "FQ-001-P1", retriever="pgvector")
    assert pgvector.match["block_id"] == "FQ-001-P1"


# #47: candidates and pick logged by the Azure eval (search retriever, no context) for E-047.
E047_SEARCH = [
    ("FQ-019-P1", 0.808565),
    ("FQ-019", 0.595529),
    ("FQ-003", 0.496588),
    ("FQ-003-P2", 0.476561),
    ("FQ-004-P1", 0.434955),
]


def test_e047_search_child_within_one_reranker_band_of_its_parent_answers_the_parent(adapters):
    """The search score is the semantic reranker score / 4, so 0.10 was only 0.4 of a relevance band."""
    part = ask(
        adapters, E047_SEARCH, "FQ-019-P1", conf=0.98, question="Rate adequacy in Medicaid for next year?"
    )
    assert part.match["block_id"] == "FQ-019"
    record = adapters.store.match_log[-1]
    assert [c["block_id"] for c in record["candidates"] if c["picked"]] == ["FQ-019-P1"]


def test_child_over_parent_margin_is_per_retriever(adapters):
    """Same gap (0.15): inside one search relevance band, outside the pgvector margin (unchanged)."""
    pairs = [("FQ-001-P1", 0.80), ("FQ-001", 0.65)]
    assert ask(adapters, pairs, "FQ-001-P1", retriever="search").match["block_id"] == "FQ-001"
    assert ask(adapters, pairs, "FQ-001-P1", retriever="pgvector").match["block_id"] == "FQ-001-P1"
    kw = {"child_over_parent_margin_search": 0.10, "child_over_parent_margin_pgvector": 0.25}
    assert ask(adapters, pairs, "FQ-001-P1", retriever="search", **kw).match["block_id"] == "FQ-001-P1"
    assert ask(adapters, pairs, "FQ-001-P1", retriever="pgvector", **kw).match["block_id"] == "FQ-001"


def test_cold_child_without_its_parent_candidate_stays_the_child(adapters):
    part = ask(adapters, [("FQ-003-P2", 0.80), ("FQ-022", 0.78)], "FQ-003-P2")
    assert part.match["block_id"] == "FQ-003-P2"


def test_child_is_allowed_when_the_question_is_asked_in_its_parent_context(adapters):
    part = ask(adapters, [("FQ-001-P1", 0.70), ("FQ-001", 0.65)], "FQ-001-P1", context="FQ-001")
    assert part.match["block_id"] == "FQ-001-P1"


# M6 Azure live eval (SIM-A S-11, Taylor Brooks): part 2's candidates as logged in `match_log`, 7/7 runs.
S11_PART_1 = "is that the same outpatient and behavioral pressure you flagged"
S11_PART_2 = "how much of the excess trend was outpatient versus behavioral"
S11_P2_SEARCH = [
    ("FQ-003-P1", 0.870),
    ("FQ-003", 0.652),
    ("FQ-003-P2", 0.359),
    ("FQ-010-P1", 0.326),
    ("FQ-010", 0.325),
]
S11_P2_PGVECTOR = [
    ("FQ-003-P1", 0.992),
    ("FQ-003", 0.961),
    ("FQ-009", 0.918),
    ("FQ-003-P2", 0.833),
    ("FQ-019", 0.756),
]


class ByPart:
    """Retriever and picker fakes that answer each part by a fragment of its text."""

    name = "search"

    def __init__(self, table):
        self.table = table  # fragment -> (hits, pick, confidence)

    def _row(self, text):
        return next(row for fragment, row in self.table.items() if fragment in text)

    def search(self, query, k, context=None, query_vector=None):
        return hits(*self._row(query)[0])

    def pick(self, question, candidates, *, context=None):
        _, block_id, confidence = self._row(question)
        return PickResult(block_id, confidence, "fixed")


def ask_parts(adapters, table, retriever="search", context=None, **overrides):
    fake = ByPart(table)
    adapters.retrievers = {retriever: fake}
    adapters.picker = fake
    adapters.splitter = keep_only(*table)
    core = RetrievalCore(adapters, make_settings(**overrides))
    question = "Two on medical cost. " + "? And second, ".join(table) + "?"
    return core.ask(question, context_block_id=context, retriever=retriever).parts


@pytest.mark.parametrize(("retriever", "part_2"), [("search", S11_P2_SEARCH), ("pgvector", S11_P2_PGVECTOR)])
def test_s11_child_stays_the_child_when_an_earlier_part_answered_its_parent(adapters, retriever, part_2):
    table = {
        S11_PART_1: ([("FQ-003", 0.90), ("FQ-003-P1", 0.60)], "FQ-003", 0.95),
        S11_PART_2: (part_2, "FQ-003-P1", 0.99),
    }
    parts = ask_parts(adapters, table, retriever=retriever)
    assert [p.match["block_id"] for p in parts] == ["FQ-003", "FQ-003-P1"]
    assert not parts[1].guard_swapped


@pytest.mark.parametrize(("retriever", "part_2"), [("search", S11_P2_SEARCH), ("pgvector", S11_P2_PGVECTOR)])
def test_s11_part_2_asked_on_its_own_still_answers_the_parent(adapters, retriever, part_2):
    table = {S11_PART_2: (part_2, "FQ-003-P1", 0.99)}
    (part,) = ask_parts(adapters, table, retriever=retriever)
    assert part.match["block_id"] == "FQ-003" and part.guard_swapped


def test_an_abstained_earlier_part_does_not_count_as_its_parent_answered(adapters):
    table = {
        S11_PART_1: ([("FQ-003", 0.90)], "FQ-003", 0.50),
        S11_PART_2: (S11_P2_SEARCH, "FQ-003-P1", 0.99),
    }
    parts = ask_parts(adapters, table)
    assert parts[0].abstained
    assert parts[1].match["block_id"] == "FQ-003"


def test_an_earlier_part_in_another_family_does_not_stop_the_swap(adapters):
    """SIM-A S-16: part 1 is FQ-007, so part 2's FQ-025-P1 still answers its parent when within the margin."""
    table = {
        "how did the selling season shake out": ([("FQ-007", 0.90)], "FQ-007", 0.95),
        "how do the manufacturer restrictions affect you": (
            [("FQ-025-P1", 0.95), ("FQ-025", 0.90)],
            "FQ-025-P1",
            0.95,
        ),
    }
    parts = ask_parts(adapters, table, retriever="pgvector")
    assert [p.match["block_id"] for p in parts] == ["FQ-007", "FQ-025"]


def test_a_parent_answered_by_a_later_part_does_not_count(adapters):
    table = {
        S11_PART_2: (S11_P2_SEARCH, "FQ-003-P1", 0.99),
        S11_PART_1: ([("FQ-003", 0.90)], "FQ-003", 0.95),
    }
    parts = ask_parts(adapters, table)
    assert [p.match["block_id"] for p in parts] == ["FQ-003", "FQ-003"]


def test_a_sibling_child_answered_earlier_does_not_count_as_the_parent(adapters):
    """Lead N1 on #103: only the exact parent counts; an earlier FQ-003-P2 leaves FQ-003-P1 to swap."""
    table = {
        S11_PART_1: ([("FQ-003-P2", 0.90), ("FQ-010", 0.40)], "FQ-003-P2", 0.95),
        S11_PART_2: (S11_P2_SEARCH, "FQ-003-P1", 0.99),
    }
    parts = ask_parts(adapters, table)
    assert [p.match["block_id"] for p in parts] == ["FQ-003-P2", "FQ-003"]
    assert parts[1].guard_swapped


def test_guard_2_is_off_by_default(adapters):
    part = ask(adapters, [("FQ-001", 0.10), ("FQ-002", 0.09)], "FQ-001")
    assert not part.abstained


def test_min_retrieval_score_abstains_below_the_floor(adapters):
    low = ask(adapters, [("FQ-001", 0.30)], "FQ-001", min_retrieval_score=0.4)
    assert low.abstained
    ok = ask(adapters, [("FQ-001", 0.50)], "FQ-001", min_retrieval_score=0.4)
    assert not ok.abstained


def test_family_margin_defaults_are_pgvector_0_005_and_everything_else_off():
    s = make_settings()
    assert (s.family_margin_pgvector, s.family_margin_search, s.min_retrieval_score) == (0.005, 0.0, 0.0)


# M6 Azure live eval (SIM-A, pgvector): Q1 (seq 4) and its follow-up S-6 (seq 6), as logged in `match_log`.
SIM_A_Q1_PGVECTOR = [
    ("FQ-001", 0.9357),
    ("FQ-013-P1", 0.9262),
    ("FQ-013", 0.9155),
    ("FQ-001-P1", 0.8663),
    ("FQ-003", 0.8513),
]
SIM_A_S6_PGVECTOR = [
    ("FQ-001-P1", 0.9919),
    ("FQ-001", 0.9173),
    ("FQ-002", 0.8971),
    ("FQ-005-P1", 0.8908),
    ("FQ-015", 0.8458),
]


def answer(part):
    return None if part.abstained else part.match["block_id"]


@pytest.mark.parametrize(
    ("overrides", "q1", "s6"),
    [
        ({}, "FQ-001", "FQ-001-P1"),
        # The old default: Q1's family gap (0.0095) abstains; S-6 loses its context and swaps to the parent.
        ({"family_margin_pgvector": 0.02}, None, "FQ-001"),
    ],
)
def test_sim_a_q1_and_its_follow_up_s6_on_pgvector(adapters, overrides, q1, s6):
    first = ask(adapters, SIM_A_Q1_PGVECTOR, "FQ-001", conf=0.99, retriever="pgvector", **overrides)
    assert answer(first) == q1
    follow_up = ask(
        adapters, SIM_A_S6_PGVECTOR, "FQ-001-P1", conf=0.99, context=q1, retriever="pgvector", **overrides
    )
    assert answer(follow_up) == s6


def test_family_margin_is_per_retriever(adapters):
    close = [("FQ-001", 0.60), ("FQ-002", 0.597)]
    assert ask(adapters, close, "FQ-001", retriever="pgvector").abstained
    assert not ask(adapters, close, "FQ-001", retriever="search").abstained
    assert not ask(adapters, close, "FQ-001", retriever="pgvector", family_margin_pgvector=0.0).abstained
    assert ask(adapters, close, "FQ-001", retriever="search", family_margin_search=0.05).abstained


def test_family_margin_abstains_when_another_family_is_too_close(adapters):
    kw = {"family_margin_search": 0.05}
    close = ask(adapters, [("FQ-001", 0.60), ("FQ-002", 0.58)], "FQ-001", **kw)
    assert close.abstained
    apart = ask(adapters, [("FQ-001", 0.60), ("FQ-002", 0.40)], "FQ-001", **kw)
    assert not apart.abstained
    same_family = ask(adapters, [("FQ-001", 0.60), ("FQ-001-P1", 0.59)], "FQ-001", **kw)
    assert not same_family.abstained


BUYBACK_Q = "how much buyback is assumed in the guide"


def test_topic_match_beats_a_passing_mention_within_the_score_window(adapters):
    pairs = [("FQ-001", 0.686), ("FQ-013", 0.572)]
    part = ask(adapters, pairs, "FQ-001", conf=0.98, question=BUYBACK_Q)
    assert part.match["block_id"] == "FQ-013" and part.match["confidence"] == 0.98


def test_topic_rule_is_a_tiebreak_it_cannot_lift_a_low_confidence_pick(adapters):
    pairs = [("FQ-001", 0.686), ("FQ-013", 0.572)]
    assert ask(adapters, pairs, "FQ-001", conf=0.6, question=BUYBACK_Q).abstained
    assert ask(adapters, pairs, None, conf=0.0, question=BUYBACK_Q).abstained


def test_topic_rule_ignores_candidates_outside_the_score_window_or_when_the_pick_matches(adapters):
    far = ask(adapters, [("FQ-001", 0.90), ("FQ-013", 0.40)], "FQ-001", question=BUYBACK_Q)
    assert far.match["block_id"] == "FQ-001"
    both = ask(adapters, [("FQ-013", 0.60), ("FQ-001", 0.65)], "FQ-013", question=BUYBACK_Q)
    assert both.match["block_id"] == "FQ-013"
    none = ask(adapters, [("FQ-001", 0.65), ("FQ-002", 0.64)], "FQ-001", question="what is the plan")
    assert none.match["block_id"] == "FQ-001"


def test_topic_rule_does_not_override_a_pick_that_covers_more_of_the_question(adapters):
    q = "Where did full-year EPS end up relative to guidance?"
    part = ask(adapters, [("FQ-022", 0.60), ("FQ-001", 0.60)], "FQ-022", question=q)
    assert part.match["block_id"] == "FQ-022"
    q2 = "could you give us the Q4 revenue and EPS"
    assert (
        ask(adapters, [("FQ-022", 0.60), ("FQ-001", 0.61)], "FQ-022", question=q2).match["block_id"]
        == "FQ-022"
    )


def test_topic_terms_expand_synonyms_and_match_whole_words():
    from app.retrieval.topic import topic_concepts, topic_matches

    groups = [["buyback", "buybacks", "share repurchase", "share repurchases"]]
    concepts = topic_concepts(BUYBACK_Q, groups)
    assert topic_matches("Capital deployment and share repurchase", concepts)
    assert not topic_matches("FY2027 EPS guidance", concepts)
    assert not topic_matches("Rebuybackable things", topic_concepts("buy", groups))
    assert not topic_matches(None, concepts)


def test_match_log_records_candidates_scores_and_the_pickers_choice_without_text(adapters):
    ask(adapters, [("FQ-001", 0.80), ("FQ-002", 0.40)], "FQ-001", conf=0.8)
    record = adapters.store.match_log[-1]
    assert record["candidates"] == [
        {"block_id": "FQ-001", "score": 0.8, "picked": True, "final": True, "picker_confidence": 0.8},
        {"block_id": "FQ-002", "score": 0.4, "picked": False, "final": False},
    ]
    assert record["confidence"] == 0.8


def test_match_log_keeps_the_models_choice_when_guard_1_swaps_to_the_parent(adapters):
    ask(adapters, [("FQ-001-P1", 0.70), ("FQ-001", 0.65)], "FQ-001-P1")
    record = adapters.store.match_log[-1]
    assert record["result_block_id"] == "FQ-001"
    assert [c["block_id"] for c in record["candidates"] if c["picked"]] == ["FQ-001-P1"]


def test_family_margin_groups_candidates_with_the_shared_family_key(adapters, monkeypatch):
    """#30 N3 (review): the margin must use `family_id`, the one rule shared with the search mapping."""
    from app.retrieval import core

    kw = {"family_margin_search": 0.05}
    pairs = [("FQ-001", 0.60), ("FQ-002", 0.58)]
    assert ask(adapters, pairs, "FQ-001", **kw).abstained
    monkeypatch.setattr(core, "family_id", lambda block_id: "one-family")
    assert not ask(adapters, pairs, "FQ-001", **kw).abstained


def test_match_log_exposes_each_swap_as_ids_and_numbers(adapters):
    """For the follow-up N1 issue: picked/final block, picker confidence, swapped score, final confidence."""
    ask(adapters, [("FQ-001-P1", 0.70), ("FQ-001", 0.65)], "FQ-001-P1", conf=0.95)
    record = adapters.store.match_log[-1]
    picked = next(c for c in record["candidates"] if c["picked"])
    final = next(c for c in record["candidates"] if c["final"])
    assert (picked["block_id"], final["block_id"]) == ("FQ-001-P1", "FQ-001")
    assert (picked["picker_confidence"], final["score"], record["confidence"]) == (0.95, 0.65, 0.95)
    assert record["result_block_id"] == "FQ-001"  # confidence after a swap is still the picker's
    allowed = {"block_id", "score", "picked", "final", "picker_confidence"}
    assert all(set(c) <= allowed for c in record["candidates"])


# --- #46 option C: flag answers a guard swapped ---------------------------------------------------------


def swap_fields(part):
    return part.to_dict()["guard_swapped"], part.to_dict()["picked_block_id"]


def test_answer_without_a_swap_is_not_flagged(adapters):
    part = ask(adapters, [("FQ-001", 0.80), ("FQ-002", 0.40)], "FQ-001")
    assert part.match["block_id"] == "FQ-001"
    assert swap_fields(part) == (False, None)


def test_child_to_parent_swap_is_flagged_with_the_picked_id_only(adapters):
    part = ask(adapters, [("FQ-001-P1", 0.70), ("FQ-001", 0.65)], "FQ-001-P1", conf=0.95)
    assert part.match["block_id"] == "FQ-001"
    assert swap_fields(part) == (True, "FQ-001-P1")
    assert part.match["confidence"] == 0.95  # unchanged: option C labels, it does not rescale
    child_text = adapters.store.get_block("FQ-001-P1")["answer_bullets"][0]
    assert child_text not in json.dumps(part.to_dict())


def test_topic_tiebreak_swap_to_another_family_is_flagged(adapters):
    part = ask(adapters, [("FQ-001", 0.686), ("FQ-013", 0.572)], "FQ-001", conf=0.98, question=BUYBACK_Q)
    assert part.match["block_id"] == "FQ-013"
    assert swap_fields(part) == (True, "FQ-001")


@pytest.mark.parametrize(
    ("pairs", "pick", "conf", "kw"),
    [
        ([("FQ-001-P1", 0.70), ("FQ-001", 0.65)], "FQ-001-P1", 0.5, {}),  # swapped, then below threshold
        ([("FQ-001", 0.60), ("FQ-002", 0.595)], "FQ-001", 0.9, {"family_margin_search": 0.05}),
        ([("FQ-001", 0.60)], None, 0.0, {}),
    ],
)
def test_abstains_are_never_flagged(adapters, pairs, pick, conf, kw):
    part = ask(adapters, pairs, pick, conf=conf, **kw)
    assert part.abstained and swap_fields(part) == (False, None)


def test_rule_redirect_is_not_flagged(adapters):
    adapters.picker = FixedPicker("FQ-001", 0.9)
    part = RetrievalCore(adapters, make_settings()).ask("Any comment on the acquisition rumors?").parts[0]
    assert part.deterministic and swap_fields(part) == (False, None)


# --- #65 part 2 (D3): IR-only "low retrieval support" flag; no change to confidence or abstain ----------


def low(part):
    return part.to_dict()["low_retrieval_support"]


@pytest.mark.parametrize(
    ("retriever", "score", "expected"),
    [("search", 0.386, True), ("search", 0.50, False), ("pgvector", 0.55, True), ("pgvector", 0.60, False)],
)
def test_answer_below_the_retrievers_floor_is_flagged_low_support(adapters, retriever, score, expected):
    part = ask(adapters, [("FQ-021", score)], "FQ-021", conf=0.99, retriever=retriever)
    assert part.match["block_id"] == "FQ-021" and not part.abstained
    assert part.match["confidence"] == 0.99  # a label only: confidence and abstain are unchanged
    assert low(part) is expected


def test_low_support_uses_the_answered_blocks_score_after_a_guard_swap(adapters):
    part = ask(adapters, [("FQ-001-P1", 0.70), ("FQ-001", 0.45)], "FQ-001-P1", conf=0.95)
    assert part.match["block_id"] == "FQ-001" and low(part) is True


def test_low_support_floors_are_per_retriever_settings(adapters):
    kw = {"low_retrieval_floor_search": 0.30, "low_retrieval_floor_pgvector": 0.90}
    assert low(ask(adapters, [("FQ-021", 0.386)], "FQ-021", **kw)) is False
    assert low(ask(adapters, [("FQ-021", 0.85)], "FQ-021", retriever="pgvector", **kw)) is True


def test_abstains_and_rule_redirects_are_never_flagged_low_support(adapters):
    assert low(ask(adapters, [("FQ-021", 0.20)], "FQ-021", conf=0.5)) is False
    adapters.picker = FixedPicker("FQ-001", 0.9)
    part = RetrievalCore(adapters, make_settings()).ask("Any comment on the acquisition rumors?").parts[0]
    assert part.deterministic and low(part) is False
