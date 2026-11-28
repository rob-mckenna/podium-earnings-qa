"""Live evaluation and latency harness (M6 S6, #62; SQUAD_BOOTSTRAP.md §3.7, §3.8; plan #7 §5 steps 2 and 3).

Replays `data/live_simulation_script.json` (SIM-A, SIM-B) through the same `LiveHandle` the S3 transport uses
(the script runner on the input executor, IR actions on the control executor), on each retriever, N times.
Per run it checks every `data/README.md` live behaviour and collects the `latency.sample` stages plus the
retrieval stage timings of each `candidates.updated` part. The report gives p50/p95 per stage and the §3.7
split latency gate.

§3.7 split gate (Rob, 2026-11-26; supersedes the D2 "question end + part 1 emit <= 2.5 s" gate): scripted
mode on Azure at x1, wall clock, `search` retriever (pgvector is reported, not gated). One sample per detected
question: part 0's `candidates_emit_ms`, which runs from the question close (`question.closed`) to that part's
`candidates.updated`, so the end-of-question silence wait (`question_end_ms`) is not in it. Questions are
bucketed by the part count the server published in `question.detected` (not the script label):
- single-part: p95 <= 2500 ms, valid only with at least 100 single-part samples;
- multi-part: p95 <= 3500 ms; an empty bucket (n = 0) is not valid; PROVISIONAL while n < 30.
Each bucket also reports last-word latency (`question_end_ms` + part 0's `candidates_emit_ms`), the number
quoted externally, with p95 and max side by side. Microphone latency (`asr_final_ms`, S4) is reported only
and is not measured here.

The harness needs the app's data plane: in mock mode it runs offline; against Azure it runs where the app
reaches its private endpoints (see the M6 S6 PR for the command). The report holds block, question and stage
data only: never transcript or question text, session IDs or object IDs (guardrail 19).
"""

from __future__ import annotations

import asyncio
import functools
import json
import math
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from app.live.clock import RealClock, VirtualClock
from app.live.script import load_script
from app.live.session import LiveError, LiveSession, SessionConfig
from app.live.transport import LiveHandle
from app.live.warmup import warm_up
from app.retrieval.core import RetrievalCore

SCRIPTS = ("SIM-A", "SIM-B")
RETRIEVERS = ("search", "pgvector")
GATE_RETRIEVER = "search"
GATE_METRIC = "candidates_emit_ms"  # part 0, from the question close
GATE_SINGLE_TARGET_MS = 2500
GATE_SINGLE_MIN_SAMPLES = 100
GATE_MULTI_TARGET_MS = 3500
GATE_MULTI_MIN_SAMPLES = 1
GATE_MULTI_PROVISIONAL_BELOW = 30
SESSION_STAGES = ("asr_final_ms", "question_end_ms", "candidates_emit_ms", "exec_render_ms")
NOT_MEASURED = {
    "asr_final_ms": "scripted mode has no speech recognition; microphone latency (S4) is reported only (D2)",
    "exec_render_ms": "needs an iPad render ack; the harness has no Executive view",
}
HARNESS_OID = "eval-live-harness"
HARNESS_NAME = "Live eval harness"
REPO_ROOT = Path(__file__).resolve().parents[2]

# data/README.md "Live" rows, by script segment (S-<seq>). Expected block IDs come from each segment's
# `expected.parts`: behaviour rows need the exact expected_id; only the lenient sub-question metric also
# counts acceptable_ids ("incl. acceptable parent").
MULTI_PART = ("SIM-A", "S-11")  # Taylor Brooks
FOLLOW_UP = ("SIM-A", "S-4", "S-6", "S-8")  # Avery Chen: question, follow-up, nested follow-up
CROSSTALK = ("SIM-A", "S-13")  # "Sorry - go ahead."
NOISE = ("SIM-A", "S-19")  # Jamie Rivera, [line noise]
# Rob (M6 Azure eval): S-19 part 2 ("is acuity stabilizing") holds when matched to FQ-019 or abstained; the
# approved answer covers acuity only indirectly, so an abstain is safe. Another block still fails.
NOISE_MAY_ABSTAIN = frozenset({1})
REMINDER_CARDS = {("SIM-A", "S-16"): "REM-02", ("SIM-A", "S-19"): "REM-01", ("SIM-B", "S-10"): "REM-03"}
REDIRECTS = ("SIM-B", ("S-3", "S-13", "S-15", "S-23"))  # FQ-R01, FQ-R05, FQ-R02, FQ-R04
ABSTAIN = ("SIM-B", "S-18")  # Europe

BEHAVIOURS = {
    "multi_part_split": "Multi-part split: SIM-A Taylor Brooks -> FQ-003 + FQ-003-P1",
    "follow_up_if_pressed": "Follow-up -> if pressed: SIM-A Avery Chen -> FQ-001-P1, then nested FQ-001-P2",
    "crosstalk_not_a_question": 'Crosstalk: SIM-A "Sorry - go ahead" is not a question',
    "noise_still_matched": "Noise: SIM-A Jamie Rivera [line noise]: FQ-019-P1, then FQ-019 or abstain",
    "reminder_cards": "Reminder cards: 340B, Medicaid, GLP-1 -> REM-02, REM-01, REM-03 to IR and Executive",
    "redirects_deterministic": "Redirects: SIM-B FQ-R01, FQ-R05, FQ-R02, FQ-R04 deterministic",
    "abstain_take_offline": 'Abstain: SIM-B Europe -> abstain -> "Take offline"',
    "non_analyst_zero_candidates": "Operator and executive lines produce 0 candidates",
}
SCRIPT_BEHAVIOURS = {
    "SIM-A": (
        "multi_part_split",
        "follow_up_if_pressed",
        "crosstalk_not_a_question",
        "noise_still_matched",
        "reminder_cards",
        "non_analyst_zero_candidates",
    ),
    "SIM-B": (
        "reminder_cards",
        "redirects_deterministic",
        "abstain_take_offline",
        "non_analyst_zero_candidates",
    ),
}


# --------------------------------------------------------------------------- statistics


def percentile(values: Sequence[float], p: float) -> float | None:
    """Nearest-rank percentile: the smallest value with at least p% of the samples at or below it."""
    if not values:
        return None
    ordered = sorted(values)
    rank = max(1, math.ceil(p / 100 * len(ordered)))
    return ordered[rank - 1]


def summarize(values: Sequence[float]) -> dict[str, Any]:
    return {
        "n": len(values),
        "p50": percentile(values, 50),
        "p95": percentile(values, 95),
        "max": max(values) if values else None,
    }


def _is_multi(sample: dict[str, Any]) -> bool:
    return sample["published_parts"] > 1


def buckets(samples: Sequence[dict[str, Any]]) -> dict[str, Any]:
    """§3.7 latency figures for one retriever: per published-part-count bucket, question-close latency (the
    gate) and last-word latency (what the user perceives), each with n, p50, p95 and max; plus
    `question_end_ms`, close latency bucketed by script label, and the label-vs-published mismatches."""
    out: dict[str, Any] = {}
    for name, multi in (("single", False), ("multi", True)):
        chosen = [s for s in samples if _is_multi(s) is multi]
        out[name] = {
            "close": summarize([s["close_ms"] for s in chosen]),
            "last_word": summarize([s["last_word_ms"] for s in chosen if s["last_word_ms"] is not None]),
        }
    out["question_end_ms"] = summarize(
        [s["question_end_ms"] for s in samples if s["question_end_ms"] is not None]
    )
    labelled = [s for s in samples if s["labelled_parts"] is not None]
    out["close_by_label"] = {
        "single": summarize([s["close_ms"] for s in labelled if s["labelled_parts"] <= 1]),
        "multi": summarize([s["close_ms"] for s in labelled if s["labelled_parts"] > 1]),
    }
    counts: dict[tuple[str, str, int, int], int] = {}
    for s in labelled:
        if s["labelled_parts"] != s["published_parts"]:
            key = (s["script"], s["segment"], s["labelled_parts"], s["published_parts"])
            counts[key] = counts.get(key, 0) + 1
    out["mismatches"] = [
        {"script": k[0], "segment": k[1], "labelled_parts": k[2], "published_parts": k[3], "runs": n}
        for k, n in sorted(counts.items())
    ]
    return out


def gate(
    samples: Sequence[dict[str, Any]], *, mock_azure: bool, clock: str, speed: int, retrievers: Iterable[str]
) -> dict:
    """The §3.7 split gate on the `search` samples (see `latency`). It is valid only for a scripted run on
    Azure at speed 1 on the wall clock, with at least 100 single-part samples, at least one multi-part sample
    and every sample timed from a `question.closed`; otherwise `passed` is None and `invalid_reasons` says
    why. A valid gate passes only when both buckets are within budget."""
    reasons = []
    if mock_azure:
        reasons.append("MOCK_AZURE=true (the gate is measured on Azure)")
    if clock != "real":
        reasons.append("virtual clock (the gate needs wall-clock timing)")
    if speed != 1:
        reasons.append(f"speed x{speed} scales the end-detection wait (the gate needs x1)")
    if GATE_RETRIEVER not in set(retrievers):
        reasons.append(f"the {GATE_RETRIEVER} retriever was not run")
    figures = buckets(samples)
    single, multi = figures["single"], figures["multi"]
    n_single, n_multi = single["close"]["n"], multi["close"]["n"]
    if n_single < GATE_SINGLE_MIN_SAMPLES:
        reasons.append(f"{n_single} single-part samples (the gate needs at least {GATE_SINGLE_MIN_SAMPLES})")
    if n_multi < GATE_MULTI_MIN_SAMPLES:
        reasons.append("no multi-part samples (an empty multi-part bucket is not valid, never a pass)")
    unclosed = sum(not s["closed"] for s in samples)
    if unclosed:
        reasons.append(
            f"{unclosed} sample(s) without a question.closed event (the gate is timed from the close)"
        )

    def within(bucket: dict[str, Any], target: int) -> bool | None:
        p95 = bucket["close"]["p95"]
        return None if p95 is None else p95 <= target

    single_ok = within(single, GATE_SINGLE_TARGET_MS)
    multi_ok = within(multi, GATE_MULTI_TARGET_MS)
    valid = not reasons
    return {
        "metric": GATE_METRIC,
        "timed_from": "question.closed",
        "retriever": GATE_RETRIEVER,
        "single": {
            "target_p95_ms": GATE_SINGLE_TARGET_MS,
            "min_samples": GATE_SINGLE_MIN_SAMPLES,
            **single,
            "passed": single_ok,
        },
        "multi": {
            "target_p95_ms": GATE_MULTI_TARGET_MS,
            "min_samples": GATE_MULTI_MIN_SAMPLES,
            "provisional_below": GATE_MULTI_PROVISIONAL_BELOW,
            **multi,
            "provisional": n_multi < GATE_MULTI_PROVISIONAL_BELOW,
            "passed": multi_ok,
        },
        "question_end_ms": figures["question_end_ms"],
        "close_by_label": figures["close_by_label"],
        "mismatches": figures["mismatches"],
        "valid": valid,
        "invalid_reasons": reasons,
        "passed": bool(single_ok and multi_ok) if valid else None,
    }


# --------------------------------------------------------------------------- one replay


@dataclass
class Run:
    script_id: str
    retriever: str
    run: int
    frames: list[tuple[str, dict[str, Any]]] = field(default_factory=list)
    action_errors: list[str] = field(default_factory=list)

    def stream(self, name: str) -> list[dict[str, Any]]:
        return [f for s, f in self.frames if s == name]


def _ensure_collateral(adapters: Any, settings: Any) -> None:
    """Mock mode has an empty in-memory store: ingest the approved collateral once, as the app does."""
    if not settings.mock_azure or adapters.store.get_current_document() is not None:
        return
    from app.ingest.pipeline import ingest_collateral

    path = Path(settings.collateral_pdf)
    path = path if path.is_absolute() else REPO_ROOT / path
    ingest_collateral(path.read_bytes(), path.name, adapters, settings)


def _reminder_segments(ir: list[dict[str, Any]]) -> list[tuple[str, dict[str, Any]]]:
    """(segment that triggered it, reminder.triggered data): reminders fire on the analyst final just sent."""
    out, last = [], None
    for frame in ir:
        if frame["type"] == "transcript.final":
            last = frame["data"]["segment_id"]
        elif frame["type"] == "reminder.triggered":
            out.append((last, frame["data"]))
    return out


async def replay(
    script_id: str,
    retriever: str,
    *,
    adapters: Any,
    settings: Any,
    clock: Any,
    speed: int = 1,
    run: int = 1,
) -> Run:
    """One scripted session, then the IR actions two README rows need: "Show to executive" for the reminder
    cards and "Take offline" for the abstained question. No block is ever confirmed."""
    result = Run(script_id, retriever, run)

    def collect(stream: str, frame: dict[str, Any]) -> None:
        result.frames.append((stream, json.loads(json.dumps(frame))))

    session = LiveSession.create(
        SessionConfig(
            source="script", script_id=script_id, speed=speed, gate="ir", retriever=retriever, origin="eval"
        ),
        store=adapters.store,
        retrieve=RetrievalCore(adapters, settings).ask,
        settings=settings,
        clock=clock,
        created_by_oid=HARNESS_OID,
        created_by_role="IR",
    )
    session.subscribe(collect)
    handle = LiveHandle(
        session,
        settings=settings,
        clock=clock,
        script=load_script(settings.data_path, script_id),
        warm_up=functools.partial(warm_up, adapters, retriever),
    )
    try:
        await handle.start()
        if handle.runner is not None:
            await handle.runner
        ir = result.stream("ir")
        for segment, event in _reminder_segments(ir):
            if REMINDER_CARDS.get((script_id, segment)) == event["reminder_id"]:
                await _act(
                    handle, result, session.show_reminder, event["reminder_event_id"], "IR", HARNESS_NAME
                )
        if script_id == ABSTAIN[0]:
            question = _questions(ir).get(ABSTAIN[1])
            for part in question["parts"] if question else []:
                await _act(
                    handle,
                    result,
                    session.select,
                    "IR",
                    HARNESS_OID,
                    HARNESS_NAME,
                    question["question_id"],
                    part["part"],
                    None,
                    "offline",
                )
    finally:
        await handle.stop()
    return result


async def _act(handle: LiveHandle, result: Run, fn: Any, *args: Any) -> None:
    try:
        await handle.call(fn, *args)
    except LiveError as exc:
        result.action_errors.append(f"{fn.__name__}: {exc.status} {exc.detail}")


# --------------------------------------------------------------------------- behaviour checks


def _questions(ir: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    """question.detected data by the segment that closed it."""
    return {f["data"]["segment_ids"][-1]: f["data"] for f in ir if f["type"] == "question.detected"}


def _results(ir: list[dict[str, Any]]) -> dict[tuple[str, int], dict[str, Any]]:
    return {
        (f["data"]["question_id"], f["data"]["part"]): f["data"]["result"]
        for f in ir
        if f["type"] == "candidates.updated"
    }


def _expected(script: dict[str, Any]) -> dict[str, dict[str, Any]]:
    return {f"S-{g['seq']}": g for g in script["segments"]}


def _block(result: dict[str, Any] | None) -> str | None:
    if not result or result.get("abstained") or not result.get("match"):
        return None
    return result["match"]["block_id"]


def _part_ok(result: dict[str, Any] | None, part: dict[str, Any], *, strict: bool) -> bool:
    """strict: the picked block is the labelled expected_id; otherwise an acceptable_ids entry also counts."""
    if part["expected_id"] == "ABSTAIN":
        return bool(result) and bool(result.get("abstained")) and result.get("match") is None
    allowed = {part["expected_id"]} if strict else {part["expected_id"], *part.get("acceptable_ids", [])}
    return _block(result) in allowed


def _parts_check(
    ir: list[dict[str, Any]],
    segments: dict[str, Any],
    segment_id: str,
    may_abstain: frozenset[int] = frozenset(),
) -> list[str]:
    """Problems with one labelled question: detected, the labelled number of parts, each part matched to its
    exact expected_id (README rows name exact IDs, so acceptable_ids do not count here). A part index in
    `may_abstain` also holds when it abstains."""
    question = _questions(ir).get(segment_id)
    if question is None:
        return [f"{segment_id}: not detected"]
    want = segments[segment_id]["expected"]["parts"]
    results = _results(ir)
    got = [results.get((question["question_id"], p["part"])) for p in question["parts"]]
    problems = []
    if len(got) != len(want):
        problems.append(f"{segment_id}: {len(got)} parts, labelled {len(want)}")
    for i, (result, part) in enumerate(zip(got, want, strict=False)):
        if i in may_abstain and _part_ok(result, {"expected_id": "ABSTAIN"}, strict=True):
            continue
        if not _part_ok(result, part, strict=True):
            also = " (or abstain)" if i in may_abstain else ""
            problems.append(
                f"{segment_id} part {i + 1}: got {_block(result)}, labelled {part['expected_id']}{also}"
            )
    return problems


def check_run(run: Run, script: dict[str, Any]) -> dict[str, list[str]]:
    """Every README live behaviour that applies to this script: behaviour ID -> problems (empty = holds)."""
    ir, ex = run.stream("ir"), run.stream("exec")
    segments = _expected(script)
    questions = _questions(ir)
    results = _results(ir)
    out: dict[str, list[str]] = {}
    sid = script["id"]
    for behaviour in SCRIPT_BEHAVIOURS[sid]:
        problems: list[str] = []
        if behaviour == "multi_part_split":
            problems = _parts_check(ir, segments, MULTI_PART[1])
        elif behaviour == "follow_up_if_pressed":
            first, follow, nested = FOLLOW_UP[1:]
            problems = _parts_check(ir, segments, follow) + _parts_check(ir, segments, nested)
            q1, q2, q3 = (questions.get(s) for s in (first, follow, nested))
            if q1 and q2 and q2["follow_up_of"] != q1["question_id"]:
                problems.append(f"{follow}: follow_up_of {q2['follow_up_of']}, not {q1['question_id']}")
            if q2 and q3 and q3["follow_up_of"] != q2["question_id"]:
                problems.append(f"{nested}: follow_up_of {q3['follow_up_of']}, not {q2['question_id']}")
            family = segments[follow]["expected"]["parts"][0]["expected_id"].split("-P")[0]
            if q3 and q3["context_block_id"] != family:
                problems.append(f"{nested}: context {q3['context_block_id']}, not {family}")
        elif behaviour == "crosstalk_not_a_question":
            seg = CROSSTALK[1]
            if any(seg in q["segment_ids"] for q in questions.values()):
                problems.append(f"{seg} was detected as (part of) a question")
        elif behaviour == "noise_still_matched":
            seg = NOISE[1]
            final = next(
                (f["data"] for f in ir if f["type"] == "transcript.final" and f["data"]["segment_id"] == seg),
                None,
            )
            if final is None or "noise" not in final["markers"] or "[line noise]" not in final["text"]:
                problems.append(f"{seg}: the noise marker or [line noise] tag did not reach the transcript")
            problems += _parts_check(ir, segments, seg, NOISE_MAY_ABSTAIN)
        elif behaviour == "reminder_cards":
            fired = {(seg, e["reminder_id"]) for seg, e in _reminder_segments(ir)}
            shown = {f["data"]["reminder_id"] for f in ex if f["type"] == "reminder.triggered"}
            for (script_id, seg), rem in REMINDER_CARDS.items():
                if script_id != sid:
                    continue
                if (seg, rem) not in fired:
                    problems.append(f"{seg}: {rem} not triggered on the IR stream")
                elif rem not in shown:
                    problems.append(
                        f"{seg}: {rem} did not reach the Executive stream after Show to executive"
                    )
        elif behaviour == "redirects_deterministic":
            for seg in REDIRECTS[1]:
                question = questions.get(seg)
                result = results.get((question["question_id"], 0)) if question else None
                want = segments[seg]["expected"]["parts"][0]["expected_id"]
                if not result or not result.get("deterministic") or _block(result) != want:
                    got = _block(result), bool(result and result.get("deterministic"))
                    problems.append(
                        f"{seg}: got {got[0]} deterministic={got[1]}, labelled {want} deterministic"
                    )
        elif behaviour == "abstain_take_offline":
            seg = ABSTAIN[1]
            problems = _parts_check(ir, segments, seg)
            question = questions.get(seg)
            offline = [
                f["data"]
                for f in ir
                if f["type"] == "selection.made"
                and question
                and f["data"]["question_id"] == question["question_id"]
                and f["data"]["action"] == "offline"
            ]
            if question and not offline:
                problems.append(
                    f"{seg}: Take offline was not accepted ({'; '.join(run.action_errors) or 'no frame'})"
                )
            if any(f["type"] == "exec.display" for f in ex) or "offline" in json.dumps(ex):
                problems.append("the Executive stream showed a block or learned about the offline action")
        elif behaviour == "non_analyst_zero_candidates":
            roles = {f"S-{g['seq']}": g["speaker_role"] for g in script["segments"]}
            by_id = {q["question_id"]: q for q in questions.values()}
            for question_id, part in results:
                question = by_id.get(question_id)
                bad = [s for s in (question or {}).get("segment_ids", []) if roles.get(s) != "analyst"]
                if question is None or bad:
                    problems.append(f"{question_id} part {part + 1}: candidates for non-analyst speech {bad}")
        out[behaviour] = problems
    return out


def metrics(run: Run, script: dict[str, Any]) -> dict[str, Any]:
    """§3.8 live metrics for one run: question detection, sub-question match and reminder trigger recall."""
    ir = run.stream("ir")
    segments = _expected(script)
    labelled = {s for s, g in segments.items() if (g.get("expected") or {}).get("is_question")}
    detected = set(_questions(ir))
    results = _results(ir)
    questions = _questions(ir)
    parts_strict = parts_lenient = parts_total = 0
    for seg in labelled:
        want = segments[seg]["expected"]["parts"]
        parts_total += len(want)
        question = questions.get(seg)
        if question is None:
            continue
        for i, part in enumerate(want):
            result = results.get((question["question_id"], i))
            parts_strict += _part_ok(result, part, strict=True)
            parts_lenient += _part_ok(result, part, strict=False)
    want_rem = {(s, r) for s, g in segments.items() for r in (g.get("expected") or {}).get("reminders") or []}
    fired = {(seg, e["reminder_id"]) for seg, e in _reminder_segments(ir)}
    return {
        "questions_labelled": len(labelled),
        "questions_detected": len(detected),
        "questions_true_positive": len(labelled & detected),
        "sub_questions_labelled": parts_total,
        "sub_questions_matched_strict": parts_strict,
        "sub_questions_matched": parts_lenient,
        "reminders_labelled": len(want_rem),
        "reminders_triggered": len(want_rem & fired),
    }


def latency(
    run: Run, script: dict[str, Any] | None = None
) -> tuple[dict[str, list[float]], list[dict[str, Any]]]:
    """Per-stage samples (session stages from `latency.sample`, retrieval stages from each part's timings) and
    the §3.7 gate samples: one per detected question whose part 0 was published, in detection order, with
    part 0's `candidates_emit_ms` from the close (`close_ms`), `question_end_ms`, their sum (`last_word_ms`),
    the published part count and, given the script, the labelled part count."""
    stages: dict[str, list[float]] = {}
    end: dict[str, float] = {}
    first: dict[str, float] = {}
    closed: set[str] = set()
    ir = run.stream("ir")
    for frame in ir:
        data = frame["data"]
        if frame["type"] == "latency.sample":
            stages.setdefault(data["stage"], []).append(data["value_ms"])
            if data["stage"] == "question_end_ms":
                end[data["question_id"]] = data["value_ms"]
            elif data["stage"] == "candidates_emit_ms" and data["part"] == 0:
                first[data["question_id"]] = data["value_ms"]
        elif frame["type"] == "question.closed":
            closed.add(data["question_id"])
        elif frame["type"] == "candidates.updated":
            for key, value in (data["result"].get("timings") or {}).items():
                stages.setdefault(f"retrieval.{key}", []).append(value)
    segments = _expected(script) if script else None
    samples = []
    for segment, question in _questions(ir).items():
        question_id = question["question_id"]
        if question_id not in first:
            continue
        labelled = None
        if segments is not None:
            expected = (segments.get(segment) or {}).get("expected") or {}
            labelled = len(expected.get("parts") or []) if expected.get("is_question") else 0
        wait = end.get(question_id)
        samples.append(
            {
                "script": run.script_id,
                "run": run.run,
                "segment": segment,
                "question_id": question_id,
                "labelled_parts": labelled,
                "published_parts": len(question["parts"]),
                "closed": question_id in closed,
                "close_ms": first[question_id],
                "question_end_ms": wait,
                "last_word_ms": None if wait is None else wait + first[question_id],
            }
        )
    return stages, samples


# --------------------------------------------------------------------------- the whole evaluation


def _clock(kind: str) -> Any:
    if kind == "real":
        return RealClock()
    if kind == "virtual":
        return VirtualClock()
    raise ValueError(f"unknown clock {kind!r}")


async def evaluate(
    *,
    adapters: Any,
    settings: Any,
    retrievers: Sequence[str] = RETRIEVERS,
    scripts: Sequence[str] = SCRIPTS,
    runs: int = 6,
    speed: int = 1,
    clock: str = "real",
) -> dict[str, Any]:
    """Run every (retriever, run, script) replay in turn (never concurrently, so runs do not slow each
    other) and build the report."""
    if runs < 1:
        raise ValueError("runs must be at least 1")
    _ensure_collateral(adapters, settings)
    loaded = {s: load_script(settings.data_path, s) for s in scripts}
    detail: dict[str, Any] = {}
    gate_samples: list[dict[str, Any]] = []
    for retriever in retrievers:
        behaviours = {
            b: {"title": BEHAVIOURS[b], "runs": 0, "passed_runs": 0, "failures": []}
            for s in scripts
            for b in SCRIPT_BEHAVIOURS[s]
        }
        totals: dict[str, int] = {}
        stages: dict[str, list[float]] = {}
        samples: list[dict[str, Any]] = []
        for n in range(1, runs + 1):
            for script_id in scripts:
                run = await replay(
                    script_id,
                    retriever,
                    adapters=adapters,
                    settings=settings,
                    clock=_clock(clock),
                    speed=speed,
                    run=n,
                )
                for behaviour, problems in check_run(run, loaded[script_id]).items():
                    row = behaviours[behaviour]
                    row["runs"] += 1
                    row["passed_runs"] += not problems
                    row["failures"] += [{"run": n, "script": script_id, "problem": p} for p in problems]
                for key, value in metrics(run, loaded[script_id]).items():
                    totals[key] = totals.get(key, 0) + value
                run_stages, run_gate = latency(run, loaded[script_id])
                for stage, values in run_stages.items():
                    stages.setdefault(stage, []).extend(values)
                samples += run_gate
        for row in behaviours.values():
            row["holds"] = row["runs"] > 0 and row["passed_runs"] == row["runs"]
        stage_report = {s: summarize(stages.get(s, [])) for s in SESSION_STAGES}
        for stage in SESSION_STAGES:
            if not stages.get(stage) and stage in NOT_MEASURED:
                stage_report[stage]["not_measured"] = NOT_MEASURED[stage]
        stage_report.update({s: summarize(v) for s, v in sorted(stages.items()) if s not in SESSION_STAGES})
        detail[retriever] = {
            "behaviours": behaviours,
            "metrics": totals,
            "stages": stage_report,
            "latency": buckets(samples),
        }
        if retriever == GATE_RETRIEVER:
            gate_samples = samples
    return {
        "suite": "live",
        "generated_at": datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "mock_azure": bool(settings.mock_azure),
        "clock": clock,
        "speed": speed,
        "runs": runs,
        "scripts": list(scripts),
        "retrievers": detail,
        "gate": gate(
            gate_samples,
            mock_azure=bool(settings.mock_azure),
            clock=clock,
            speed=speed,
            retrievers=retrievers,
        ),
    }


def passed(report: dict[str, Any]) -> bool:
    """Every behaviour holds on every retriever run, and the gate did not fail (an invalid gate is not a fail,
    but it is not a pass either: the report says why)."""
    holds = all(row["holds"] for r in report["retrievers"].values() for row in r["behaviours"].values())
    return holds and report["gate"]["passed"] is not False


def _ms(value: Any) -> str:
    return "-" if value is None else f"{value:.0f}"


def _bucket_rows(figures: dict[str, Any], *, gated: bool) -> list[str]:
    head = "| Bucket (published parts) | n | Close p50 ms | Close p95 ms | Close max ms |"
    head += " Last-word p95 ms | Last-word max ms |"
    rule = "|---|---|---|---|---|---|---|"
    if gated:
        head += " Budget (close p95) | Result |"
        rule += "---|---|"
    lines = [head, rule]
    for name, title in (("single", "Single-part"), ("multi", "Multi-part")):
        b = figures[name]
        c, w = b["close"], b["last_word"]
        row = (
            f"| {title} | {c['n']} | {_ms(c['p50'])} | {_ms(c['p95'])} | {_ms(c['max'])} |"
            f" {_ms(w['p95'])} | {_ms(w['max'])} |"
        )
        if gated:
            result = {True: "within", False: "OVER", None: "no samples"}[b["passed"]]
            if name == "multi" and b["provisional"] and c["n"]:
                result += f", PROVISIONAL (n < {b['provisional_below']})"
            row += f" <= {b['target_p95_ms']} ms (n >= {b['min_samples']}) | {result} |"
        lines.append(row)
    q, by_label = figures["question_end_ms"], figures["close_by_label"]
    lines += [
        "",
        f"End-of-question wait (`question_end_ms`, not in the gate): n={q['n']}, p50 {_ms(q['p50'])} ms,"
        f" p95 {_ms(q['p95'])} ms, max {_ms(q['max'])} ms.",
        f"Close p95 by script label: single-part {_ms(by_label['single']['p95'])} ms"
        f" (n={by_label['single']['n']}), multi-part {_ms(by_label['multi']['p95'])} ms"
        f" (n={by_label['multi']['n']}).",
    ]
    if figures["mismatches"]:
        lines.append("Published part count differs from the label:")
        lines += [
            f"- {m['script']} {m['segment']}: labelled {m['labelled_parts']},"
            f" published {m['published_parts']} ({m['runs']} run(s))"
            for m in figures["mismatches"]
        ]
    else:
        lines.append("Published part counts match the labels.")
    return lines


def markdown(report: dict[str, Any]) -> str:
    g = report["gate"]
    verdict = {True: "PASS", False: "FAIL", None: "NOT VALID"}[g["passed"]]
    lines = [
        "# Live evaluation (M6 S6)",
        "",
        f"Generated {report['generated_at']}; MOCK_AZURE={str(report['mock_azure']).lower()};"
        f" clock {report['clock']};"
        f" speed x{report['speed']}; {report['runs']} run(s) of {', '.join(report['scripts'])}.",
        "",
        "## Latency gate (§3.7 split gate)",
        "",
        f"**{verdict}** on `{g['retriever']}`: one sample per question, part 0's `{g['metric']}` timed from"
        " `question.closed` (the end-of-question wait is not in it), bucketed by the part count published in"
        " `question.detected`. Last-word latency (`question_end_ms` + the sample) is what users perceive.",
        "",
        *_bucket_rows(g, gated=True),
    ]
    if g["invalid_reasons"]:
        lines += ["", "Not valid because: " + "; ".join(g["invalid_reasons"]) + "."]
    for retriever, r in report["retrievers"].items():
        lines += [
            "",
            f"## Retriever `{retriever}`",
            "",
            "| Behaviour (data/README.md) | Runs passed | Holds |",
            "|---|---|---|",
        ]
        for row in r["behaviours"].values():
            lines.append(
                f"| {row['title']} | {row['passed_runs']}/{row['runs']} | {'yes' if row['holds'] else 'NO'} |"
            )
        failures = [f for row in r["behaviours"].values() for f in row["failures"]]
        if failures:
            lines += ["", "Failures (first 20):"]
            lines += [f"- run {f['run']} {f['script']}: {f['problem']}" for f in failures[:20]]
        m = r["metrics"]
        lines += [
            "",
            f"Questions detected {m['questions_true_positive']}/{m['questions_labelled']} labelled"
            f" ({m['questions_detected']} detected in all); sub-questions matched"
            f" {m['sub_questions_matched_strict']}/{m['sub_questions_labelled']} strict (expected_id only),"
            f" {m['sub_questions_matched']}/{m['sub_questions_labelled']} incl. acceptable parent;"
            " reminders triggered"
            f" {m['reminders_triggered']}/{m['reminders_labelled']}.",
            "",
            "| Stage | n | p50 ms | p95 ms | max ms |",
            "|---|---|---|---|---|",
        ]
        rows = r["stages"]
        for stage, s in rows.items():
            note = f" ({s['not_measured']})" if s.get("not_measured") else ""
            lines.append(
                f"| {stage}{note} | {s['n']} | {_ms(s['p50'])} | {_ms(s['p95'])} | {_ms(s['max'])} |"
            )
        gated = " (the gate figures above)" if retriever == g["retriever"] else " (reported, not gated)"
        lines += ["", f"Latency by bucket{gated}:", "", *_bucket_rows(r["latency"], gated=False)]
    return "\n".join(lines) + "\n"


def write_report(report: dict[str, Any], out: Path) -> tuple[Path, Path]:
    """`<out>.json` and `<out>.md`."""
    out.parent.mkdir(parents=True, exist_ok=True)
    json_path, md_path = out.with_suffix(".json"), out.with_suffix(".md")
    json_path.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    md_path.write_text(markdown(report), encoding="utf-8")
    return json_path, md_path


def run_cli(args: Any) -> int:
    from app.adapters.factory import build_adapters
    from app.config import Settings

    settings = Settings()
    retrievers = RETRIEVERS if args.retriever == "both" else (args.retriever,)
    report = asyncio.run(
        evaluate(
            adapters=build_adapters(settings),
            settings=settings,
            retrievers=retrievers,
            scripts=tuple(args.scripts.split(",")),
            runs=args.runs,
            speed=args.speed,
            clock=args.clock,
        )
    )
    stamp = report["generated_at"].replace(":", "").replace("-", "")
    out = Path(args.out) if args.out else REPO_ROOT / "eval-results" / f"live-{stamp}"
    json_path, md_path = write_report(report, out)
    g = report["gate"]
    holds = all(row["holds"] for r in report["retrievers"].values() for row in r["behaviours"].values())
    single, multi = g["single"]["close"], g["multi"]["close"]
    provisional = " PROVISIONAL" if g["multi"]["provisional"] and multi["n"] else ""
    print(
        f"live eval: behaviours {'hold' if holds else 'FAIL'};"
        " split gate (section 3.7, from question.closed):"
        f" single-part n={single['n']} p95={_ms(single['p95'])} ms max={_ms(single['max'])} ms;"
        f" multi-part n={multi['n']} p95={_ms(multi['p95'])} ms max={_ms(multi['max'])} ms{provisional};"
        f" valid={g['valid']} passed={g['passed']}"
    )
    print(f"report: {json_path} and {md_path}")
    return 0 if passed(report) else 1
