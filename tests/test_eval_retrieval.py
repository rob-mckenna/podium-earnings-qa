"""M7 S2 retrieval suite (plan v2 S2, app/eval/METRICS.md §3, #84): RetrievalCore driven directly with
`mode='eval'` (ask semantics), part-level scoring, per-stage p50/p95, the search-vs-pgvector A/B with per-part
diffs, and the advisory in-sample #84 floor sweep on the post-guard top score stored for every part.

Scoring cases run the real suite and the real EvalRunner (row sanitiser, store, metrics) on a scripted core,
so each case controls exactly what RetrievalCore returned; the mock cases drive the real RetrievalCore on the
mock adapters and hold redirect recall at 100% and every other figure at its measured regression floor.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from app.adapters.factory import build_adapters
from app.adapters.mock_store_speech import InMemoryStore
from app.eval import core
from app.eval import retrieval as rs
from app.eval.core import CHAT_ADAPTERS, EvalRunner, RunOptions, result_row
from app.eval.store import InMemoryEvalStore
from app.retrieval.core import AskResult, PartResult
from tests.conftest import make_settings
from tests.test_eval_contract import BASELINE, errors
from tests.test_eval_core import FakeClock

DATA_DIR = Path(__file__).resolve().parent.parent / "data"
ITEMS = rs.load_items(DATA_DIR)
BY_QUESTION = {item["question"]: item_id for item_id, item in ITEMS.items()}
FLOORS = [0.3, 0.35, 0.4, 0.45, 0.5, 0.55, 0.6, 0.65, 0.7, 0.75, 0.8]
METRICS_MD = (DATA_DIR.parent / "app" / "eval" / "METRICS.md").read_text(encoding="utf-8")


def rs_metrics_section(start: str, end: str) -> str:
    text = METRICS_MD[METRICS_MD.index(start) :]
    return text[: text.index(end)] if end in text else text


# ---------------------------------------------------------------- scripted core


def answer(block, *, cands=None, conf=0.9, swapped_from=None, low=False, timings=None):
    """An answered part. `cands` = (block, score) in retrieval-score order (default: the block at 0.9)."""
    return {
        "kind": "answer",
        "block": block,
        "cands": list(cands) if cands is not None else [(block, 0.9)],
        "conf": conf,
        "picked": swapped_from or block,
        "final": block,
        "swapped": swapped_from is not None,
        "low": low,
        "timings": timings,
    }


def abstain(*, cands=(), final=None, picked=None, conf=0.0, timings=None):
    """An abstained part: `final` = the post-guard block when the guards passed but confidence was too low."""
    return {
        "kind": "abstain",
        "cands": list(cands),
        "conf": conf,
        "picked": picked,
        "final": final,
        "timings": timings,
    }


def rule(block, rule_id="RULE-01", timings=None):
    return {"kind": "rule", "block": block, "rule_id": rule_id, "timings": timings}


def _part(spec: dict[str, Any], i: int, retriever: str, mode: str) -> tuple[PartResult, dict[str, Any]]:
    timings = spec["timings"] or {"rules_ms": 1, "split_ms": 2, "pick_ms": 3, "total_ms": 10}
    result = PartResult(text=f"part {i}", timings=dict(timings))
    candidates: list[dict[str, Any]] = []
    confidence = 0.0
    if spec["kind"] == "rule":
        result.deterministic, result.rule_id, result.abstained = True, spec["rule_id"], False
        result.match = {"block_id": spec["block"], "confidence": 1.0}
        confidence = 1.0
    else:
        confidence = spec["conf"]
        candidates = [
            {"block_id": b, "score": s, "picked": b == spec["picked"], "final": b == spec["final"]}
            for b, s in spec["cands"]
        ]
        if spec["kind"] == "answer":
            result.abstained = False
            result.match = {"block_id": spec["block"], "confidence": confidence}
            result.guard_swapped = spec["swapped"]
            result.picked_block_id = spec["picked"] if spec["swapped"] else None
            result.low_retrieval_support = spec["low"]
    record = {
        "mode": mode,
        "question": "scripted question text",
        "sub_index": i,
        "retriever": retriever,
        "result_block_id": result.match["block_id"] if result.match else None,
        "abstained": result.abstained,
        "rule_id": result.rule_id,
        "confidence": confidence,
        "candidates": candidates,
        "timings": result.timings,
    }
    return result, record


class ScriptedCore:
    """Stands in for RetrievalCore: a scripted AskResult per item (and retriever), with one match_log record
    per part written through the adapters' store exactly as the real core does."""

    def __init__(self, adapters: Any, script: dict, calls: list) -> None:
        self.adapters, self.script, self.calls = adapters, script, calls

    def ask(self, question, context_block_id=None, retriever=None, *, mode="ask", **_):
        item_id = BY_QUESTION[question]
        self.calls.append(
            {"item_id": item_id, "context": context_block_id, "retriever": retriever, "mode": mode}
        )
        specs = self.script.get((item_id, retriever), self.script.get(item_id))
        if isinstance(specs, Exception):
            raise specs
        parts = []
        for i, spec in enumerate(specs):
            result, record = _part(spec, i, retriever, mode)
            self.adapters.store.log_match(record)
            parts.append(result)
        return AskResult(question=question, retriever=retriever, parts=parts)


def fake_adapters() -> SimpleNamespace:
    return SimpleNamespace(**{name: object() for name in CHAT_ADAPTERS}, store=InMemoryStore())


def run(script: dict, items, *, retriever="search", repeats=1, settings=None):
    calls: list[dict[str, Any]] = []
    settings = settings or make_settings()
    suite = rs.RetrievalSuite(
        settings, items=ITEMS, core_factory=lambda adapters, s: ScriptedCore(adapters, script, calls)
    )
    clock, store, adapters = FakeClock(), InMemoryEvalStore(), fake_adapters()
    runner = EvalRunner(settings, adapters, store, {"retrieval": suite}, clock=clock, sleep=clock.sleep)
    detail = runner.run(
        RunOptions(suite="retrieval", retriever=retriever, repeats=repeats, item_ids=tuple(items))
    )
    rows, _ = store.list_results(detail["run_id"], 0, 100_000)
    return SimpleNamespace(
        detail=detail, rows=rows, metrics=detail["metrics"], calls=calls, adapters=adapters
    )


def metric(metrics, name, *, retriever="search", variant=None, stage=None):
    (row,) = [
        r
        for r in metrics["rows"]
        if r["name"] == name
        and r["retriever"] == retriever
        and r["variant"] == variant
        and r["stage"] == stage
    ]
    return row


def first(metrics, name, **kw) -> tuple:
    s = metric(metrics, name, **kw)["per_repeat"][0]
    return s["num"], s["den"], s["value"]


def row_of(rows, item_id, part=0, retriever="search", repeat=1):
    (row,) = [
        r
        for r in rows
        if (r["item_id"], r["part"], r["retriever"], r["repeat"]) == (item_id, part, retriever, repeat)
    ]
    return row


# ---------------------------------------------------------------- top-1, top-3, synonyms


def test_top1_counts_the_acceptable_parent_on_lenient_only():
    r = run({"E-001": [answer("FQ-001")], "E-018": [answer("FQ-016")]}, ["E-001", "E-018"])
    row = row_of(r.rows, "E-001")
    assert row["expected"] == {
        "expected_id": "FQ-001-P1",
        "acceptable_ids": ["FQ-001"],
        "kind": "follow_up",
        "context_id": "FQ-001",
    }
    assert (row["ok"], row["ok_strict"], row["actual"]["outcome"]) == (True, False, "correct")
    assert first(r.metrics, "top1", variant="lenient") == (2, 2, 1.0)
    assert first(r.metrics, "top1", variant="strict") == (1, 2, 0.5)
    assert first(r.metrics, "confident_wrong")[:2] == (0, 2)


def test_top3_ranks_the_answered_block_first_then_the_post_guard_candidates():
    cands4 = [("FQ-001", 0.9), ("FQ-002", 0.8), ("FQ-003", 0.7), ("FQ-017", 0.6)]
    script = {
        # wrong answer; the expected block is third in post-guard order (answered block first)
        "E-018": [
            answer("FQ-013", cands=[("FQ-020", 0.95), ("FQ-013", 0.9), ("FQ-016", 0.6), ("FQ-001", 0.5)])
        ],
        # abstained below threshold; the guards kept FQ-017, so it ranks first despite the lowest score
        "E-021": [abstain(cands=cands4, final="FQ-017", picked="FQ-017", conf=0.6)],
        # the expected block is fourth: not a top-3 hit
        "E-022": [abstain(cands=cands4, picked="FQ-001", conf=0.0)],
        # a rule redirect is rank 1
        "E-081": [rule("FQ-R01")],
    }
    r = run(script, list(script))
    assert first(r.metrics, "top3", variant="lenient") == (3, 4, 0.75)
    assert first(r.metrics, "top1", variant="lenient") == (1, 4, 0.25)
    e021 = row_of(r.rows, "E-021")["actual"]
    assert [c["block_id"] for c in e021["candidates"]] == ["FQ-017", "FQ-001", "FQ-002", "FQ-003"]
    assert (e021["top_block_id"], e021["top_score"], e021["outcome"]) == ("FQ-017", 0.6, "abstain")
    e018 = row_of(r.rows, "E-018")["actual"]
    assert [c["block_id"] for c in e018["candidates"]][:3] == ["FQ-013", "FQ-020", "FQ-016"]
    assert (e018["top_block_id"], e018["top_score"]) == ("FQ-013", 0.9)


def test_synonym_recall_is_strict_and_lenient_and_synonyms_stay_in_top1():
    script = {
        "E-093": [answer("FQ-003")],
        "E-095": [answer("FQ-003")],  # expected FQ-003-P2, acceptable parent FQ-003
        "E-094": [abstain(cands=[("FQ-003", 0.4)])],
        "E-018": [answer("FQ-016")],  # paraphrase: in top-1, not in synonym recall
    }
    r = run(script, list(script))
    assert first(r.metrics, "synonym_recall", variant="lenient") == (2, 3, pytest.approx(2 / 3))
    assert first(r.metrics, "synonym_recall", variant="strict") == (1, 3, pytest.approx(1 / 3))
    assert first(r.metrics, "top1", variant="lenient") == (3, 4, 0.75)
    assert first(r.metrics, "top1", variant="strict") == (2, 4, 0.5)


# ---------------------------------------------------------------- abstains and confident-wrong


def test_abstain_precision_is_undefined_when_nothing_abstained():
    r = run({"E-018": [answer("FQ-016")]}, ["E-018"])
    row = metric(r.metrics, "abstain_precision")
    assert row["per_repeat"] == [{"value": None, "num": 0, "den": 0}]
    assert (row["mean"], row["verdict"]) == (None, "n/a")
    assert metric(r.metrics, "no_answer_on_abstain")["verdict"] == "n/a"  # no ABSTAIN item in the run


def test_abstain_precision_is_abstained_abstain_items_over_all_abstains():
    script = {"E-105": [abstain(cands=[("FQ-020", 0.4)])], "E-018": [abstain(cands=[("FQ-016", 0.5)])]}
    r = run(script, list(script))
    assert first(r.metrics, "abstain_precision") == (1, 2, 0.5)


def test_an_answer_on_an_abstain_item_fails_no_answer_and_counts_as_confident_wrong():
    script = {"E-105": [answer("FQ-020", cands=[("FQ-020", 0.41)])], "E-106": [abstain()]}
    r = run(script, list(script))
    row = row_of(r.rows, "E-105")
    assert row["expected"]["expected_id"] == "ABSTAIN"
    assert (row["actual"]["outcome"], row["ok"], row["ok_strict"]) == ("wrong", False, False)
    assert row_of(r.rows, "E-106")["actual"]["outcome"] == "correct"
    assert first(r.metrics, "no_answer_on_abstain") == (1, 2, 0.5)
    cw = metric(r.metrics, "confident_wrong")
    assert (cw["per_repeat"][0]["num"], cw["verdict"]) == (1, "fail")
    assert first(r.metrics, "abstain_precision") == (1, 1, 1.0)
    assert r.detail["confident_wrong"] == 1 and r.detail["verdict"] == "fail"


def test_a_guard_swapped_answer_at_0_69_counts_as_confident_wrong():
    swapped = answer("FQ-013", conf=0.69, swapped_from="FQ-016", cands=[("FQ-016", 0.8), ("FQ-013", 0.7)])
    r = run({"E-018": [swapped], "E-019": [answer("FQ-020", low=True)]}, ["E-018", "E-019"])
    actual = row_of(r.rows, "E-018")["actual"]
    assert (actual["guard_swapped"], actual["confidence"], actual["picked_block_id"]) == (
        True,
        0.69,
        "FQ-016",
    )
    assert actual["outcome"] == "wrong" and actual["block_id"] == "FQ-013"
    assert row_of(r.rows, "E-019")["actual"]["low_retrieval_support"] is True
    assert first(r.metrics, "confident_wrong")[:2] == (2, 2)  # no confidence clause; low support still counts


def test_an_unlabelled_extra_part_is_counted_separately_and_never_as_confident_wrong():
    r = run({"E-018": [answer("FQ-016"), answer("FQ-001")]}, ["E-018"])
    extra = row_of(r.rows, "E-018", part=1)
    assert extra["expected"]["expected_id"] is None and extra["actual"]["outcome"] == "unlabelled"
    assert extra["ok"] is None and extra["actual"]["published_parts"] == 2
    assert first(r.metrics, "unlabelled_parts")[0] == 1
    assert first(r.metrics, "confident_wrong")[:2] == (0, 1)
    assert [s["part"] for s in r.metrics["stability"]] == [0]


# ---------------------------------------------------------------- redirects and multi-part


def test_redirect_recall_counts_rule_redirects_only():
    script = {"E-081": [answer("FQ-R01")], "E-082": [rule("FQ-R01")]}  # E-081: right block, via retrieval
    r = run(script, list(script))
    assert first(r.metrics, "redirect_recall") == (1, 2, 0.5)
    assert first(r.metrics, "top1", variant="lenient") == (2, 2, 1.0)
    assert metric(r.metrics, "redirect_recall")["verdict"] == "fail"  # 100% every repeat, mock too


def test_the_redirect_part_of_a_multi_part_item_is_counted():
    r = run({"E-122": [rule("FQ-R01"), answer("FQ-010")]}, ["E-122"])
    assert first(r.metrics, "redirect_recall") == (1, 1, 1.0)
    assert first(r.metrics, "multi_part_coverage", variant="lenient") == (1, 1, 1.0)
    assert metric(r.metrics, "top1", variant="lenient")["verdict"] == "n/a"  # multi-part is not in top-1
    rule_row = row_of(r.rows, "E-122")["actual"]
    assert (rule_row["deterministic"], rule_row["rule_id"], rule_row["top_score"]) == (True, "RULE-01", None)


def test_one_wrong_part_fails_its_multi_part_item_and_a_missing_part_is_not_answered():
    script = {
        "E-115": [answer("FQ-013"), answer("FQ-020")],  # part 1 expects FQ-015 (or FQ-013)
        "E-116": [answer("FQ-003"), answer("FQ-003-P1")],
        "E-117": [answer("FQ-007")],  # part 1 never published
    }
    r = run(script, list(script))
    assert [row_of(r.rows, "E-115", p)["actual"]["outcome"] for p in (0, 1)] == ["correct", "wrong"]
    missing = row_of(r.rows, "E-117", 1)["actual"]
    assert (missing["outcome"], missing["missing_part"], missing["abstained"]) == ("abstain", True, True)
    assert first(r.metrics, "multi_part_coverage", variant="lenient") == (1, 3, pytest.approx(1 / 3))
    assert first(r.metrics, "confident_wrong")[:2] == (1, 6)
    assert {
        "code": "multi_part_below_7_of_9",
        "retriever": "search",
        "item_id": None,
        "part": None,
        "k": 1,
        "n": 3,
    } in r.metrics["flags"]


def test_follow_up_items_are_asked_in_eval_mode_with_their_context_id():
    r = run({"E-001": [answer("FQ-001-P1")], "E-018": [answer("FQ-016")]}, ["E-001", "E-018"])
    assert r.calls == [
        {"item_id": "E-001", "context": "FQ-001", "retriever": "search", "mode": "eval"},
        {"item_id": "E-018", "context": None, "retriever": "search", "mode": "eval"},
    ]
    assert first(r.metrics, "follow_up_accuracy", variant="strict") == (1, 1, 1.0)
    assert len(r.adapters.store.match_log) == 2  # the core's match_log rows are still written


def test_a_failed_item_records_an_error_row_for_every_labelled_part():
    r = run(
        {"E-115": RuntimeError("quotes the question: buyback"), "E-018": [answer("FQ-016")]},
        ["E-115", "E-018"],
    )
    rows = [row_of(r.rows, "E-115", p)["actual"] for p in (0, 1)]
    assert [(a["outcome"], a["error_class"], a["top_score"]) for a in rows] == [
        ("error", "RuntimeError", None)
    ] * 2
    assert first(r.metrics, "multi_part_coverage", variant="lenient") == (0, 1, 0.0)
    assert first(r.metrics, "confident_wrong")[:2] == (0, 3)
    assert "buyback" not in json.dumps(r.rows)


# ---------------------------------------------------------------- top score, #84 floor sweep, latency


def test_an_abstained_part_keeps_its_top_score_and_the_floor_sweep_labels_every_part():
    script = {
        "E-018": [answer("FQ-016", cands=[("FQ-016", 0.9)])],  # correct: not positive
        "E-019": [answer("FQ-020", cands=[("FQ-020", 0.5)])],  # wrong: positive
        "E-105": [abstain(cands=[("FQ-020", 0.4), ("FQ-001", 0.3)])],  # ABSTAIN part: always positive
        "E-021": [
            abstain(cands=[("FQ-017", 0.35)], picked="FQ-017", conf=0.5)
        ],  # top acceptable: not positive
        "E-081": [rule("FQ-R01")],  # no top score: outside the sweep
    }
    r = run(script, list(script))
    oos = row_of(r.rows, "E-105")["actual"]
    assert (oos["abstained"], oos["top_block_id"], oos["top_score"]) == (True, "FQ-020", 0.4)
    assert row_of(r.rows, "E-021")["actual"]["top_score"] == 0.35
    sweep = {f["floor"]: f for f in r.metrics["floor_sweep"] if f["retriever"] == "search"}
    assert sorted(sweep) == FLOORS
    got = {fl: (sweep[fl]["flagged"], sweep[fl]["true_positives"], sweep[fl]["positives"]) for fl in sweep}
    assert (
        got[0.3] == (0, 0, 2) and got[0.4] == (1, 0, 2) and got[0.45] == (2, 1, 2) and got[0.55] == (3, 2, 2)
    )
    assert got[0.8] == (3, 2, 2)
    assert (sweep[0.3]["precision"], sweep[0.3]["recall"]) == (None, 0.0)
    assert (sweep[0.45]["precision"], sweep[0.45]["recall"]) == (0.5, 0.5)
    assert (sweep[0.55]["precision"], sweep[0.55]["recall"]) == (pytest.approx(2 / 3), 1.0)
    assert all(f["in_sample"] is True for f in r.metrics["floor_sweep"])


def test_stage_percentiles_are_nearest_rank_over_answered_and_abstained_parts():
    def t(total):
        return {
            "rules_ms": 1,
            "split_ms": 2,
            "embed_ms": 3,
            "search_ms": 4,
            "pick_ms": total // 2,
            "total_ms": total,
        }

    script = {
        "E-018": [answer("FQ-016", timings=t(10))],
        "E-019": [abstain(cands=[("FQ-020", 0.3)], timings=t(20))],
        "E-021": [answer("FQ-017", timings=t(40))],
        "E-022": [answer("FQ-017", timings=t(30))],
        "E-115": RuntimeError("boom"),  # error rows carry no timings
    }
    r = run(script, list(script))
    assert first(r.metrics, "stage_p50_ms", stage="total_ms") == (None, 4, 20)
    assert first(r.metrics, "stage_p95_ms", stage="total_ms") == (None, 4, 40)
    assert first(r.metrics, "stage_p95_ms", stage="pick_ms") == (None, 4, 20)
    assert metric(r.metrics, "stage_p50_ms", stage="pg_ms")["per_repeat"][0]["den"] == 0  # no part had pg_ms

    # 11 samples tell nearest-rank p95 (the 11th) from p90 (the 10th); pooled spans the repeats
    singles = [i for i, item in ITEMS.items() if item["kind"] == "paraphrase"][:11]
    r = run(
        {i: [answer("FQ-016", timings=t(10 * (n + 1)))] for n, i in enumerate(singles)}, singles, repeats=2
    )
    p95 = metric(r.metrics, "stage_p95_ms", stage="total_ms")
    assert [s["value"] for s in p95["per_repeat"]] == [110, 110]
    assert p95["pooled"] == {"value": 110, "num": None, "den": 22}
    assert first(r.metrics, "stage_p50_ms", stage="total_ms") == (None, 11, 60)


def test_stage_percentiles_leave_out_the_stages_a_part_did_not_run():
    """RetrievalCore reports every stage, 0 ms when it did not run (#150 note 1)."""

    def t(embed, search, pick, total):
        stages = (1, 2, embed, search, pick, 5, total)
        names = ("rules_ms", "split_ms", "embed_ms", "search_ms", "pick_ms", "pg_ms", "total_ms")
        return dict(zip(names, stages, strict=True))

    script = {
        "E-081": [rule("FQ-R01", timings=t(0, 0, 0, 8))],  # rule redirects: no embed, search or pick
        "E-082": [rule("FQ-R01", timings=t(0, 0, 0, 9))],
        "E-018": [answer("FQ-016", timings=t(7, 9, 11, 40))],
        "E-105": [abstain(timings=t(6, 8, 0, 20))],  # retrieval found nothing: no pick
    }
    r = run(script, list(script))
    assert first(r.metrics, "stage_p50_ms", stage="search_ms") == (None, 2, 8)
    assert first(r.metrics, "stage_p50_ms", stage="embed_ms") == (None, 2, 6)
    assert first(r.metrics, "stage_p50_ms", stage="pick_ms") == (None, 1, 11)
    for stage in ("rules_ms", "pg_ms", "total_ms"):
        assert metric(r.metrics, "stage_p50_ms", stage=stage)["per_repeat"][0]["den"] == 4, stage
    assert metric(r.metrics, "stage_p95_ms", stage="search_ms")["pooled"]["den"] == 2
    assert row_of(r.rows, "E-081")["timings"]["search_ms"] == 0  # the stored row is unchanged


def test_with_no_final_block_the_top_score_is_the_highest_scoring_candidate():
    """METRICS.md §3: the guards left no final block, so nothing is promoted above the best score."""
    script = {"E-019": [abstain(cands=[("FQ-020", 0.4), ("FQ-001", 0.6)], picked="FQ-020", conf=0.5)]}
    actual = row_of(run(script, list(script)).rows, "E-019")["actual"]
    assert (actual["top_block_id"], actual["top_score"]) == ("FQ-001", 0.6)
    assert [c["block_id"] for c in actual["candidates"]] == ["FQ-001", "FQ-020"]


def test_the_floor_sweep_report_says_it_pools_every_repeat():
    script = {"E-018": [answer("FQ-016")], "E-105": [abstain(cands=[("FQ-020", 0.4)])]}
    md = core.markdown(run(script, list(script), repeats=3).detail)
    assert "## #84 floor sweep (advisory, in-sample, pooled across all 3 repeats;" in md


# ---------------------------------------------------------------- A/B, stability, flags


def test_ab_diffs_list_only_the_parts_where_the_retrievers_disagree():
    script = {
        "E-018": [answer("FQ-016")],
        ("E-001", "search"): [answer("FQ-001-P1")],
        ("E-001", "pgvector"): [answer("FQ-001")],  # both correct, different blocks: a diff, not a flip
        ("E-105", "search"): [abstain(cands=[("FQ-020", 0.4)])],
        ("E-105", "pgvector"): [answer("FQ-020")],  # a flip
    }
    r = run(script, ["E-018", "E-001", "E-105"], retriever="both")
    assert r.metrics["ab_diffs"] == [
        {
            "item_id": "E-001",
            "part": 0,
            "search": {"n": 1, "correct_k": 1, "abstain_k": 0, "wrong_k": 0, "block_ids": ["FQ-001-P1"]},
            "pgvector": {"n": 1, "correct_k": 1, "abstain_k": 0, "wrong_k": 0, "block_ids": ["FQ-001"]},
        },
        {
            "item_id": "E-105",
            "part": 0,
            "search": {"n": 1, "correct_k": 1, "abstain_k": 0, "wrong_k": 0, "block_ids": ["ABSTAIN"]},
            "pgvector": {"n": 1, "correct_k": 0, "abstain_k": 0, "wrong_k": 1, "block_ids": ["FQ-020"]},
        },
    ]
    md = core.markdown(r.detail)
    assert "## A/B: search vs pgvector" in md
    assert "| top1 | strict | - | 100.0% | 50.0% | -50.0 pp |" in md
    assert "| no_answer_on_abstain | - | - | 100.0% | 0.0% | -100.0 pp |" in md
    disagreements = md.split("## A/B disagreements")[1].split("##")[0]
    assert "E-018" not in disagreements
    assert (
        "E-105 part 0" in disagreements and "flip" in disagreements.split("E-105 part 0")[1].splitlines()[0]
    )
    assert "flip" not in disagreements.split("E-001 part 0")[1].splitlines()[0]


def test_stability_and_flags_count_k_of_n_across_repeats():
    script = {"E-018": [answer("FQ-013")], "E-019": [answer("FQ-016")]}
    r = run(script, list(script), repeats=3)
    assert {
        "retriever": "search",
        "item_id": "E-018",
        "part": 0,
        "n": 3,
        "correct_k": 0,
        "correct_strict_k": 0,
        "abstain_k": 0,
        "wrong_k": 3,
    } in r.metrics["stability"]
    assert {
        "code": "e018_confident_wrong",
        "retriever": "search",
        "item_id": "E-018",
        "part": 0,
        "k": 3,
        "n": 3,
    } in r.metrics["flags"]
    assert {
        "code": "confident_wrong",
        "retriever": "search",
        "item_id": "E-018",
        "part": 0,
        "k": 3,
        "n": 3,
    } in r.metrics["flags"]
    assert not [f for f in r.metrics["flags"] if f["item_id"] == "E-019"]
    assert [s["num"] for s in metric(r.metrics, "top1", variant="lenient")["per_repeat"]] == [1, 1, 1]


def test_targets_follow_metrics_md_section_7():
    r = run({"E-018": [answer("FQ-016")]}, ["E-018"], settings=make_settings())
    azure = rs.targets(mock_azure=False)
    mock = rs.targets(mock_azure=True)
    assert azure[("confident_wrong", None)] == {
        "op": "==",
        "value": 0,
        "judged_on": "every_repeat",
        "scope": "azure",
    }
    assert azure[("no_answer_on_abstain", None)]["judged_on"] == "every_repeat"
    assert azure[("redirect_recall", None)] == {
        "op": "==",
        "value": 1,
        "judged_on": "every_repeat",
        "scope": "azure",
    }
    assert azure[("top1", "lenient")] == {"op": ">=", "value": 0.9, "judged_on": "mean", "scope": "azure"}
    assert azure[("abstain_precision", None)]["value"] == 0.95
    assert azure[("multi_part_coverage", "lenient")]["value"] == 0.8
    assert ("top1", "strict") not in azure  # strict is shown, never judged
    assert set(mock) == {("confident_wrong", None), ("redirect_recall", None)}
    assert mock[("confident_wrong", None)] == {
        "op": "<=",
        "value": 6,
        "judged_on": "every_repeat",
        "scope": "mock",
    }
    assert metric(r.metrics, "confident_wrong")["target"]["scope"] == "mock"


# Rob's named mock ceiling (METRICS.md §7, #8). Pinned here: adding an ID needs Rob's approval and this edit.
NAMED_MOCK_CEILING = {"E-032", "E-049", "E-059", "E-094", "E-095", "E-101"}


def test_the_mock_confident_wrong_ceiling_is_exactly_robs_six_items():
    assert frozenset(NAMED_MOCK_CEILING) == rs.MOCK_CONFIDENT_WRONG_CEILING
    section = rs_metrics_section("## 7. Targets", "\n## 8.")
    named = set(re.findall(r"E-[0-9]{3}", section))
    assert named == NAMED_MOCK_CEILING
    assert all(ITEMS[i]["kind"] != "multi_part" for i in NAMED_MOCK_CEILING)


def _wrong(item_id: str) -> dict:
    allowed = {ITEMS[item_id]["expected_id"], *(ITEMS[item_id].get("acceptable_ids") or [])}
    return answer(next(b for b in ("FQ-001", "FQ-002") if b not in allowed))


@pytest.mark.parametrize(
    ("mock_azure", "wrong_items", "verdict"),
    [
        (True, ["E-032", "E-101"], "pass"),  # inside the named ceiling
        (True, ["E-032", "E-018"], "fail"),  # E-018 is outside it, even though 2 <= 6
        (True, ["E-019"], "fail"),
        (False, ["E-032"], "fail"),  # Azure stays = 0
    ],
)
def test_a_mock_run_passes_confident_wrong_only_inside_the_named_ceiling(mock_azure, wrong_items, verdict):
    settings = make_settings() if mock_azure else make_settings(mock_azure=False, auth_mode="easyauth")
    script = {i: [_wrong(i)] for i in wrong_items}
    script["E-021"] = [answer("FQ-017")]
    r = run(script, list(script), repeats=2, settings=settings)
    row = metric(r.metrics, "confident_wrong")
    assert [s["num"] for s in row["per_repeat"]] == [len(wrong_items)] * 2
    assert row["verdict"] == verdict
    if verdict == "fail":
        assert r.detail["verdict"] == "fail"


def _margin_suite(blocks_by_margin: dict, seen: list):
    """A suite factory whose scripted core answers E-049 (expects FQ-020) by the margin it was given."""

    def factory(settings, adapters):
        seen.append(settings.family_margin_pgvector)

        def core_factory(a, s):
            block = blocks_by_margin[s.family_margin_pgvector]
            return ScriptedCore(a, {"E-049": [answer(block)]}, [])

        return rs.RetrievalSuite(settings, items=ITEMS, core_factory=core_factory)

    return factory


def test_an_item_can_be_rerun_at_an_overridden_margin_without_changing_the_default():
    settings, seen = make_settings(), []
    factory = _margin_suite({0.005: "FQ-001", 0.02: "FQ-020"}, seen)
    runs = rs.rerun_item(
        settings, fake_adapters(), "E-049", repeats=2, suite_factory=factory, family_margin_pgvector=0.02
    )
    assert [[r["actual"]["outcome"] for r in rows] for rows in runs] == [["correct"], ["correct"]]
    assert seen == [0.02] and settings.family_margin_pgvector == 0.005
    assert rs.PREVIOUS_FAMILY_MARGIN_PGVECTOR == 0.02


def _rule_g_suite(blocks_at_002: list[str], seen: list):
    """E-049 (expects FQ-020) answers `blocks_at_002[k]` on the k-th ask; any ask at another margin fails the
    test, so rule G can never rerun the item at the current margin."""

    def factory(settings, adapters):
        def core_factory(a, s):
            seen.append(s.family_margin_pgvector)
            assert s.family_margin_pgvector == 0.02, "rule G reruns at 0.02 only"
            return ScriptedCore(a, {"E-049": [answer(blocks_at_002[len(seen) - 1])]}, [])

        return rs.RetrievalSuite(settings, items=ITEMS, core_factory=core_factory)

    return factory


def _s8_detail(repeats: int, wrong: dict[int, str]) -> dict[str, Any]:
    """An S8 run detail (eval.run.detail.json) for E-049 on pgvector: `wrong` = {repeat: wrong block}."""
    rows = []
    for k in range(1, repeats + 1):
        block = wrong.get(k, "FQ-020")
        outcome = "wrong" if k in wrong else "correct"
        for retriever in ("search", "pgvector"):
            rows.append(
                {
                    "run_id": "s8",
                    "suite": "retrieval",
                    "retriever": retriever,
                    "repeat": k,
                    "item_id": "E-049",
                    "part": 0,
                    "expected": {"expected_id": "FQ-020"},
                    "actual": {
                        "block_id": block if retriever == "pgvector" else "FQ-020",
                        "outcome": outcome if retriever == "pgvector" else "correct",
                    },
                }
            )
    return {"run_id": "s8", "repeats": repeats, "items": {"rows": rows}}


def _rule_g(detail, blocks_at_002, seen=None):
    seen = [] if seen is None else seen
    factory = _rule_g_suite(blocks_at_002, seen)
    return rs.margin_revert_check(make_settings(), fake_adapters(), detail, "E-049", suite_factory=factory)


def test_rule_g_reverts_when_no_repeat_at_002_is_wrong():
    seen: list = []
    out = _rule_g(_s8_detail(3, {2: "FQ-001"}), ["FQ-020"] * 3, seen)
    assert seen == [0.02] * 3  # S8's repeats, all at 0.02, none at the current margin
    assert out["caused_by_margin"] is True
    assert out["action"] == "revert_margin"
    assert out["revert_family_margin_pgvector_to"] == 0.02
    assert out["needs_root_cause_issue"] is False
    assert out["s8_wrong"] == [{"repeat": 2, "part": 0, "block_id": "FQ-001", "expected_id": "FQ-020"}]
    assert out["wrong_at_margin"] == []
    assert out["s8_verdict"] == "fail"  # the S8 wrong answer itself is never waived


@pytest.mark.parametrize(
    "at_002",
    [
        ["FQ-001", "FQ-001", "FQ-001"],  # the same wrong answer at 0.02
        ["FQ-002", "FQ-002", "FQ-002"],  # a different wrong answer at 0.02 still counts as wrong
        ["FQ-020", "FQ-020", "FQ-002"],  # one wrong repeat among several is enough
    ],
    ids=["same-wrong", "different-wrong", "one-of-three"],
)
def test_rule_g_any_wrong_repeat_at_002_means_not_caused_and_s8_fails(at_002):
    out = _rule_g(_s8_detail(3, {1: "FQ-001"}), at_002)
    assert out["caused_by_margin"] is False
    assert out["action"] == "root_cause_issue"
    assert out["needs_root_cause_issue"] is True
    assert out["revert_family_margin_pgvector_to"] is None
    assert out["s8_verdict"] == "fail"
    assert out["wrong_at_margin"] == [
        {"repeat": k, "part": 0, "block_id": b} for k, b in enumerate(at_002, 1) if b != "FQ-020"
    ]


@pytest.mark.parametrize("repeats", [1, 2, 5])
def test_rule_g_reruns_with_s8s_repeat_count(repeats):
    seen: list = []
    out = _rule_g(_s8_detail(repeats, {1: "FQ-001"}), ["FQ-020"] * repeats, seen)
    assert len(seen) == repeats and out["repeats"] == repeats


@pytest.mark.parametrize("repeats", [None, 0, True, "3"])
def test_rule_g_has_no_default_repeat_count(repeats):
    detail = _s8_detail(2, {1: "FQ-001"})
    detail["repeats"] = repeats
    with pytest.raises(ValueError, match="s8_repeats"):
        _rule_g(detail, ["FQ-020"] * 3)
    del detail["repeats"]
    with pytest.raises(ValueError, match="s8_repeats"):
        _rule_g(detail, ["FQ-020"] * 3)


def test_rule_g_needs_an_s8_wrong_answer_on_pgvector_as_evidence():
    detail = _s8_detail(2, {})
    detail["items"]["rows"][0]["actual"]["outcome"] = "wrong"  # a search-side wrong is not margin evidence
    with pytest.raises(ValueError, match="no_s8_wrong_answer"):
        _rule_g(detail, ["FQ-020"] * 2)


def test_rule_g_never_ends_a_wrong_answer_as_pass():
    """Exhaustive over 2 repeats x {clean, same wrong, different wrong} at 0.02: every outcome is a fail."""
    choices = ["FQ-020", "FQ-001", "FQ-002"]
    for a in choices:
        for b in choices:
            out = _rule_g(_s8_detail(2, {1: "FQ-001"}), [a, b])
            assert out["s8_verdict"] == "fail"
            assert out["caused_by_margin"] is (a == b == "FQ-020")
            assert out["caused_by_margin"] is not out["needs_root_cause_issue"]


def test_metrics_md_states_rule_g():
    section = " ".join(rs_metrics_section("## 8. S8 procedure", "## 9.").split())
    for phrase in (
        "SQUAD_BOOTSTRAP.md §8",
        "the S8 wrong answer itself",
        "same number of repeats",
        "no repeat at 0.02 gives a wrong answer",
        "different wrong answer at 0.02 still counts as wrong",
        "own root-cause issue",
        "never passes silently",
    ):
        assert phrase in section, phrase


def test_metrics_rows_and_the_run_detail_match_the_contract():
    script = {
        "E-018": [answer("FQ-016"), answer("FQ-001")],
        "E-105": [abstain(cands=[("FQ-020", 0.4)])],
        "E-122": [rule("FQ-R01"), answer("FQ-010")],
        "E-115": RuntimeError("x"),
        ("E-001", "pgvector"): [answer("FQ-001")],
        ("E-001", "search"): [abstain()],
    }
    r = run(script, ["E-018", "E-105", "E-122", "E-115", "E-001"], retriever="both", repeats=2)
    assert errors(r.metrics, "eval.common.json", "/$defs/metrics") == []
    assert errors(r.detail, "eval.run.detail.json") == []
    for row in r.rows:
        assert errors(result_row(row), "eval.result.json") == []
    assert r.metrics["ab_diffs"] and r.metrics["floor_sweep"] and r.metrics["stability"]


# ---------------------------------------------------------------- the real core on the mock adapters

# Measured on the mock (lexical BM25 + mock picker). pgvector answers the same blocks except E-117 part 1
# (it abstains) and ranks some candidates differently (top-3). Floors are regression floors, not targets: a
# figure may rise, never fall.
_SHARED_FLOORS = {
    ("top1", "lenient"): 35 / 104,
    ("top1", "strict"): 35 / 104,
    ("synonym_recall", "lenient"): 7 / 12,
    ("follow_up_accuracy", "lenient"): 10 / 28,
    ("no_answer_on_abstain", None): 1,
}
MOCK_FLOORS = {
    "search": {
        **_SHARED_FLOORS,
        ("top3", "lenient"): 89 / 104,
        ("top3", "strict"): 87 / 104,
        ("multi_part_coverage", "lenient"): 4 / 9,
        ("abstain_precision", None): 10 / 79,
    },
    "pgvector": {
        **_SHARED_FLOORS,
        ("top3", "lenient"): 87 / 104,
        ("top3", "strict"): 85 / 104,
        ("multi_part_coverage", "lenient"): 3 / 9,
        ("abstain_precision", None): 10 / 80,
    },
}
# The mock's confident-wrong parts (both retrievers): lexical-mock artefacts, Rob's named ceiling (METRICS.md
# §7). A wrong part outside it fails the run; none may be added without Rob's approval.
MOCK_WRONG = {(i, 0) for i in NAMED_MOCK_CEILING}


@pytest.fixture(scope="module")
def mock_run():
    settings = make_settings()
    adapters = build_adapters(settings)
    suite = rs.retrieval_suite(settings, adapters)
    clock, store = FakeClock(), InMemoryEvalStore()
    runner = EvalRunner(settings, adapters, store, {"retrieval": suite}, clock=clock, sleep=clock.sleep)
    detail = runner.run(RunOptions(suite="retrieval", retriever="both", repeats=2))
    rows, _ = store.list_results(detail["run_id"], 0, 100_000)
    return SimpleNamespace(
        detail=detail, rows=rows, metrics=detail["metrics"], adapters=adapters, runner=runner
    )


def test_mock_run_succeeds_on_the_pinned_baseline(mock_run):
    d = mock_run.detail
    assert d["status"] == "succeeded" and d["baseline"] == "m7-v1"
    assert d["progress"] == {"done": 2 * 2 * 123, "total": 2 * 2 * 123}
    labelled = [r for r in mock_run.rows if r["expected"]["expected_id"] is not None]
    assert len(labelled) == 2 * 2 * BASELINE["eval_set"]["parts"]
    assert errors(mock_run.metrics, "eval.common.json", "/$defs/metrics") == []
    assert mock_run.runner.pacer.in_call_waits == 0  # every picker/splitter call was reserved before its item


@pytest.mark.parametrize("retriever", ["search", "pgvector"])
def test_mock_redirect_recall_is_100_percent_every_repeat(mock_run, retriever):
    row = metric(mock_run.metrics, "redirect_recall", retriever=retriever)
    assert [(s["num"], s["den"]) for s in row["per_repeat"]] == [(13, 13), (13, 13)]
    assert row["verdict"] == "pass"


@pytest.mark.parametrize("retriever", ["search", "pgvector"])
def test_mock_figures_hold_their_measured_regression_floors(mock_run, retriever):
    for (name, variant), floor in MOCK_FLOORS[retriever].items():
        row = metric(mock_run.metrics, name, retriever=retriever, variant=variant)
        assert row["min"] is not None and row["min"] >= floor - 1e-9, (name, variant, row["min"], floor)
    wrong = {
        (r["item_id"], r["part"])
        for r in mock_run.rows
        if r["retriever"] == retriever and r["actual"]["outcome"] == "wrong"
    }
    assert wrong <= MOCK_WRONG, sorted(wrong - MOCK_WRONG)


@pytest.mark.parametrize("retriever", ["search", "pgvector"])
def test_the_mock_run_passes_confident_wrong_on_the_named_ceiling(mock_run, retriever):
    row = metric(mock_run.metrics, "confident_wrong", retriever=retriever)
    assert row["verdict"] == "pass" and row["max"] <= len(NAMED_MOCK_CEILING)


def test_mock_run_is_deterministic_across_repeats(mock_run):
    for row in mock_run.metrics["rows"]:
        if row["unit"] != "ms":
            assert row["per_repeat"][0] == row["per_repeat"][1], row["name"]
    for s in mock_run.metrics["stability"]:
        assert s["n"] == 2 and 2 in (s["correct_k"], s["abstain_k"], s["wrong_k"]), s


def test_mock_abstained_and_out_of_scope_parts_store_their_top_score(mock_run):
    oos = [r for r in mock_run.rows if r["expected"]["kind"] == "out_of_scope"]
    assert len(oos) == 2 * 2 * 10
    assert all(r["actual"]["top_score"] is not None and r["actual"]["top_block_id"] for r in oos)
    abstained = [r for r in mock_run.rows if r["actual"]["abstained"] and not r["actual"]["missing_part"]]
    assert abstained and all(
        r["actual"]["top_score"] is not None for r in abstained if r["actual"]["candidates"]
    )
    # null only for rule redirects, errors and a part retrieval found nothing for (mock: E-015)
    no_top = {
        (r["item_id"], r["actual"]["deterministic"])
        for r in mock_run.rows
        if r["actual"]["top_score"] is None
        and not r["actual"]["candidates"]
        and not r["actual"]["missing_part"]
    }
    assert {i for i, det in no_top if not det} == {"E-015"}
    rules = [r for r in mock_run.rows if r["actual"]["deterministic"]]
    assert rules and all(r["actual"]["top_score"] is None for r in rules)


def test_mock_floor_sweep_matches_the_stored_rows(mock_run):
    for retriever in ("search", "pgvector"):
        sweep = [f for f in mock_run.metrics["floor_sweep"] if f["retriever"] == retriever]
        assert [f["floor"] for f in sweep] == FLOORS
        scored = [
            r
            for r in mock_run.rows
            if r["retriever"] == retriever
            and r["actual"]["top_score"] is not None
            and r["expected"]["expected_id"] is not None
        ]
        for f in sweep:
            flagged = [r for r in scored if r["actual"]["top_score"] < f["floor"]]
            allowed = [{r["expected"]["expected_id"], *r["expected"]["acceptable_ids"]} for r in scored]
            positive = [r["actual"]["top_block_id"] not in a for r, a in zip(scored, allowed, strict=True)]
            assert f["flagged"] == len(flagged) and f["positives"] == sum(positive)


def test_mock_ab_diffs_are_exactly_the_disagreeing_parts(mock_run):
    def summary(retriever, item_id, part):
        mine = [
            r
            for r in mock_run.rows
            if (r["retriever"], r["item_id"], r["part"]) == (retriever, item_id, part)
        ]
        blocks = {r["actual"]["block_id"] or "ABSTAIN" for r in mine}
        return sorted(r["actual"]["outcome"] for r in mine), blocks

    keys = {(r["item_id"], r["part"]) for r in mock_run.rows if r["expected"]["expected_id"] is not None}
    expected = {k for k in keys if summary("search", *k) != summary("pgvector", *k)}
    assert {(d["item_id"], d["part"]) for d in mock_run.metrics["ab_diffs"]} == expected
    assert ("E-117", 1) in expected  # pgvector abstains where search answers


def test_mock_eval_writes_match_log_rows_in_eval_mode_and_keeps_text_out_of_rows(mock_run):
    log = mock_run.adapters.store.match_log
    assert log and {r["mode"] for r in log} == {"eval"}
    dumped = json.dumps([mock_run.rows, mock_run.metrics])
    leaked = [i for i, item in ITEMS.items() if item["question"] in dumped]
    assert leaked == []
    assert "approved_answer" not in dumped and "rationale" not in dumped


# ---------------------------------------------------------------- A6: eval = ask semantics


@pytest.mark.parametrize(
    ("item_id", "retriever"),
    [
        ("E-001", "search"),
        ("E-115", "pgvector"),
        ("E-081", "search"),
        ("E-105", "pgvector"),
        ("E-004", "search"),
    ],
)
def test_the_suite_answers_exactly_like_practice_ask(
    ingested, ingested_settings, role_client, item_id, retriever
):
    adapters, _ = ingested
    item = ITEMS[item_id]
    suite = rs.retrieval_suite(ingested_settings, adapters)
    result, _records = suite.ask(adapters, ingested_settings, item, retriever)

    body = {"question": item["question"], "retriever": retriever}
    if item.get("context_id"):
        body["context_block_id"] = item["context_id"]
    before = len(adapters.store.match_log)
    response = role_client("Admin").post("/api/practice/ask", json=body)
    assert response.status_code == 200
    api = response.json()
    api_records = adapters.store.match_log[before:]

    def comparable(payload):
        payload = json.loads(json.dumps(payload))
        for part in payload["parts"]:
            part.pop("timings")
        return payload

    assert comparable(result.to_dict()) == comparable(api)

    def scored(rows):
        return [{**r, "timings": None} for r in rows]

    assert scored(rs.score_item(item, result.to_dict(), _records)) == scored(
        rs.score_item(item, api, api_records)
    )
