"""Eval core (M7 S1, SQUAD_BOOTSTRAP.md §3.8 and §7 "Eval contract", app/eval/METRICS.md).

One run = one `eval_run` row moving `queued` -> `running` -> `succeeded` | `failed` | `interrupted`, plus
one `eval_result` row per part per repeat (retrieval, live) or per answer per repeat (grading). Suites
(S2-S4) plug in through the `Suite` Protocol and `SUITE_FACTORIES`; the core owns the lifecycle, the chat
pacer, the per-item and per-run timeouts, row sanitising, the allowlisted config snapshot, metric helpers
and the JSON/Markdown report.

Pacer (plan v2 A1): retrieval and grading chat calls are limited to `EVAL_MAX_CHAT_PER_MIN` in any 60 s
window. The runner reserves an item's calls *before* the item starts, so the wait is never inside a timed
stage, a call's budget or the per-item timeout; the live suite is never paced. Spans carry IDs, counts and
milliseconds only.
"""

from __future__ import annotations

import concurrent.futures
import contextlib
import contextvars
import copy
import hashlib
import json
import logging
import math
import re
import subprocess
import threading
import time
from collections import deque
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Protocol

from opentelemetry import trace
from opentelemetry.trace import Status, StatusCode

from app.config import Settings
from app.eval.store import EvalStore, new_run_id, utc_now
from app.resilience import call_budget

ITEM_TIMEOUT_S = 120.0  # one item (all its parts and calls); generous over the per-call timeouts and retries
PACER_WINDOW_S = 60.0
CHAT_ADAPTERS = ("picker", "splitter", "grader", "coach", "keypoints")
ROW_SUITES = ("retrieval", "grading", "live")
RETRIEVERS = ("search", "pgvector")
RETRIEVER_CHOICES = ("search", "pgvector", "both")
REQUEST_ITEM_ID = re.compile(r"^(E-[0-9]{3}|PA-[0-9]{3})$")
BASELINE_PATH = Path(__file__).with_name("baseline.json")
REPO_ROOT = Path(__file__).resolve().parents[2]
DATA_FILES = {
    "eval_set_sha256": ("eval_set.jsonl", "jsonl"),
    "practice_answers_sha256": ("practice_answers.jsonl", "jsonl"),
    "live_script_sha256": ("live_simulation_script.json", "json"),
}
_tracer = trace.get_tracer("podium.eval")
_log = logging.getLogger("app.eval")


def git_sha() -> str | None:
    """The checkout's short commit for the run record (None outside a git checkout)."""
    try:
        out = subprocess.run(
            ["git", "rev-parse", "--short=12", "HEAD"],
            cwd=REPO_ROOT,
            capture_output=True,
            text=True,
            timeout=5,
            check=True,
        ).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return None
    return out if out and all(c in "0123456789abcdef" for c in out) else None


# ---------------------------------------------------------------- pacer


class ChatPacer:
    """At most `max_per_min` chat calls in any `window_s` window (sliding window over call times).

    `admit(n)` waits until `n` more calls fit and reserves them; the paced adapters then spend the reservation
    without waiting. A call beyond the reservation (a suite that under-declared) still waits for room, so the
    limit always holds, and is counted in `unreserved_calls` (and in `in_call_waits` when it had to wait;
    tests require both 0).

    `enforce=False` (MOCK_AZURE: no service limit to respect) skips the sleeps only: every reservation, call
    and counter is kept, and a wait that would have happened is counted in `skipped_waits` (and
    `in_call_waits`).
    """

    def __init__(
        self,
        max_per_min: int,
        *,
        clock: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], None] = time.sleep,
        window_s: float = PACER_WINDOW_S,
        enforce: bool = True,
    ) -> None:
        if max_per_min < 1:
            raise ValueError("max_per_min must be >= 1")
        self.max_per_min = max_per_min
        self.window_s = window_s
        self.enforce = enforce
        self._clock, self._sleep = clock, sleep
        self._calls: deque[float] = deque()
        self._credit = 0
        self._lock = threading.Lock()
        self.calls = 0
        self.waits = 0
        self.waited_s = 0.0
        self.in_call_waits = 0
        self.unreserved_calls = 0
        self.skipped_waits = 0
        self.times: list[float] = []  # call times, for tests and the report

    def _prune(self, now: float) -> None:
        while self._calls and self._calls[0] <= now - self.window_s:
            self._calls.popleft()

    def _wait_for_room(self, n: int, *, in_call: bool) -> None:
        """Block (outside the lock) until `n` calls fit in the current window."""
        while True:
            with self._lock:
                now = self._clock()
                self._prune(now)
                excess = len(self._calls) + n - self.max_per_min
                if excess <= 0:
                    return
                # floor: float rounding can leave a wait below the clock's resolution, which would never end
                wait = max(self._calls[excess - 1] + self.window_s - now, 1e-6)
                if not self.enforce:
                    self.skipped_waits += 1
                    if in_call:
                        self.in_call_waits += 1
                    return
            with _tracer.start_as_current_span(
                "eval.pacer.wait", attributes={"eval.wait_ms": int(wait * 1000), "eval.in_call": in_call}
            ):
                self._sleep(wait)
            with self._lock:
                self.waits += 1
                self.waited_s += wait
                if in_call:
                    self.in_call_waits += 1

    def admit(self, n: int) -> None:
        n = max(0, min(int(n), self.max_per_min))
        self._wait_for_room(n, in_call=False)
        with self._lock:
            self._credit = n

    def charge(self) -> None:
        """Called by a paced adapter immediately before one chat call."""
        with self._lock:
            has_credit = self._credit > 0
            if has_credit:
                self._credit -= 1
        if not has_credit:
            with self._lock:
                self.unreserved_calls += 1
            self._wait_for_room(1, in_call=True)
        with self._lock:
            now = self._clock()
            self._calls.append(now)
            self.times.append(now)
            self.calls += 1


class _PacedAdapter:
    """Proxy that charges the pacer before every public method call of a chat adapter."""

    def __init__(self, inner: Any, pacer: ChatPacer) -> None:
        self._inner, self._pacer = inner, pacer

    def __getattr__(self, name: str) -> Any:
        attr = getattr(self._inner, name)
        if name.startswith("_") or not callable(attr):
            return attr

        def paced(*args: Any, **kwargs: Any) -> Any:
            self._pacer.charge()
            return attr(*args, **kwargs)

        return paced


def paced_adapters(adapters: Any, pacer: ChatPacer) -> Any:
    """A shallow copy of `adapters` whose chat adapters (CHAT_ADAPTERS) go through `pacer`."""
    out = copy.copy(adapters)
    for name in CHAT_ADAPTERS:
        setattr(out, name, _PacedAdapter(getattr(adapters, name), pacer))
    return out


# ---------------------------------------------------------------- suites


@dataclass(frozen=True)
class RunOptions:
    suite: str
    retriever: str = "both"
    repeats: int = 1
    item_ids: tuple[str, ...] | None = None
    live_speed: int | None = None
    live_clock: str | None = None

    def __post_init__(self) -> None:
        if self.suite not in (*ROW_SUITES, "all"):
            raise ValueError("unknown suite")
        if self.retriever not in RETRIEVER_CHOICES:
            raise ValueError("unknown retriever")
        if not 1 <= self.repeats <= 10:
            raise ValueError("repeats must be between 1 and 10")
        if self.item_ids is not None:
            ids = tuple(self.item_ids)
            if not ids or len(set(ids)) != len(ids) or not all(REQUEST_ITEM_ID.match(i) for i in ids):
                raise ValueError("invalid item_ids")

    @property
    def suites(self) -> tuple[str, ...]:
        return ROW_SUITES if self.suite == "all" else (self.suite,)

    @property
    def retrievers(self) -> tuple[str, ...]:
        return RETRIEVERS if self.retriever == "both" else (self.retriever,)


@dataclass
class ItemContext:
    settings: Settings
    adapters: Any  # paced for paced suites
    suite: str
    retriever: str | None
    repeat: int
    clock: Callable[[], float]
    options: RunOptions


class Suite(Protocol):
    """One eval suite (S2 retrieval, S3 grading, S4 live). Rows hold IDs, scores, flags and timings only."""

    name: str  # "retrieval" | "grading" | "live" (eval_result.suite)
    paced: bool  # True for retrieval and grading; the live suite is never paced
    uses_retriever: bool  # False: rows carry retriever null (grading)

    def item_ids(self, selected: Sequence[str] | None) -> list[str]:
        """The suite's units of work: all of them for None, else those in `selected` that belong to it."""
        ...

    def max_chat_calls(self, item_id: str) -> int:
        """Upper bound of chat calls `run_item` makes for this item (the pacer reserves this many)."""
        ...

    def run_item(self, ctx: ItemContext, item_id: str) -> list[dict[str, Any]]: ...

    def error_rows(self, ctx: ItemContext, item_id: str, error_class: str) -> list[dict[str, Any]]:
        """Rows recording that the item failed or timed out (outcome `error`, the exception class only)."""
        ...

    def metrics(
        self, rows: Sequence[Mapping[str, Any]], *, repeats: int, retrievers: Sequence[str]
    ) -> dict[str, Any]:
        """A partial `metrics` object (any of rows, live_gate, stability, flags, ab_diffs, floor_sweep)."""
        ...


SuiteFactory = Callable[[Settings, Any], Suite]
SUITE_FACTORIES: dict[str, SuiteFactory] = {}  # S2-S4 register "retrieval", "grading", "live"


def register_suite(name: str, factory: SuiteFactory) -> None:
    if name not in ROW_SUITES:
        raise ValueError("unknown suite")
    SUITE_FACTORIES[name] = factory


def build_suites(
    names: Iterable[str],
    settings: Settings,
    adapters: Any,
    factories: Mapping[str, SuiteFactory] | None = None,
) -> dict[str, Suite]:
    factories = SUITE_FACTORIES if factories is None else factories
    missing = [n for n in names if n not in factories]
    if missing:
        raise LookupError(f"suite not available yet: {', '.join(missing)}")
    return {n: factories[n](settings, adapters) for n in names}


# ---------------------------------------------------------------- config snapshot


def _canonical(obj: Any) -> str:
    return json.dumps(obj, sort_keys=True, ensure_ascii=False, separators=(",", ":"))


def file_sha256(path: Path, kind: str) -> str:
    """The baseline.json hash: canonical JSON; a JSONL file hashes its records joined by '\\n'."""
    text = path.read_text(encoding="utf-8")
    if kind == "jsonl":
        canon = "\n".join(_canonical(json.loads(line)) for line in text.splitlines() if line.strip())
    else:
        canon = _canonical(json.loads(text))
    return hashlib.sha256(canon.encode("utf-8")).hexdigest()


def data_hashes(data_dir: Path) -> dict[str, str]:
    return {key: file_sha256(data_dir / name, kind) for key, (name, kind) in DATA_FILES.items()}


_DEPLOYMENT = re.compile(r"^[A-Za-z0-9._-]{1,64}$")


def _deployment(settings: Settings, value: str) -> str | None:
    return value if not settings.mock_azure and _DEPLOYMENT.match(value or "") else None


def config_snapshot(
    settings: Settings, *, live_speed: int | None = None, live_clock: str | None = None
) -> dict[str, Any]:
    """`eval_run.config`: an allowlist (eval.common.json#/$defs/config). Never endpoints, hosts, keys,
    connection strings or PG settings, so every key is named here and nothing is copied wholesale."""
    s = settings
    return {
        "mock_azure": s.mock_azure,
        "retriever_default": s.retriever,
        "chat_deployment": _deployment(s, s.chat_deployment),
        "embedding_deployment": _deployment(s, s.embedding_deployment),
        "embedding_dimensions": s.embedding_dimensions,
        "match_confidence_threshold": s.match_confidence_threshold,
        "candidate_top_k": s.candidate_top_k,
        "low_retrieval_floor_search": s.low_retrieval_floor_search,
        "low_retrieval_floor_pgvector": s.low_retrieval_floor_pgvector,
        "topic_carry_part0": s.topic_carry_part0,
        "pick_reasoning_effort": s.pick_reasoning_effort,
        "live_speculative_part0": s.live_speculative_part0,
        "live_question_end_silence_ms": s.live_question_end_silence_ms,
        "live_partial_min_interval_ms": s.live_partial_min_interval_ms,
        "live_speed": live_speed,
        "live_clock": live_clock,
        "eval_max_chat_per_min": s.eval_max_chat_per_min,
        "eval_run_timeout_s": s.eval_run_timeout_s,
        **data_hashes(s.data_path),
    }


def baseline_label(config: Mapping[str, Any], item_ids: Sequence[str] | None) -> str | None:
    """`m7-v1` only for the full pinned item set on data matching app/eval/baseline.json."""
    if item_ids is not None:
        return None
    pinned = json.loads(BASELINE_PATH.read_text(encoding="utf-8"))
    sections = {
        "eval_set_sha256": "eval_set",
        "practice_answers_sha256": "practice_answers",
        "live_script_sha256": "live_script",
    }
    if all(config.get(key) == pinned[section]["sha256"] for key, section in sections.items()):
        return pinned["baseline"]
    return None


# ---------------------------------------------------------------- rows

_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.:-]{0,63}$")  # IDs and enum values; no spaces, so no free text
_TIMING_KEY = re.compile(r"^[a-z0-9_]{1,40}_ms$")
_PART_ACTUAL = (
    "outcome",
    "abstained",
    "block_id",
    "confidence",
    "deterministic",
    "rule_id",
    "guard_swapped",
    "picked_block_id",
    "low_retrieval_support",
    "top_block_id",
    "top_score",
    "candidates",
    "missing_part",
    "detected",
    "published_parts",
    "error_class",
)
_PART_EXPECTED = ("expected_id", "acceptable_ids", "kind", "context_id")
_GRADING_ACTUAL = ("points", "error_class")
_GRADING_EXPECTED = ("category", "points", "wrong_figure_key_point_id")
_SHAPES: dict[str, dict[str, tuple[str, ...]]] = {
    "part_actual": {"": _PART_ACTUAL, "candidates": ("block_id", "score")},
    "part_expected": {"": _PART_EXPECTED},
    "grading_actual": {"": _GRADING_ACTUAL, "points": ("key_point_id", "verdict", "figure_result")},
    "grading_expected": {"": _GRADING_EXPECTED, "points": ("key_point_id", "verdict")},
}


def _scalar(value: Any) -> Any:
    if value is None or isinstance(value, bool | int):
        return value
    if isinstance(value, float):
        if not math.isfinite(value):
            raise ValueError("eval row holds a non-finite number")
        return value
    if isinstance(value, str):
        if not _ID.match(value):
            raise ValueError("eval row holds a value that is not an ID or code")
        return value
    raise ValueError("eval row holds an unsupported value")


def _project(obj: Mapping[str, Any], shape: str) -> dict[str, Any]:
    keys = _SHAPES[shape]
    out: dict[str, Any] = {}
    for key in keys[""]:
        if key not in obj:
            continue
        value = obj[key]
        if isinstance(value, list):
            nested = keys.get(key)
            out[key] = [{k: _scalar(v[k]) for k in nested if k in v} if nested else _scalar(v) for v in value]
        else:
            out[key] = _scalar(value)
    return out


def _timings(timings: Mapping[str, Any] | None) -> dict[str, int]:
    out: dict[str, int] = {}
    for key, value in (timings or {}).items():
        is_number = isinstance(value, int | float) and not isinstance(value, bool)
        if _TIMING_KEY.match(key) and is_number and math.isfinite(value) and value >= 0:
            out[key] = int(round(value))
    return out


def sanitize_row(row: Mapping[str, Any], *, suite: str, retriever: str | None, repeat: int) -> dict[str, Any]:
    """Project a suite row onto the eval_result shape: allowlisted keys only, strings must be IDs or codes.
    A free-text value (question, rationale, coaching, internal text) raises instead of being stored."""
    grading = suite == "grading"
    item_id = row["item_id"]
    if not isinstance(item_id, str) or not _ID.match(item_id):
        raise ValueError("eval row item_id is not an ID")
    part = row.get("part")
    if part is not None and (not isinstance(part, int) or isinstance(part, bool) or part < 0):
        raise ValueError("eval row part is not a part index")

    def flag(key: str) -> bool | None:
        v = row.get(key)
        return v if isinstance(v, bool) else None

    return {
        "suite": suite,
        "retriever": None if grading else retriever,
        "repeat": repeat,
        "item_id": item_id,
        "part": None if grading else part,
        "expected": _project(row.get("expected") or {}, "grading_expected" if grading else "part_expected"),
        "actual": _project(row.get("actual") or {}, "grading_actual" if grading else "part_actual"),
        "ok": flag("ok"),
        "ok_strict": None if grading else flag("ok_strict"),
        "timings": _timings(row.get("timings")),
    }


# ---------------------------------------------------------------- metric helpers


def sample(num: int | None, den: int | None, value: float | None = None) -> dict[str, Any]:
    """eval.common.json#/$defs/sample. A ratio is num/den, null (n/a) when den is 0, never 0% or 100%."""
    if value is None and num is not None and den:
        value = num / den
    if den == 0:
        value = None
    return {"value": value, "num": num, "den": den}


_OPS: dict[str, Callable[[float, float], bool]] = {
    ">=": lambda a, b: a >= b,
    "<=": lambda a, b: a <= b,
    "==": lambda a, b: math.isclose(a, b, abs_tol=1e-12),
}


def judge(
    target: Mapping[str, Any] | None,
    values: Sequence[float | None],
    mean: float | None,
    pooled: Mapping[str, Any] | None,
    min_den: int | None = None,
) -> str:
    """Verdict per METRICS.md: n/a for undefined, invalid for a too-small sample, report without a target."""
    defined = [v for v in values if v is not None]
    if target is None:
        return "report" if defined or (pooled and pooled.get("value") is not None) else "n/a"
    op, goal, on = _OPS[target["op"]], target["value"], target["judged_on"]
    if on == "pooled":
        if not pooled or pooled.get("value") is None:
            return "n/a"
        if min_den is not None and (pooled.get("den") or 0) < min_den:
            return "invalid"
        return "pass" if op(pooled["value"], goal) else "fail"
    if not defined:
        return "n/a"
    if on == "every_repeat":
        return "pass" if all(op(v, goal) for v in defined) else "fail"
    return "pass" if mean is not None and op(mean, goal) else "fail"


def metric_row(
    *,
    suite: str,
    retriever: str | None,
    name: str,
    unit: str,
    per_repeat: Sequence[Mapping[str, Any]],
    variant: str | None = None,
    stage: str | None = None,
    bucket: str | None = None,
    pooled: Mapping[str, Any] | None = None,
    target: Mapping[str, Any] | None = None,
    min_den: int | None = None,
) -> dict[str, Any]:
    """eval.common.json#/$defs/metric_row: mean/min/max over the repeats where the metric is defined."""
    values = [s["value"] for s in per_repeat]
    defined = [v for v in values if v is not None]
    mean = sum(defined) / len(defined) if defined else None
    return {
        "suite": suite,
        "retriever": retriever,
        "name": name,
        "variant": variant,
        "stage": stage,
        "bucket": bucket,
        "unit": unit,
        "per_repeat": [dict(s) for s in per_repeat],
        "pooled": dict(pooled) if pooled is not None else None,
        "mean": mean,
        "min": min(defined) if defined else None,
        "max": max(defined) if defined else None,
        "target": dict(target) if target is not None else None,
        "verdict": judge(target, values, mean, pooled, min_den),
    }


def merge_metrics(partials: Iterable[Mapping[str, Any]]) -> dict[str, Any]:
    out: dict[str, Any] = {
        "rows": [],
        "live_gate": None,
        "stability": [],
        "flags": [],
        "ab_diffs": [],
        "floor_sweep": [],
    }
    for part in partials:
        for key in ("rows", "stability", "flags", "ab_diffs", "floor_sweep"):
            out[key].extend(part.get(key) or [])
        if part.get("live_gate") is not None:
            out["live_gate"] = {**(out["live_gate"] or {}), **part["live_gate"]}
    return out


# ---------------------------------------------------------------- runner


class RunInterrupted(Exception):
    """The run went over EVAL_RUN_TIMEOUT_S or was asked to stop (shutdown)."""

    def __init__(self, error_class: str | None) -> None:
        super().__init__()
        self.error_class = error_class


class EvalStartError(RuntimeError):
    """`queued -> running` failed (rejected, or the store raised): the run never started. Carries the
    exception class only; the run is left `interrupted` (Lead #147 item 3)."""

    def __init__(self, error_class: str) -> None:
        super().__init__(error_class)
        self.error_class = error_class


def _ts(value: Any) -> str | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        return value.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"
    return str(value)


def _set_error(span: trace.Span, error_class: str) -> None:
    span.set_attribute("error.type", error_class)
    span.set_status(Status(StatusCode.ERROR))  # no description: messages may carry text


class EvalRunner:
    """Runs one eval at a time: create (queued) then execute (running -> terminal)."""

    def __init__(
        self,
        settings: Settings,
        adapters: Any,
        store: EvalStore,
        suites: Mapping[str, Suite],
        *,
        clock: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], None] = time.sleep,
        now: Callable[[], datetime] = utc_now,
        item_timeout_s: float = ITEM_TIMEOUT_S,
        git_sha: str | None = None,
        pause: Callable[[], bool] | None = None,
        pause_poll_s: float = 1.0,
        pace_waits: bool | None = None,
    ) -> None:
        self.settings, self.adapters, self.store, self.suites = settings, adapters, store, dict(suites)
        self.clock, self.sleep, self.now = clock, sleep, now
        self.item_timeout_s = item_timeout_s
        self.git_sha = git_sha
        self.pause, self.pause_poll_s = pause, pause_poll_s  # D6: hold between items while this is true
        # MOCK_AZURE has no service limit: the pacer keeps its accounting but skips the waits (default)
        enforce = (not settings.mock_azure) if pace_waits is None else pace_waits
        self.pacer = ChatPacer(settings.eval_max_chat_per_min, clock=clock, sleep=sleep, enforce=enforce)
        self._stop = threading.Event()
        self._executor: concurrent.futures.ThreadPoolExecutor | None = None
        self.final_error: str | None = None  # error class when the terminal status could not be recorded

    def request_stop(self) -> None:
        """Shutdown: the run stops before its next item and becomes `interrupted`."""
        self._stop.set()

    def _units(self, options: RunOptions) -> list[tuple[Suite, str | None, int, str]]:
        units: list[tuple[Suite, str | None, int, str]] = []
        for name in options.suites:
            suite = self.suites[name]
            items = suite.item_ids(options.item_ids)
            retrievers: Sequence[str | None] = options.retrievers if suite.uses_retriever else (None,)
            for repeat in range(1, options.repeats + 1):
                for retriever in retrievers:
                    units += [(suite, retriever, repeat, item) for item in items]
        return units

    def create(self, options: RunOptions) -> str:
        missing = [n for n in options.suites if n not in self.suites]
        if missing:
            raise LookupError(f"suite not available yet: {', '.join(missing)}")
        run_id = new_run_id()
        self.store.create_run(
            {
                "id": run_id,
                "suite": options.suite,
                "retriever": options.retriever,
                "status": "queued",
                "repeats": options.repeats,
                "item_ids": list(options.item_ids) if options.item_ids is not None else None,
                "created_at": self.now(),
                "git_sha": self.git_sha,
                "config": config_snapshot(
                    self.settings, live_speed=options.live_speed, live_clock=options.live_clock
                ),
                "progress_total": len(self._units(options)),
            }
        )
        return run_id

    def run(self, options: RunOptions) -> dict[str, Any]:
        return self.execute(self.create(options), options)

    def execute(self, run_id: str, options: RunOptions) -> dict[str, Any]:
        try:
            started = self.store.transition(run_id, "running", started_at=self.now())
        except Exception as exc:  # the class only; leave the run finished so it never blocks the next one
            error_class = type(exc).__name__
            with contextlib.suppress(Exception):  # else startup recovery (`--recover`, app start) finishes it
                self.store.transition(run_id, "interrupted", ended_at=self.now(), error_class=error_class)
            raise EvalStartError(error_class) from None
        if not started:
            raise EvalStartError("EvalTransitionRejected")
        start = self.clock()
        rows_by_suite: dict[str, list[dict[str, Any]]] = {n: [] for n in options.suites}
        status, error_class = "succeeded", None
        with _tracer.start_as_current_span(
            "eval.run",
            attributes={
                "eval.run_id": run_id,
                "eval.suite": options.suite,
                "eval.retriever": options.retriever,
                "eval.repeats": options.repeats,
                "eval.items": len(options.item_ids) if options.item_ids is not None else -1,
            },
        ) as span:
            try:
                self._loop(run_id, options, start, rows_by_suite)
            except RunInterrupted as exc:
                status, error_class = "interrupted", exc.error_class
            except Exception as exc:  # the class only, never the message (it may carry text)
                status, error_class = "failed", type(exc).__name__
                _set_error(span, error_class)
            finally:
                self._close_executor()
            metrics = self._metrics(options, rows_by_suite)
            span.set_attribute("eval.status", status)
            span.set_attribute("eval.pacer_waits", self.pacer.waits)
            span.set_attribute("eval.chat_calls", self.pacer.calls)
            if not self.store.transition(
                run_id, status, ended_at=self.now(), metrics=metrics, error_class=error_class
            ):
                # Another process (startup recovery) already finished this run; never overwrite its status.
                self.final_error = "EvalTransitionRejected"
                _set_error(span, self.final_error)
                _log.error("eval run final transition rejected (%s)", self.final_error)
        return self.detail(run_id)

    def _metrics(self, options: RunOptions, rows_by_suite: Mapping[str, list[dict[str, Any]]]) -> Any:
        try:
            return merge_metrics(
                self.suites[name].metrics(rows, repeats=options.repeats, retrievers=options.retrievers)
                for name, rows in rows_by_suite.items()
            )
        except Exception:
            return None

    def _loop(
        self,
        run_id: str,
        options: RunOptions,
        start: float,
        rows_by_suite: dict[str, list[dict[str, Any]]],
    ) -> None:
        units = self._units(options)
        paced = paced_adapters(self.adapters, self.pacer)
        for done, (suite, retriever, repeat, item_id) in enumerate(units):
            self._gate(run_id, start)
            ctx = ItemContext(
                settings=self.settings,
                adapters=paced if suite.paced else self.adapters,
                suite=suite.name,
                retriever=retriever,
                repeat=repeat,
                clock=self.clock,
                options=options,
            )
            if suite.paced:
                self.pacer.admit(suite.max_chat_calls(item_id))  # before the item: never timed or budgeted
                self._gate(run_id, start)  # the pacer may have waited: look again before starting the item
            raw = self._run_item(suite, ctx, item_id)
            rows = [sanitize_row(r, suite=suite.name, retriever=retriever, repeat=repeat) for r in raw]
            self.store.add_results(run_id, rows)
            rows_by_suite[suite.name].extend(rows)
            self.store.update_progress(run_id, done + 1, len(units))

    def _gate(self, run_id: str, start: float) -> None:
        """Between items: stop on a stop request, the run timeout, or when the run is no longer `running`
        in the store (another process's recovery marked it `interrupted`, Lead #147 item 2); hold while
        `pause` says a live session is active (D6), the run staying `running`."""
        paused = False
        while True:
            if self._stop.is_set():
                raise RunInterrupted(None)
            if self.clock() - start > self.settings.eval_run_timeout_s:
                raise RunInterrupted("TimeoutError")
            if self.store.status(run_id) != "running":
                raise RunInterrupted(None)
            if self.pause is None or not self.pause():
                if paused:
                    _log.info("eval run resumed")
                return
            if not paused:
                _log.info("eval run paused (live session active)")
                paused = True
            self.sleep(self.pause_poll_s)

    def _executor_for(self) -> concurrent.futures.ThreadPoolExecutor:
        if self._executor is None:
            self._executor = concurrent.futures.ThreadPoolExecutor(1, thread_name_prefix="eval-item")
        return self._executor

    def _close_executor(self) -> None:
        if self._executor is not None:
            self._executor.shutdown(wait=False, cancel_futures=True)
            self._executor = None

    def _run_item(self, suite: Suite, ctx: ItemContext, item_id: str) -> list[dict[str, Any]]:
        """One item with a hard timeout (a hung call cannot stall the run) and the default call budgets."""
        attrs = {
            "eval.suite": suite.name,
            "eval.retriever": ctx.retriever or "",
            "eval.repeat": ctx.repeat,
            "eval.item_id": item_id,
        }
        with _tracer.start_as_current_span("eval.item", attributes=attrs) as span:
            began = self.clock()

            def call() -> list[dict[str, Any]]:
                with call_budget(None):
                    return list(suite.run_item(ctx, item_id))

            future = self._executor_for().submit(contextvars.copy_context().run, call)
            error_class = None
            try:
                rows = future.result(timeout=self.item_timeout_s)
                if self.clock() - began > self.item_timeout_s:
                    error_class = "TimeoutError"
            except concurrent.futures.TimeoutError:
                error_class = "TimeoutError"
                self._close_executor()  # the stuck worker is abandoned; the next item gets a fresh one
            except Exception as exc:
                error_class = type(exc).__name__
            if error_class is not None:
                _set_error(span, error_class)
                rows = list(suite.error_rows(ctx, item_id, error_class))
            span.set_attribute("eval.rows", len(rows))
            span.set_attribute("eval.item_ms", int((self.clock() - began) * 1000))
            return rows

    # --- read side (CLI now, API in S5)

    def detail(self, run_id: str, offset: int = 0, limit: int = 500) -> dict[str, Any]:
        run = self.store.get_run(run_id)
        if run is None:
            raise LookupError("run_not_found")
        rows, total = self.store.list_results(run_id, offset, limit)
        return run_detail(run, rows, total, offset=offset, limit=limit)


def _confident_wrong(metrics: Mapping[str, Any] | None) -> int | None:
    if not metrics:
        return None
    nums = [
        s["num"]
        for row in metrics.get("rows", [])
        if row["name"] == "confident_wrong"
        for s in row["per_repeat"]
        if s.get("num") is not None
    ]
    return sum(nums) if nums else None


def _verdict(status: str, metrics: Mapping[str, Any] | None) -> str | None:
    if status != "succeeded" or not metrics:
        return None
    verdicts = {row["verdict"] for row in metrics.get("rows", [])}
    if "fail" in verdicts:
        return "fail"
    return "pass" if "pass" in verdicts else "report"


def run_summary(run: Mapping[str, Any]) -> dict[str, Any]:
    """eval.common.json#/$defs/run_summary from an eval_run row."""
    config = run["config"]
    item_ids = run.get("item_ids")
    return {
        "run_id": str(run["id"]),
        "suite": run["suite"],
        "retriever": run["retriever"],
        "status": run["status"],
        "repeats": run["repeats"],
        "item_ids": list(item_ids) if item_ids is not None else None,
        "baseline": baseline_label(config, item_ids),
        "mock_azure": bool(config["mock_azure"]),
        "created_at": _ts(run["created_at"]),
        "started_at": _ts(run.get("started_at")),
        "ended_at": _ts(run.get("ended_at")),
        "git_sha": run.get("git_sha"),
        "progress": {"done": run.get("progress_done", 0), "total": run.get("progress_total", 0)},
        "confident_wrong": _confident_wrong(run.get("metrics")),
        "verdict": _verdict(run["status"], run.get("metrics")),
        "error_class": run.get("error_class"),
    }


def result_row(row: Mapping[str, Any]) -> dict[str, Any]:
    """eval.result.json (the public row shape)."""
    keys = (
        "suite",
        "retriever",
        "repeat",
        "item_id",
        "part",
        "expected",
        "actual",
        "ok",
        "ok_strict",
        "timings",
    )
    return {"run_id": str(row["run_id"]), **{k: row[k] for k in keys}}


def run_detail(
    run: Mapping[str, Any],
    rows: Sequence[Mapping[str, Any]],
    total: int,
    *,
    offset: int = 0,
    limit: int = 100,
) -> dict[str, Any]:
    """eval.run.detail.json."""
    return {
        **run_summary(run),
        "config": run["config"],
        "metrics": run.get("metrics"),
        "items": {"offset": offset, "limit": limit, "total": total, "rows": [result_row(r) for r in rows]},
    }


# ---------------------------------------------------------------- report


def _fmt(value: float | None, unit: str) -> str:
    if value is None:
        return "n/a"
    if unit == "ratio":
        return f"{value * 100:.1f}%"
    if unit == "ms":
        return f"{value:.0f} ms"
    return f"{value:g}"


_VERDICT_TEXT = {"invalid": "invalid (sample too small)", "n/a": "n/a"}
# Suite-specific report sections (S2: A/B and #84 floor sweep): each returns Markdown lines for a run detail.
REPORT_SECTIONS: list[Callable[[Mapping[str, Any]], list[str]]] = []


def markdown(detail: Mapping[str, Any]) -> str:
    lines = [
        f"# Eval run {detail['run_id']}",
        "",
        f"- Suite: {detail['suite']} · retriever: {detail['retriever']} · repeats: {detail['repeats']}",
        f"- Status: {detail['status']}"
        + (f" ({detail['error_class']})" if detail.get("error_class") else "")
        + f" · verdict: {detail['verdict'] or 'n/a'}",
        f"- Items: {', '.join(ids) if (ids := detail.get('item_ids')) is not None else 'all (pinned set)'}"
        f" · baseline: {detail['baseline'] or 'not comparable'}",
        f"- Mock Azure: {detail['mock_azure']} · git: {detail['git_sha'] or 'unknown'}"
        f" · progress: {detail['progress']['done']}/{detail['progress']['total']}",
        f"- Started: {detail['started_at'] or '-'} · ended: {detail['ended_at'] or '-'}",
        "",
        "| Suite | Retriever | Metric | Variant | Stage | Bucket | Mean | Min | Max | Target | Verdict |",
        "|---|---|---|---|---|---|---|---|---|---|---|",
    ]
    metrics = detail.get("metrics") or {}
    for row in metrics.get("rows", []):
        target = row.get("target")
        goal = (
            f"{target['op']} {_fmt(target['value'], row['unit'])} ({target['judged_on']})" if target else "-"
        )
        lines.append(
            f"| {row['suite']} | {row['retriever'] or '-'} | {row['name']} | {row['variant'] or '-'} "
            f"| {row['stage'] or '-'} | {row['bucket'] or '-'} | {_fmt(row['mean'], row['unit'])} "
            f"| {_fmt(row['min'], row['unit'])} | {_fmt(row['max'], row['unit'])} | {goal} "
            f"| {_VERDICT_TEXT.get(row['verdict'], row['verdict'])} |"
        )
    if not metrics.get("rows"):
        lines.append("| - | - | (no metrics) | - | - | - | n/a | n/a | n/a | - | - |")
    flags = metrics.get("flags") or []
    if flags:
        lines += ["", "## Flags", ""]
        for f in flags:
            where = " ".join(str(v) for v in (f.get("retriever"), f.get("item_id")) if v)
            if f.get("part") is not None:
                where += f" part {f['part']}"
            if f.get("k") is not None:
                where += f" ({f['k']}/{f['n']})"
            lines.append(f"- `{f['code']}` {where}".rstrip())
    for section in REPORT_SECTIONS:
        lines += section(detail)
    return "\n".join(lines) + "\n"


def write_report(detail: Mapping[str, Any], out: Path) -> tuple[Path, Path]:
    out.parent.mkdir(parents=True, exist_ok=True)
    json_path, md_path = out.with_suffix(".json"), out.with_suffix(".md")
    json_path.write_text(json.dumps(detail, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    md_path.write_text(markdown(detail), encoding="utf-8")
    return json_path, md_path
