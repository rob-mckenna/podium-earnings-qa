"""M6 S6 (#62): the live replay and latency harness (`app/eval/live.py`, `python -m app.eval --suite live`).

Mock mode on a virtual clock only; the Azure run is documented in the M6 S6 PR and needs Rob's go-ahead.
"""

from __future__ import annotations

import asyncio
import copy
import functools
import json

import pytest

from app.eval import __main__ as cli
from app.eval import live
from app.live.script import load_script
from tests.conftest import DATA_DIR, make_settings
from tests.live_fakes import ingested

MOCK_MISSES = {
    ("multi_part_split", "S-11 part 1: got None, labelled FQ-003"),
    ("follow_up_if_pressed", "S-8 part 1: got None, labelled FQ-001-P2"),
}


@functools.cache
def _report(runs: int = 2) -> dict:
    adapters, settings = ingested()
    return asyncio.run(live.evaluate(adapters=adapters, settings=settings, runs=runs, clock="virtual"))


@pytest.mark.parametrize(
    ("values", "p", "want"),
    [
        ([], 95, None),
        ([7], 95, 7),
        ([3, 1, 2], 50, 2),
        (list(range(1, 101)), 95, 95),
        (list(range(1, 21)), 95, 19),
    ],
)
def test_percentile_is_nearest_rank(values, p, want):
    assert live.percentile(values, p) == want


def _q(published: int, close: float, *, end: float = 700.0, labelled: int | None = None) -> dict:
    """One gate sample: part 0's candidates_emit_ms from the question close, plus the end-of-question wait."""
    return {
        "script": "SIM-A",
        "run": 1,
        "segment": "S-1",
        "question_id": "Q-1",
        "labelled_parts": published if labelled is None else labelled,
        "published_parts": published,
        "closed": True,
        "close_ms": close,
        "question_end_ms": end,
        "last_word_ms": end + close,
    }


def _gate(samples: list[dict], **kw) -> dict:
    args = {"mock_azure": False, "clock": "real", "speed": 1, "retrievers": ["search"], **kw}
    return live.gate(samples, **args)


@pytest.mark.parametrize(("worst", "passed"), [(2500, True), (2501, False)])
def test_single_part_bucket_passes_at_p95_2500_ms_and_fails_above(worst, passed):
    samples = [_q(1, 1000.0)] * 94 + [_q(1, worst)] * 6 + [_q(2, 3000.0)] * 30
    g = _gate(samples)
    assert (g["valid"], g["invalid_reasons"], g["single"]["close"]["p95"]) == (True, [], worst)
    assert (g["single"]["passed"], g["multi"]["passed"], g["passed"]) == (passed, True, passed)


@pytest.mark.parametrize(("worst", "passed"), [(3500, True), (3501, False)])
def test_multi_part_bucket_has_its_own_3500_ms_budget(worst, passed):
    # Old combined bucket: p95 over all 130 samples would be 3000+ ms and fail 2500 ms.
    samples = [_q(1, 1000.0)] * 100 + [_q(2, 3000.0)] * 28 + [_q(3, worst)] * 2
    g = _gate(samples)
    assert g["valid"] is True and g["multi"]["close"]["n"] == 30 and g["multi"]["close"]["p95"] == worst
    assert (g["single"]["passed"], g["multi"]["passed"], g["passed"]) == (True, passed, passed)


def test_gate_is_timed_from_the_close_and_reports_last_word_and_max_beside_it():
    # The ~700 ms wait would push single-part p95 to 2900 ms on the old wait-inclusive formula.
    samples = [_q(1, 2200.0)] * 99 + [_q(1, 2400.0, end=900.0)] + [_q(2, 3100.0)]
    g = _gate(samples)
    single, multi = g["single"], g["multi"]
    assert single["close"] == {"n": 100, "p50": 2200.0, "p95": 2200.0, "max": 2400.0}
    assert single["last_word"] == {"n": 100, "p50": 2900.0, "p95": 2900.0, "max": 3300.0}
    assert multi["last_word"]["max"] == 3800.0 and g["question_end_ms"]["max"] == 900.0
    assert g["passed"] is True


def test_an_empty_multi_part_bucket_is_not_valid_never_a_pass():
    g = _gate([_q(1, 1000.0)] * 200)
    assert g["multi"]["close"]["n"] == 0 and g["multi"]["passed"] is None
    assert (g["valid"], g["passed"]) == (False, None)
    assert any("multi-part" in r for r in g["invalid_reasons"])


@pytest.mark.parametrize(("n", "provisional"), [(1, True), (29, True), (30, False)])
def test_multi_part_result_is_provisional_while_n_is_under_30(n, provisional):
    g = _gate([_q(1, 1000.0)] * 100 + [_q(2, 3000.0)] * n)
    assert (g["valid"], g["passed"], g["multi"]["provisional"]) == (True, True, provisional)


def test_buckets_follow_the_published_part_count_and_list_label_mismatches():
    samples = [_q(1, 1000.0)] * 100 + [_q(2, 3400.0, labelled=1)] + [_q(1, 1100.0, labelled=2)]
    g = _gate(samples)
    assert (g["single"]["close"]["n"], g["multi"]["close"]["n"]) == (101, 1)
    assert g["close_by_label"]["single"]["max"] == 3400.0 and g["close_by_label"]["multi"]["n"] == 1
    assert g["mismatches"] == [
        {"script": "SIM-A", "segment": "S-1", "labelled_parts": 1, "published_parts": 2, "runs": 1},
        {"script": "SIM-A", "segment": "S-1", "labelled_parts": 2, "published_parts": 1, "runs": 1},
    ]


def test_gate_is_not_valid_off_azure_off_the_wall_clock_off_x1_without_search_or_under_100_single_part():
    samples = [_q(1, 1.0)] * 99 + [_q(2, 1.0)]
    g = _gate(samples, mock_azure=True, clock="virtual", speed=2, retrievers=["pgvector"])
    assert g["valid"] is False and g["passed"] is None
    assert len(g["invalid_reasons"]) == 5
    ok = _gate([_q(1, 1.0)] * 100 + [_q(2, 1.0)], retrievers=["search", "pgvector"])
    assert ok["valid"] is True and ok["passed"] is True
    unclosed = _gate([_q(1, 1.0)] * 100 + [{**_q(2, 1.0), "closed": False}])
    assert unclosed["valid"] is False and any("question.closed" in r for r in unclosed["invalid_reasons"])


def test_mock_replay_holds_every_behaviour_except_the_three_known_mock_misses_on_both_retrievers():
    report = _report()
    assert set(report["retrievers"]) == {"search", "pgvector"}
    for r in report["retrievers"].values():
        assert set(r["behaviours"]) == set(live.BEHAVIOURS)
        failed = {(b, f["problem"]) for b, row in r["behaviours"].items() for f in row["failures"]}
        assert failed == MOCK_MISSES
        assert {b for b, row in r["behaviours"].items() if not row["holds"]} == {b for b, _ in MOCK_MISSES}
        # Two scripts carry reminder and non-analyst rows, so those count 2 per run.
        assert r["behaviours"]["reminder_cards"]["passed_runs"] == 4
        assert r["metrics"]["questions_labelled"] == r["metrics"]["questions_true_positive"] == 2 * 17
        assert r["metrics"]["reminders_triggered"] == r["metrics"]["reminders_labelled"]
    assert live.passed(report) is False


def test_gate_samples_are_first_part_emit_from_the_close_with_the_wait_reported_beside_it():
    adapters, settings = ingested()
    run = asyncio.run(
        live.replay("SIM-A", "search", adapters=adapters, settings=settings, clock=live._clock("virtual"))
    )
    script = load_script(DATA_DIR, "SIM-A")
    stages, samples = live.latency(run, script)
    ir = run.stream("ir")
    detected = [f["data"] for f in ir if f["type"] == "question.detected"]
    end, emit = {}, {}
    for f in ir:
        d = f["data"]
        if f["type"] == "latency.sample" and d["stage"] == "question_end_ms":
            end[d["question_id"]] = d["value_ms"]
        elif f["type"] == "latency.sample" and d["stage"] == "candidates_emit_ms" and d["part"] == 0:
            emit[d["question_id"]] = d["value_ms"]
    assert [s["question_id"] for s in samples] == [d["question_id"] for d in detected]
    assert [s["published_parts"] for s in samples] == [len(d["parts"]) for d in detected]
    assert {s["published_parts"] > 1 for s in samples} == {True, False}, "SIM-A has both buckets"
    for s in samples:
        q = s["question_id"]
        assert s["closed"] is True
        assert s["close_ms"] == emit[q], "the gate sample is part 0's candidates_emit_ms, from the close"
        assert s["question_end_ms"] == end[q] >= 700
        assert s["last_word_ms"] == end[q] + emit[q]
    s11 = next(s for s in samples if s["segment"] == "S-11")
    assert s11["labelled_parts"] == 2
    assert len(stages["question_end_ms"]) == len(detected) and "retrieval.total_ms" in stages


def test_mock_report_has_every_stage_a_placeholder_for_mic_latency_and_an_invalid_gate():
    report = _report()
    g = report["gate"]
    assert (g["valid"], g["passed"]) == (False, None)
    assert g["single"]["close"]["n"] + g["multi"]["close"]["n"] == 2 * 17 and g["multi"]["close"]["n"] > 0
    assert report["retrievers"]["pgvector"]["latency"]["single"]["close"]["n"] > 0
    stages = report["retrievers"]["search"]["stages"]
    assert stages["asr_final_ms"]["n"] == 0 and "S4" in stages["asr_final_ms"]["not_measured"]
    assert stages["question_end_ms"]["n"] == 2 * 17 and stages["candidates_emit_ms"]["n"] == 2 * 21
    assert {"retrieval.search_ms", "retrieval.pick_ms", "retrieval.total_ms"} <= set(stages)


@pytest.mark.parametrize(
    ("behaviour", "script_id", "mutate"),
    [
        (
            "crosstalk_not_a_question",
            "SIM-A",
            lambda d, t: d["segment_ids"].insert(0, "S-13") if t == "question.detected" else None,
        ),
        (
            "redirects_deterministic",
            "SIM-B",
            lambda d, t: d["result"].update(deterministic=False) if t == "candidates.updated" else None,
        ),
        (
            "non_analyst_zero_candidates",
            "SIM-B",
            lambda d, t: d["segment_ids"].insert(0, "S-1") if t == "question.detected" else None,
        ),
    ],
)
def test_a_behaviour_check_fails_when_its_frames_break(behaviour, script_id, mutate):
    adapters, settings = ingested()
    run = asyncio.run(
        live.replay(script_id, "search", adapters=adapters, settings=settings, clock=live._clock("virtual"))
    )
    script = load_script(settings.data_path, script_id)
    assert live.check_run(run, script)[behaviour] == []
    broken = copy.deepcopy(run)
    for _, frame in broken.frames:
        mutate(frame["data"], frame["type"])
    assert live.check_run(broken, script)[behaviour] != []


def _pick(run: live.Run, picks: dict[tuple[str, int], str]) -> live.Run:
    """A copy of `run` whose part results for {(closing segment, part): block_id} pick that block."""
    out = copy.deepcopy(run)
    questions = live._questions(out.stream("ir"))
    by_id = {(questions[seg]["question_id"], part): block for (seg, part), block in picks.items()}
    for _, frame in out.frames:
        data = frame["data"]
        if frame["type"] == "candidates.updated" and (data["question_id"], data["part"]) in by_id:
            data["result"].update(
                abstained=False,
                match={
                    **(data["result"].get("match") or {}),
                    "block_id": by_id[data["question_id"], data["part"]],
                },
            )
    return out


@pytest.mark.parametrize(
    ("behaviour", "exact", "parent"),
    [
        # Avery Chen nested follow-up: README "then nested FQ-001-P2"; FQ-001 is only an acceptable parent.
        ("follow_up_if_pressed", {("S-8", 0): "FQ-001-P2"}, {("S-8", 0): "FQ-001"}),
        # Taylor Brooks: README "FQ-003 + FQ-003-P1"; FQ-003 on part 2 is only an acceptable parent.
        (
            "multi_part_split",
            {("S-11", 0): "FQ-003", ("S-11", 1): "FQ-003-P1"},
            {("S-11", 0): "FQ-003", ("S-11", 1): "FQ-003"},
        ),
    ],
)
def test_behaviour_rows_need_the_exact_expected_id_while_the_lenient_metric_counts_the_parent(
    behaviour, exact, parent
):
    adapters, settings = ingested()
    run = asyncio.run(
        live.replay("SIM-A", "search", adapters=adapters, settings=settings, clock=live._clock("virtual"))
    )
    script = load_script(settings.data_path, "SIM-A")
    good, loose = _pick(run, exact), _pick(run, parent)
    assert live.check_run(good, script)[behaviour] == []
    assert live.check_run(loose, script)[behaviour] != []
    good_m, loose_m = live.metrics(good, script), live.metrics(loose, script)
    swapped = sum(exact[k] != parent[k] for k in exact)
    assert loose_m["sub_questions_matched"] == good_m["sub_questions_matched"]
    assert loose_m["sub_questions_matched_strict"] == good_m["sub_questions_matched_strict"] - swapped
    assert good_m["sub_questions_matched_strict"] <= good_m["sub_questions_matched"]


def _abstain(run: live.Run, parts: set[tuple[str, int]]) -> live.Run:
    """A copy of `run` whose part results for {(closing segment, part)} abstain."""
    out = copy.deepcopy(run)
    questions = live._questions(out.stream("ir"))
    keys = {(questions[seg]["question_id"], part) for seg, part in parts}
    for _, frame in out.frames:
        data = frame["data"]
        if frame["type"] == "candidates.updated" and (data["question_id"], data["part"]) in keys:
            data["result"].update(abstained=True, match=None)
    return out


def test_noise_row_accepts_fq_019_or_an_abstain_on_part_2_but_never_another_block():
    """Rob (M6 Azure eval): S-19 part 2 "is acuity stabilizing" is matched (FQ-019) or abstains."""
    adapters, settings = ingested()
    run = asyncio.run(
        live.replay("SIM-A", "search", adapters=adapters, settings=settings, clock=live._clock("virtual"))
    )
    script = load_script(settings.data_path, "SIM-A")
    matched = _pick(run, {("S-19", 0): "FQ-019-P1", ("S-19", 1): "FQ-019"})
    assert live.check_run(matched, script)["noise_still_matched"] == []
    assert live.check_run(_abstain(matched, {("S-19", 1)}), script)["noise_still_matched"] == []
    wrong = _pick(matched, {("S-19", 1): "FQ-003"})
    assert live.check_run(wrong, script)["noise_still_matched"] == [
        "S-19 part 2: got FQ-003, labelled FQ-019 (or abstain)"
    ]
    part_1_abstains = _abstain(matched, {("S-19", 0)})
    assert live.check_run(part_1_abstains, script)["noise_still_matched"] == [
        "S-19 part 1: got None, labelled FQ-019-P1"
    ]


def test_cli_writes_json_and_markdown_without_transcript_text_and_exits_1_in_mock(
    tmp_path, monkeypatch, capsys
):
    adapters, settings = ingested()
    monkeypatch.setattr("app.config.Settings", lambda: make_settings())
    monkeypatch.setattr("app.adapters.factory.build_adapters", lambda s: adapters)
    out = tmp_path / "report"
    code = cli.main(
        ["--suite", "live", "--runs", "1", "--clock", "virtual", "--retriever", "search", "--out", str(out)]
    )
    assert code == 1
    report = json.loads(out.with_suffix(".json").read_text("utf-8"))
    md = out.with_suffix(".md").read_text("utf-8")
    assert set(report["retrievers"]) == {"search"} and report["gate"]["valid"] is False
    assert "NOT VALID" in md and "question_end_to_first_candidate_ms" not in md
    assert "| Single-part | " in md and "| Multi-part | " in md and "Last-word p95" in md
    m = report["retrievers"]["search"]["metrics"]
    assert (
        f"{m['sub_questions_matched_strict']}/{m['sub_questions_labelled']} strict (expected_id only)" in md
        and f"{m['sub_questions_matched']}/{m['sub_questions_labelled']} incl. acceptable parent" in md
    )
    script = json.loads((DATA_DIR / "live_simulation_script.json").read_text("utf-8"))
    texts = [g["text"] for s in script["sessions"] for g in s["segments"]]
    for text in texts:
        assert text not in md and json.dumps(text)[1:-1] not in json.dumps(report)
    out = capsys.readouterr().out
    assert "split gate (section 3.7" in out and "single-part n=" in out and "multi-part n=" in out
