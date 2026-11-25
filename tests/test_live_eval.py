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


@pytest.mark.parametrize(("worst", "passed"), [(2500, True), (2501, False)])
def test_gate_passes_at_p95_2500_ms_and_fails_above(worst, passed):
    samples = [1000.0] * 94 + [worst] * 6
    g = live.gate(samples, mock_azure=False, clock="real", speed=1, retrievers=["search"])
    assert (g["valid"], g["invalid_reasons"], g["p95"], g["passed"]) == (True, [], worst, passed)


def test_gate_is_not_valid_off_azure_off_the_wall_clock_off_x1_without_search_or_under_100_samples():
    g = live.gate([1.0] * 99, mock_azure=True, clock="virtual", speed=2, retrievers=["pgvector"])
    assert g["valid"] is False and g["passed"] is None
    assert len(g["invalid_reasons"]) == 5
    ok = live.gate([1.0] * 100, mock_azure=False, clock="real", speed=1, retrievers=["search", "pgvector"])
    assert ok["valid"] is True and ok["passed"] is True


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


def test_gate_samples_are_question_end_plus_first_part_emit_per_question():
    adapters, settings = ingested()
    run = asyncio.run(
        live.replay("SIM-B", "search", adapters=adapters, settings=settings, clock=live._clock("virtual"))
    )
    stages, samples = live.latency(run)
    detected = [f["data"]["question_id"] for f in run.stream("ir") if f["type"] == "question.detected"]
    by_q = {}
    for f in run.stream("ir"):
        d = f["data"]
        if f["type"] == "latency.sample" and (d["stage"] == "question_end_ms" or d["part"] == 0):
            by_q.setdefault(d["question_id"], []).append(d["value_ms"])
    assert len(samples) == len(detected) == 9
    assert samples == [sum(by_q[q]) for q in detected]
    assert all(s >= 700 for s in samples), "the end-detection silence window is part of the gate metric"
    assert len(stages["question_end_ms"]) == 9 and "retrieval.total_ms" in stages


def test_mock_report_has_every_stage_a_placeholder_for_mic_latency_and_an_invalid_gate():
    report = _report()
    g = report["gate"]
    assert (g["valid"], g["passed"], g["n"]) == (False, None, 2 * 17)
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
    assert "NOT VALID" in md and "| question_end_to_first_candidate_ms |" in md
    m = report["retrievers"]["search"]["metrics"]
    assert (
        f"{m['sub_questions_matched_strict']}/{m['sub_questions_labelled']} strict (expected_id only)" in md
        and f"{m['sub_questions_matched']}/{m['sub_questions_labelled']} incl. acceptable parent" in md
    )
    script = json.loads((DATA_DIR / "live_simulation_script.json").read_text("utf-8"))
    texts = [g["text"] for s in script["sessions"] for g in s["segments"]]
    for text in texts:
        assert text not in md and json.dumps(text)[1:-1] not in json.dumps(report)
    assert "gate question_end_to_first_candidate_ms" in capsys.readouterr().out
