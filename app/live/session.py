"""Live session pipeline (M6 S2, SQUAD_BOOTSTRAP.md §3.7 and §7 "Live contract").

Transport free: transcript input goes in through `transcript_partial` / `transcript_final`, human actions
through `select` / `show_reminder` / `set_turn` / `ack`, and every broadcast leaves through the subscribers as
`(stream, frame)`, `stream` being `ir` or `exec`. Each `ir` frame is stored in `live_event`; the `exec` frame
is the fixed projection of that row (`exec_seq`), so the Executive stream never carries IR-only traffic.

No model output reaches a screen: candidates come from the retrieval core (`ask(..., mode="live")`), the iPad
gets a block ID only after a human confirm or override, and the block text is read from the store by the view.
Early start (M6 latency option J): the split and pick start at the last analyst final, during the
end-of-question wait; their results are held and published only once the question closes, and only if no
speech, turn or follow-up change arrived in between (otherwise the close reruns on the full text).
Logs carry counts, stages and error type names only: never transcript or question text, session IDs or object
IDs. The one exception is a reference reminder ID (e.g. `REM-10`) when a reminder is withheld for
internal-only text (#128); its text is never logged.
"""

from __future__ import annotations

import copy
import json
import logging
import queue
import re
import secrets
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from opentelemetry import trace

from app.ingest.redact import contains_internal
from app.live.clock import iso_ms
from app.live.script import load_script
from app.models import family_id
from app.retrieval.core import PartResult, deferred_match_log

log = logging.getLogger("app.live")
_tracer = trace.get_tracer("podium.live")

LIVE_ROLES = frozenset({"IR", "Admin", "Executive"})
CONTROL_ROLES = frozenset({"IR", "Admin"})
ACTIVE = frozenset({"running", "stopped"})
OPEN_PARTS = frozenset({"pending", "proposed", "abstained"})
_EPSILON_S = 1e-6
TABLES = ("live_session", "live_event", "selection_audit")
EXEC_REMINDER_KEYS = ("reminder_event_id", "reminder_id", "title", "severity", "approved_text")

_CUE = re.compile(r"next question comes from (?P<name>[^.,]+?) (?:with|from|at) ", re.I)
_INTERROGATIVE = re.compile(
    r"(?:^|[.!?;:]\s+|\s-\s)(?:what|how|why|when|where|who|whom|which|whose|could|can|would|will|is|are|"
    r"was|were|do|does|did|should|shall|has|have|had|may|might|any)\b",
    re.I,
)


class LiveError(Exception):
    """A refused live action; `status` and `detail` are the HTTP status and the contract's `detail` code."""

    def __init__(self, status: int, detail: str) -> None:
        super().__init__(detail)
        self.status = status
        self.detail = detail


class _Ended(Exception):
    """Raised into retrieval when the session ended mid-question: no later part is retrieved or published."""


class _Discarded(Exception):
    """Raised into an early run that later speech made stale: it stops at its next step."""


@dataclass(frozen=True)
class SessionConfig:
    source: str = "script"  # "script" | "microphone"
    script_id: str | None = "SIM-A"
    speed: int = 1
    gate: str = "ir"  # "ir" | "exec"
    retriever: str = "search"
    # Server-side only (never from a request body): "eval" marks the eval live harness's own sessions, which
    # neither block nor pause an eval run (D6). Kept in memory; not a §6 column.
    origin: str = "user"


Subscriber = Callable[[str, dict[str, Any]], None]
Retrieve = Callable[..., Any]
Spawn = Callable[[Callable[[], None]], None]


def spawn_thread(job: Callable[[], None]) -> None:
    """The app's early-start runner: one short-lived daemon thread per early run, so a stale run still
    finishing its current model call never delays the next one."""
    threading.Thread(target=job, name="live-early-start", daemon=True).start()


class _Speculation:
    """One early run of the split and pick (option J). It runs off the session lock and holds every result in
    a queue; at the close, if its key still matches, `replay` hands them to the publishing callbacks in order
    (waiting for the rest), otherwise it is discarded. `match_log` rows are held too and written only by the
    run that is used."""

    def __init__(self, key: tuple[Any, ...], status: Callable[[], str]) -> None:
        self.key = key
        self.discarded = False
        self.records: list[dict[str, Any]] = []
        self._status = status
        self._events: queue.SimpleQueue[tuple[str, Any]] = queue.SimpleQueue()

    def discard(self) -> None:
        self.discarded = True

    def _check(self) -> None:
        if self.discarded:
            raise _Discarded
        if self._status() == "ended":
            raise _Ended

    def _on_split(self, texts: list[str]) -> None:
        self._check()
        self._events.put(("split", list(texts)))

    def _on_part(self, index: int, part: PartResult) -> None:
        self._check()
        self._events.put(("part", (index, part)))

    def run(
        self, retrieve: Retrieve, text: str, context: str | None, retriever: str, session_id: str
    ) -> None:
        outcome = "ready"
        with _tracer.start_as_current_span(
            "live.early_start", record_exception=False, set_status_on_exception=False
        ) as span:
            span.set_attribute("podium.speculative", True)
            try:
                with deferred_match_log(self.records):
                    result = retrieve(
                        text,
                        context,
                        retriever,
                        mode="live",
                        session_id=session_id,
                        on_split=self._on_split,
                        on_part=self._on_part,
                    )
                self._events.put(("done", result))
            except BaseException as exc:
                outcome = {_Discarded: "discarded", _Ended: "ended"}.get(type(exc), "failed")
                self._events.put(("error", exc))
                if not isinstance(exc, Exception):
                    raise
            finally:
                span.set_attribute("podium.early_start", outcome)

    def replay(
        self, on_split: Callable[[list[str]], None], on_part: Callable[[int, PartResult], None]
    ) -> Any:
        """At the close: publish what is held, then each later result as it lands; returns the AskResult."""
        try:
            while True:
                kind, value = self._events.get()
                if kind == "split":
                    on_split(value)
                elif kind == "part":
                    on_part(*value)
                elif kind == "error":
                    raise value
                else:
                    return value
        except BaseException:
            self.discard()
            raise


def is_question(text: str) -> bool:
    """Interrogative cue: a question mark, or an interrogative word starting a sentence or a clause."""
    return "?" in text or bool(_INTERROGATIVE.search(text.strip()))


def _reminder_label(reminder: Any, index: int) -> str:
    """The reminder ID for a log line, or its position when the ID is not a plain, marker-free string."""
    rid = reminder.get("id") if isinstance(reminder, dict) else None
    return rid if isinstance(rid, str) and not contains_internal(rid) else f"#{index}"


def load_reminders(data_path: Path) -> list[dict[str, Any]]:
    """Reminders from `reminders.json`. Guardrail 4 (#128): a reminder carrying internal-only text in any
    field is dropped whole and logged by ID only, so it can never trigger or reach the Executive."""
    path = Path(data_path) / "reminders.json"
    if not path.exists():
        return []
    reminders = []
    for i, r in enumerate(json.loads(path.read_text(encoding="utf-8"))):
        if contains_internal(r):
            log.warning("reminder dropped at load: internal-only text reminder=%s", _reminder_label(r, i))
            continue
        r["_patterns"] = [
            (kw, re.compile(rf"(?<![\w]){re.escape(kw)}(?![\w])", re.I)) for kw in r.get("keywords") or []
        ]
        reminders.append(r)
    return reminders


class LiveSession:
    def __init__(
        self,
        cfg: SessionConfig,
        *,
        store: Any,
        retrieve: Retrieve,
        settings: Any,
        clock: Any,
        session_id: str,
        speculate: Spawn | None = spawn_thread,
    ) -> None:
        self.cfg = cfg
        self.id = session_id
        self.store = store
        self._retrieve = retrieve
        self._settings = settings
        self._clock = clock
        self._lock = threading.RLock()
        self._subscribers: list[Subscriber] = []
        self.status = "created"
        self.write_failures = dict.fromkeys(TABLES, 0)
        self._seq = {"ir": 0, "exec": 0}
        self._started_mono: float | None = None
        # The silence window is script time: a replay at ×N closes a question after window / N (Lead, #85 Q9).
        self._silence_s = (
            settings.live_question_end_silence_ms / 1000 / (cfg.speed if cfg.source == "script" else 1)
        )
        self._partial_gap_s = settings.live_partial_min_interval_ms / 1000
        self._last_partial: dict[str, float] = {}
        # Speaker turns and the analyst floor (D6).
        self._turn = {"speaker_role": None, "speaker_id": None, "source": None, "follow_up": False}
        self._floor_last: dict[str, Any] | None = None
        self._force_follow_up = False
        self._speakers = self._speaker_names()
        # Question segmentation.
        self._pending: dict[str, Any] | None = None
        self._deadline: float | None = None
        self._speculate = speculate
        self._spec: _Speculation | None = None
        self._questions: list[dict[str, Any]] = []
        self._by_id: dict[str, dict[str, Any]] = {}
        # Reminders (D5).
        self._reminders = load_reminders(settings.data_path)
        self._cooldown: dict[tuple[str, str | None], float] = {}
        self._triggered: list[dict[str, Any]] = []
        self._cards: list[str] = []
        # The iPad: the block on it (`_shown`) and what it holds beneath any banner (`_base`).
        self._shown: dict[str, Any] | None = None
        self._base = "none"
        self._display_id = 0
        self._sent_display: dict[str, Any] | None = None
        self._display_sent_at: dict[int, float] = {}
        self._acked: set[int] = set()
        # Microphone input state (`session.state.data.input`, §7): ok | reconnecting | unavailable. A
        # microphone session has no input until its audio socket opens and transcription connects.
        self._input_state = "unavailable" if cfg.source == "microphone" else "ok"

    # ------------------------------------------------------------------ lifecycle

    @classmethod
    def create(
        cls,
        cfg: SessionConfig,
        *,
        store: Any,
        retrieve: Retrieve,
        settings: Any,
        clock: Any,
        created_by_oid: str,
        created_by_role: str,
        speculate: Spawn | None = spawn_thread,
    ) -> LiveSession:
        session = cls(
            cfg,
            store=store,
            retrieve=retrieve,
            settings=settings,
            clock=clock,
            session_id=secrets.token_urlsafe(16),
            speculate=speculate,
        )
        session._write(
            "live_session",
            store.add_live_session,
            {
                "id": session.id,
                "created_at": session._now(),
                "status": "created",
                "source": cfg.source,
                "script_id": cfg.script_id,
                "speed": cfg.speed,
                "gate": cfg.gate,
                "retriever": cfg.retriever,
                "created_by_oid": created_by_oid,
                "created_by_role": created_by_role,
            },
        )
        return session

    @property
    def speed(self) -> int:
        return self.cfg.speed

    def subscribe(self, fn: Subscriber) -> None:
        with self._lock:
            self._subscribers.append(fn)

    def unsubscribe(self, fn: Subscriber) -> None:
        with self._lock:
            if fn in self._subscribers:
                self._subscribers.remove(fn)

    def attach(
        self, fn: Subscriber, stream: str, viewers: list[dict[str, Any]] | None = None
    ) -> list[dict[str, Any]]:
        """Subscribe and take the connect snapshot under one lock, so no event falls between the two: every
        frame `fn` gets afterwards has a `seq` above the snapshot's."""
        with self._lock:
            self._subscribers.append(fn)
            return self.snapshot(stream, viewers)

    def viewers_changed(self, viewers: list[dict[str, Any]]) -> None:
        """Broadcast (and store) one merged `viewers.updated`; the transport does the merging (§7)."""
        with self._lock:
            if self.status == "ended":
                return
            self._emit("viewers.updated", {"viewers": copy.deepcopy(viewers)})

    def start(self) -> None:
        with self._lock:
            if self.status != "created":
                raise LiveError(409, "session_not_active")
            self.status = "running"
            self._started_mono = self._clock.monotonic()
            self._update_row({"status": "running", "started_at": self._now()})
            self._emit_state()

    def input_finished(self) -> None:
        """The script or microphone input ended: nothing new is detected, selection goes on (`stopped`)."""
        with self._lock:
            if self.status != "running":
                return
            self._pending, self._deadline = None, None
            self._discard_speculation()
            self.status = "stopped"
            self._update_row({"status": "stopped"})
            self._emit_state()

    def stop(self) -> None:
        self._end("stopped")

    def check_max_duration(self) -> bool:
        with self._lock:
            if self.status not in ACTIVE or self._started_mono is None:
                return False
            if self._clock.monotonic() - self._started_mono < self._settings.live_max_session_s:
                return False
        self._end("max_duration")
        return True

    def _end(self, reason: str) -> None:
        with self._lock:
            if self.status == "ended":
                return
            self.status = "ended"
            self._pending, self._deadline = None, None
            self._discard_speculation()
            self._cards = []
            self._update_row({"status": "ended", "ended_at": self._now(), "ended_reason": reason})
            self._emit_state()
            log.info("live session ended: reason=%s questions=%d", reason, len(self._questions))

    # ------------------------------------------------------------------ transcript input

    def transcript_partial(
        self, segment_id: str, role: str, speaker_id: str | None, text: str, t_start: float
    ) -> None:
        with self._lock:
            if self.status != "running":
                return
            now = self._clock.monotonic()
            if self._effective_role(role) == "analyst" and self._pending is not None:
                self._deadline = now + self._silence_s
            last = self._last_partial.get(segment_id)
            if last is not None and now - last < self._partial_gap_s:
                return
            self._last_partial[segment_id] = now
            self._emit(
                "transcript.partial",
                {
                    "segment_id": segment_id,
                    "speaker_role": role,
                    "speaker_id": speaker_id,
                    "text": text,
                    "t_start": t_start,
                },
            )

    def transcript_final(
        self,
        segment_id: str,
        role: str,
        speaker_id: str | None,
        text: str,
        t_start: float,
        t_end: float,
        markers: list[str] | None = None,
    ) -> None:
        job = self._transcript_final(segment_id, role, speaker_id, text, t_start, t_end, markers)
        if job is not None:
            self._spawn(job)

    def _transcript_final(
        self,
        segment_id: str,
        role: str,
        speaker_id: str | None,
        text: str,
        t_start: float,
        t_end: float,
        markers: list[str] | None,
    ) -> Callable[[], None] | None:
        with self._lock:
            if self.status != "running":
                return None
            self._last_partial.pop(segment_id, None)
            if role != "unknown":
                self._script_turn(role, speaker_id)
            self._emit(
                "transcript.final",
                {
                    "segment_id": segment_id,
                    "speaker_role": role,
                    "speaker_id": speaker_id,
                    "text": text,
                    "t_start": t_start,
                    "t_end": t_end,
                    "markers": list(markers or []),
                },
            )
            if role == "operator":
                self._operator_cue(text)
            if self._effective_role(role) != "analyst":
                return None
            speaker = speaker_id if speaker_id is not None else self._turn["speaker_id"]
            self._reminders_for(text, speaker)
            now = self._clock.monotonic()
            if self._pending is None:
                self._pending = {"texts": [], "segment_ids": [], "speaker_id": speaker}
            self._pending["texts"].append(text.strip())
            self._pending["segment_ids"].append(segment_id)
            self._pending["last_final"] = now
            self._deadline = now + self._silence_s
            return self._start_speculation()

    # ------------------------------------------------------------------ early start (option J)

    @staticmethod
    def _pending_text(pending: dict[str, Any]) -> str:
        return " ".join(t for t in pending["texts"] if t)

    def _question_key(self, pending: dict[str, Any], text: str) -> tuple[Any, ...]:
        """Everything a question's retrieval depends on (under the lock): an early run is used only if this
        is unchanged at the close."""
        follow_up_of = self._follow_up_parent(pending["speaker_id"])
        context = self._context_block(follow_up_of)
        return (text, pending["speaker_id"], follow_up_of, context, self.cfg.retriever)

    def _start_speculation(self) -> Callable[[], None] | None:
        """At an analyst final (under the lock): drop any earlier run, and start one on the text so far."""
        self._discard_speculation()
        if self._speculate is None:
            return None
        text = self._pending_text(self._pending)
        if not is_question(text):
            return None
        key = self._question_key(self._pending, text)
        spec = self._spec = _Speculation(key, lambda: self.status)
        context, retriever = key[3], key[4]
        return lambda: spec.run(self._retrieve, text, context, retriever, self.id)

    def _spawn(self, job: Callable[[], None]) -> None:
        try:
            self._speculate(job)
        except Exception as exc:  # noqa: BLE001 - no early start: the close runs retrieval as before
            log.warning("live early start failed: error=%s", type(exc).__name__)
            with self._lock:
                self._discard_speculation()

    def _discard_speculation(self) -> None:
        if self._spec is not None:
            self._spec.discard()
            self._spec = None

    def _take_speculation(self, key: tuple[Any, ...]) -> _Speculation | None:
        """At the close (under the lock): the early run if it was started on exactly this question."""
        spec, self._spec = self._spec, None
        if spec is None:
            return None
        if spec.discarded or spec.key != key:
            spec.discard()
            return None
        return spec

    def _write_match_log(self, records: list[dict[str, Any]]) -> None:
        for record in records:
            try:
                self.store.log_match(record)
            except Exception as exc:  # noqa: BLE001 - the audit trail never stops the call
                log.warning("match log write failed (%s)", type(exc).__name__)

    def next_deadline(self) -> float | None:
        with self._lock:
            return self._deadline if self.status == "running" else None

    # ------------------------------------------------------------------ microphone input (S4)

    def set_input(self, state: str) -> None:
        """The transcription input's state; a change is broadcast as `session.state` (§7 `input`)."""
        if state not in {"ok", "reconnecting", "unavailable"}:
            raise ValueError("unknown input state")
        with self._lock:
            if self.status == "ended" or state == self._input_state:
                return
            self._input_state = state
            self._emit_state()

    def asr_latency(self, value_ms: float) -> None:
        """`asr_final_ms`: speech end to final transcript, measured by the transcription adapter."""
        with self._lock:
            if self.status == "running":
                self._emit_latency("asr_final_ms", value_ms)

    def offset_s(self, mono: float) -> float:
        """Seconds from the session start to the monotonic time `mono` (transcript `t_start` / `t_end`)."""
        with self._lock:
            if self._started_mono is None:
                return 0.0
            return max(0.0, mono - self._started_mono)

    def answer_due(self) -> list[str]:
        """Close the pending analyst speech once the silence window has passed; returns the question IDs
        published (none when the speech had no interrogative cue). The question is published as soon as the
        split is known, and each part as soon as its candidates are ready (M6 Azure eval, D2)."""
        with self._lock:
            if (
                self.status != "running"
                or self._pending is None
                or self._deadline is None
                or self._clock.monotonic() + _EPSILON_S < self._deadline
            ):
                return []
            pending, self._pending, self._deadline = self._pending, None, None
            closed_at, closed_perf = self._clock.monotonic(), time.perf_counter()
            text = self._pending_text(pending)
            if not is_question(text):
                self._discard_speculation()
                return []
            key = self._question_key(pending, text)
            spec = self._take_speculation(key)
            follow_up_of, context = key[2], key[3]
            question_id = f"Q-{len(self._questions) + 1}"
            question = {
                "question_id": question_id,
                "text": text,
                "follow_up_of": follow_up_of,
                "context_block_id": context,
                "speaker_id": pending["speaker_id"],
                "segment_ids": list(pending["segment_ids"]),
                "parts": [],
                "detected_mono": closed_at,
            }
            # Reserve the ID so a concurrent close cannot reuse it; it is published once the split is known.
            self._questions.append(question)
            self._by_id[question_id] = question
            self._floor_last = question
            self._force_follow_up = False
            self._emit_closed(question_id, (closed_at - pending["last_final"]) * 1000)
        retriever = self.cfg.retriever
        published: set[int] = set()

        def on_split(texts: list[str]) -> None:
            with self._lock:
                if self.status == "ended":
                    raise _Ended
                self._detect(question, list(texts) or [text], retriever, closed_at, pending["last_final"])

        def on_part(index: int, part: PartResult) -> None:
            with self._lock:
                if self.status == "ended":
                    raise _Ended
                if index < len(question["parts"]):
                    # Marked first: a publish that fails after its candidates.updated never resends the part.
                    published.add(index)
                    self._publish_part(question, index, part, retriever, closed_at, closed_perf)

        failed = False
        try:
            if spec is not None:
                result = spec.replay(on_split, on_part)
            else:
                result = self._retrieve(
                    text,
                    context,
                    self.cfg.retriever,
                    mode="live",
                    session_id=self.id,
                    on_split=on_split,
                    on_part=on_part,
                )
            result_parts, retriever = list(result.parts) or [PartResult(text=text)], result.retriever
        except _Ended:
            result_parts = []
        except Exception as exc:  # noqa: BLE001 - a failed lookup abstains; the call goes on.
            log.warning("live retrieval failed: error=%s", type(exc).__name__)
            result_parts, failed = [], True
        if spec is not None:
            self._write_match_log(spec.records)
        with self._lock:
            detected = bool(question["parts"])
            if self.status == "ended":
                # The session ended while retrieval ran: nothing more is published (#85, S3).
                return [question_id] if detected else []
            if failed:
                # Parts already published stand; the rest abstain (Rob, M6 eval plan: abstain only).
                texts = [p["text"] for p in question["parts"]]
                result_parts = [PartResult(text=t) for t in texts] or [PartResult(text=text)]
            if not detected:
                texts = [p.text for p in result_parts]
                self._detect(question, texts, retriever, closed_at, pending["last_final"])
            for i, part in enumerate(result_parts[: len(question["parts"])]):
                if i not in published:
                    self._publish_part(question, i, part, retriever, closed_at, closed_perf)
            return [question_id]

    def _emit_closed(self, question_id: str, question_end_ms: float) -> None:
        """§7 `question.closed`: IR-only and timing-only, so the console shows "Searching…" before the split.
        The envelope `ts` is the close time (the zero of `candidates_emit_ms`); the span holds only the
        question ID and the end-of-question wait, never text."""
        with _tracer.start_as_current_span(
            "live.question_closed", record_exception=False, set_status_on_exception=False
        ) as span:
            span.set_attribute("podium.question_id", question_id)
            span.set_attribute("podium.question_end_ms", max(0, round(question_end_ms)))
            self._emit("question.closed", {"question_id": question_id})

    def _detect(
        self,
        question: dict[str, Any],
        texts: list[str],
        retriever: str,
        closed_at: float,
        last_final: float,
    ) -> None:
        """Publish the question with its parts pending, once the split is known and before any retrieval."""
        question["parts"] = [
            {
                "part": i,
                "text": part_text,
                "status": "pending",
                "result": None,
                "proposed_block_id": None,
                "proposed_confidence": None,
                "selected_block_id": None,
                "candidates_mono": None,
                "retriever": retriever,
            }
            for i, part_text in enumerate(texts)
        ]
        question_id = question["question_id"]
        self._emit(
            "question.detected",
            {
                "question_id": question_id,
                "text": question["text"],
                "parts": [{"part": p["part"], "text": p["text"]} for p in question["parts"]],
                "follow_up_of": question["follow_up_of"],
                "context_block_id": question["context_block_id"],
                "speaker_id": question["speaker_id"],
                "segment_ids": question["segment_ids"],
            },
        )
        self._emit_latency("question_end_ms", (closed_at - last_final) * 1000, question_id)
        self._emit_tracker()

    def _publish_part(
        self,
        question: dict[str, Any],
        index: int,
        part: PartResult,
        retriever: str,
        closed_at: float,
        closed_perf: float,
    ) -> None:
        state = question["parts"][index]
        result = part.to_dict()
        result["low_retrieval_support"] = bool(getattr(part, "low_retrieval_support", False))
        match = result.get("match") if not result.get("abstained") else None
        state["result"] = result
        if state["status"] == "pending":
            state["status"] = "proposed" if match else "abstained"
            state["proposed_block_id"] = match["block_id"] if match else None
            state["proposed_confidence"] = match.get("confidence") if match else None
        # Otherwise IR already acted on the pending part (override, clear, offline): that stands, and so does
        # the empty proposal its selection_audit row recorded; the late candidates are still sent to IR.
        state["candidates_mono"] = self._clock.monotonic()
        self._emit(
            "candidates.updated",
            {"question_id": question["question_id"], "part": index, "retriever": retriever, "result": result},
        )
        # From the question close (option J: an early run's time before the close is not counted). Virtual
        # clocks do not move during retrieval, so the wall time since the close is the floor of the sample.
        emit_s = max(self._clock.monotonic() - closed_at, time.perf_counter() - closed_perf, 0.0)
        self._emit_latency("candidates_emit_ms", emit_s * 1000, question["question_id"], index)
        self._emit_state_if_changed()
        self._emit_tracker()

    # ------------------------------------------------------------------ turns (D6)

    def _effective_role(self, role: str) -> str | None:
        return role if role != "unknown" else self._turn["speaker_role"]

    def _set_turn(self, role: str, speaker_id: str | None, source: str, follow_up: bool) -> None:
        self._turn = {
            "speaker_role": role,
            "speaker_id": speaker_id,
            "source": source,
            "follow_up": follow_up,
        }
        self._emit("turn.updated", dict(self._turn))

    def _script_turn(self, role: str, speaker_id: str | None) -> None:
        if (self._turn["speaker_role"], self._turn["speaker_id"]) == (role, speaker_id):
            return
        self._set_turn(role, speaker_id, "script" if self.cfg.source == "script" else "diarization", False)

    def _operator_cue(self, text: str) -> None:
        cue = _CUE.search(text)
        if not cue:
            return
        speaker_id = self._speakers.get(cue.group("name").strip().lower())
        self._floor_last, self._force_follow_up = None, False
        self._set_turn("analyst", speaker_id, "operator_cue", False)

    def set_turn(self, speaker_role: str, follow_up: bool = False, role: str = "IR") -> None:
        """IR's speaker buttons (Analyst / Executive / Operator) and Follow-up (D6)."""
        with self._lock:
            if role not in CONTROL_ROLES:
                raise LiveError(403, "forbidden")
            if self.status not in ACTIVE:
                raise LiveError(409, "session_not_active")
            if speaker_role == "analyst":
                if follow_up:
                    self._force_follow_up = True
                else:
                    self._floor_last, self._force_follow_up = None, False
            self._set_turn(speaker_role, None, "ir_button", bool(follow_up and speaker_role == "analyst"))

    def _follow_up_parent(self, speaker_id: str | None) -> str | None:
        if self._force_follow_up and self._questions:
            return self._questions[-1]["question_id"]
        last = self._floor_last
        if last is not None and speaker_id is not None and last["speaker_id"] == speaker_id:
            return last["question_id"]
        return None

    def _context_block(self, parent_id: str | None) -> str | None:
        """Nested follow-ups: the context is the previous question's block, as its focus-question family."""
        if parent_id is None:
            return None
        parent = self._by_id[parent_id]
        block_id = next(
            (p["selected_block_id"] for p in parent["parts"] if p["status"] == "displayed"), None
        ) or next((p["proposed_block_id"] for p in parent["parts"] if p["proposed_block_id"]), None)
        if block_id is None:
            return None
        try:
            block = self.store.get_block(block_id)
        except Exception as exc:  # noqa: BLE001
            log.warning("live context lookup failed: error=%s", type(exc).__name__)
            block = None
        if block and block.get("parent_id"):
            return block["parent_id"]
        return family_id(block_id)

    def _speaker_names(self) -> dict[str, str]:
        if self.cfg.source != "script" or not self.cfg.script_id:
            return {}
        try:
            speakers = load_script(self._settings.data_path, self.cfg.script_id)["speakers"]
        except (KeyError, OSError, ValueError):
            return {}
        return {label.split(" (")[0].strip().lower(): sid for sid, label in speakers.items()}

    # ------------------------------------------------------------------ reminders (D5)

    def _reminders_for(self, text: str, speaker_id: str | None) -> None:
        now = self._clock.monotonic()
        for i, reminder in enumerate(self._reminders):
            keyword = next((kw for kw, pattern in reminder["_patterns"] if pattern.search(text)), None)
            if keyword is None:
                continue
            if contains_internal({k: v for k, v in reminder.items() if k != "_patterns"}):
                log.warning("reminder withheld: internal-only text reminder=%s", _reminder_label(reminder, i))
                continue
            key = (reminder["id"], speaker_id)
            until = self._cooldown.get(key)
            if until is not None and now < until:
                continue
            self._cooldown[key] = now + float(reminder.get("cooldown_seconds") or 0)
            event = {
                "reminder_event_id": f"R-{len(self._triggered) + 1}",
                "reminder_id": reminder["id"],
                "title": reminder["title"],
                "severity": reminder["severity"],
                "approved_text": reminder["approved_text"],
                "related_ids": list(reminder.get("related_ids") or []),
                "keyword": keyword,
                "question_id": None,
                "shown_to_exec": False,
            }
            self._triggered.append(event)
            self._emit("reminder.triggered", copy.deepcopy(event))

    def show_reminder(self, reminder_event_id: str, role: str, name: str) -> None:
        """IR's one tap on **Show to executive**; repeating it changes nothing."""
        with self._lock:
            if role not in CONTROL_ROLES:
                raise LiveError(403, "forbidden")
            if self.status not in ACTIVE:
                raise LiveError(409, "session_not_active")
            event = next((e for e in self._triggered if e["reminder_event_id"] == reminder_event_id), None)
            if event is None:
                raise LiveError(404, "unknown_reminder")
            if event["shown_to_exec"]:
                return
            event["shown_to_exec"] = True
            self._cards.append(reminder_event_id)
            self._emit(
                "reminder.shown",
                {
                    "reminder_event_id": reminder_event_id,
                    "reminder_id": event["reminder_id"],
                    "actor_role": role,
                    "actor_name": name,
                },
            )

    # ------------------------------------------------------------------ selection (/select)

    def select(
        self,
        role: str,
        oid: str,
        name: str,
        question_id: str,
        part: int,
        block_id: str | None,
        action: str,
    ) -> int | None:
        """POST /select. Check order (Security #61 item 4): role, the Executive's limits, session status, the
        Executive's awaiting part (so its 409s never reveal whether a question exists), then the question,
        the body and the proposal."""
        with self._lock:
            if role not in LIVE_ROLES:
                raise LiveError(403, "forbidden")
            executive = role == "Executive"
            if executive and (self.cfg.gate != "exec" or action != "confirm" or block_id is not None):
                raise LiveError(403, "forbidden")
            if self.status not in ACTIVE:
                raise LiveError(409, "session_not_active")
            if executive and self._awaiting() != (question_id, part):
                raise LiveError(409, "nothing_to_confirm")
            question = self._by_id.get(question_id)
            if question is None or not isinstance(part, int) or not 0 <= part < len(question["parts"]):
                raise LiveError(409, "unknown_question")
            if not self._selectable(question):
                raise LiveError(409, "question_closed")
            state = question["parts"][part]
            if action in {"clear", "offline"}:
                if block_id is not None:
                    raise LiveError(422, "unknown_block")
                return self._close_part(question, state, action, role, oid, name)
            if action == "override":
                if not self._approved_block(block_id):
                    raise LiveError(422, "unknown_block")
                return self._show(question, state, action, block_id, "ir", role, oid, name)
            if action != "confirm":
                raise LiveError(422, "unknown_action")
            proposal = state["proposed_block_id"]
            if proposal is None or state["status"] in {"pending", "abstained"}:
                raise LiveError(409, "nothing_to_confirm")
            if block_id is not None and block_id != proposal:
                raise LiveError(409, "proposal_changed")
            shown = self._shown
            if shown and (shown["question_id"], shown["part"], shown["block_id"]) == (
                question_id,
                part,
                proposal,
            ):
                return shown["display_id"]
            return self._show(question, state, action, proposal, "podium", role, oid, name)

    def _approved_block(self, block_id: str | None) -> bool:
        if not block_id:
            return False
        try:
            block = self.store.get_block(block_id)
        except Exception as exc:  # noqa: BLE001
            log.warning("live block lookup failed: error=%s", type(exc).__name__)
            return False
        return bool(block) and block.get("kind") != "placemat"

    def _selectable(self, question: dict[str, Any]) -> bool:
        if self._question_status(question) == "open":
            return True
        on_ipad = {self._display()["question_id"], self._shown["question_id"] if self._shown else None}
        return question["question_id"] in on_ipad

    def _show(
        self,
        question: dict[str, Any],
        state: dict[str, Any],
        action: str,
        block_id: str,
        source: str,
        role: str,
        oid: str,
        name: str,
    ) -> int:
        latency_ms = self._action_latency(question, state)
        proposed = (state["proposed_block_id"], state["proposed_confidence"])
        self._display_id += 1
        display_id = self._display_id
        state["status"], state["selected_block_id"] = "displayed", block_id
        self._audit(
            question, state, action, proposed, block_id, source, display_id, role, oid, name, latency_ms
        )
        self._emit_selection(
            question, state, action, proposed, block_id, source, display_id, role, name, latency_ms
        )
        self._shown = {
            "question_id": question["question_id"],
            "part": state["part"],
            "block_id": block_id,
            "display_id": display_id,
        }
        self._base = "showing"
        self._cards = []
        self._emit("exec.display", dict(self._shown))
        self._display_sent_at[display_id] = self._clock.monotonic()
        self._emit_state_if_changed()
        self._emit_tracker()
        return display_id

    def _close_part(
        self, question: dict[str, Any], state: dict[str, Any], action: str, role: str, oid: str, name: str
    ) -> None:
        latency_ms = self._action_latency(question, state)
        proposed = (state["proposed_block_id"], state["proposed_confidence"])
        state["status"], state["selected_block_id"] = ("cleared" if action == "clear" else "offline"), None
        self._audit(question, state, action, proposed, None, "ir", None, role, oid, name, latency_ms)
        self._emit_selection(question, state, action, proposed, None, "ir", None, role, name, latency_ms)
        shown = self._shown
        if shown and (shown["question_id"], shown["part"]) == (question["question_id"], state["part"]):
            # The part on the iPad: the block goes, and a waiting banner (gate exec) comes back over nothing.
            self._shown, self._base, self._cards = None, ("cleared" if action == "clear" else "offline"), []
            self._send_display(self._base_display())
        self._emit_state_if_changed()
        self._emit_tracker()
        return None

    def _action_latency(self, question: dict[str, Any], state: dict[str, Any]) -> int:
        since = (
            state["candidates_mono"] if state["candidates_mono"] is not None else question["detected_mono"]
        )
        return max(0, round((self._clock.monotonic() - since) * 1000))

    def _audit(
        self,
        question: dict[str, Any],
        state: dict[str, Any],
        action: str,
        proposed: tuple[str | None, float | None],
        selected: str | None,
        source: str,
        display_id: int | None,
        role: str,
        oid: str,
        name: str,
        latency_ms: int,
    ) -> None:
        self._write(
            "selection_audit",
            self.store.add_selection_audit,
            {
                "ts": self._now(),
                "session_id": self.id,
                "question_id": question["question_id"],
                "part": state["part"],
                "proposed_block_id": proposed[0],
                "proposed_confidence": proposed[1],
                "selected_block_id": selected,
                "action": action,
                "source": source,
                "gate": self.cfg.gate,
                "display_id": display_id,
                "actor_oid": oid,
                "actor_name": name,
                "actor_role": role,
                "latency_ms": latency_ms,
            },
        )

    def _emit_selection(
        self,
        question: dict[str, Any],
        state: dict[str, Any],
        action: str,
        proposed: tuple[str | None, float | None],
        selected: str | None,
        source: str,
        display_id: int | None,
        role: str,
        name: str,
        latency_ms: int,
    ) -> None:
        self._emit(
            "selection.made",
            {
                "question_id": question["question_id"],
                "part": state["part"],
                "action": action,
                "proposed_block_id": proposed[0],
                "proposed_confidence": proposed[1],
                "selected_block_id": selected,
                "source": source,
                "actor_role": role,
                "actor_name": name,
                "display_id": display_id,
                "latency_ms": latency_ms,
            },
        )

    def ack(self, display_id: int) -> None:
        """The iPad's render ack: only the first per display, and only for the block on the iPad now."""
        with self._lock:
            shown = self._shown
            if (
                self.status == "ended"
                or not shown
                or shown["display_id"] != display_id
                or display_id in self._acked
            ):
                return
            self._acked.add(display_id)
            value = (self._clock.monotonic() - self._display_sent_at[display_id]) * 1000
            self._emit_latency("exec_render_ms", value, shown["question_id"], shown["part"], display_id)

    # ------------------------------------------------------------------ display and tracker state

    def _awaiting(self) -> tuple[str, int] | None:
        """Gate exec queue: the earliest open part, in detection order, whose status is `proposed`."""
        if self.cfg.gate != "exec" or self.status not in ACTIVE:
            return None
        for question in self._questions:
            for state in question["parts"]:
                if state["status"] == "proposed":
                    return question["question_id"], state["part"]
        return None

    def _base_display(self) -> dict[str, Any]:
        if self._base == "showing" and self._shown:
            return {"status": "showing", **self._shown}
        return {"status": self._base, "display_id": None, "question_id": None, "part": None, "block_id": None}

    def _display(self) -> dict[str, Any]:
        awaiting = self._awaiting()
        if awaiting:
            return {
                "status": "awaiting_confirm",
                "display_id": None,
                "question_id": awaiting[0],
                "part": awaiting[1],
                "block_id": None,
            }
        return self._base_display()

    def _display_order(self, display: dict[str, Any]) -> dict[str, Any]:
        keys = ("status", "display_id", "question_id", "part", "block_id")
        return {k: display[k] for k in keys}

    def _send_display(self, display: dict[str, Any]) -> None:
        self._sent_display = self._display_order(display)
        self._emit("session.state", self._state_data(self._sent_display))

    def _emit_state(self) -> None:
        self._send_display(self._display())

    def _emit_state_if_changed(self) -> None:
        display = self._display_order(self._display())
        if display != self._sent_display:
            self._send_display(display)

    def _state_data(self, display: dict[str, Any]) -> dict[str, Any]:
        return {
            "status": self.status,
            "source": self.cfg.source,
            "script_id": self.cfg.script_id,
            "speed": self.cfg.speed,
            "gate": self.cfg.gate,
            "input": self._input_state,
            "display": dict(display),
        }

    @staticmethod
    def _question_status(question: dict[str, Any]) -> str:
        statuses = [p["status"] for p in question["parts"]]
        if not statuses or any(s in OPEN_PARTS for s in statuses):
            return "open"
        if "displayed" in statuses:
            return "answered"
        if "offline" in statuses:
            return "offline"
        return "cleared"

    def _tracker(self) -> dict[str, Any]:
        return {
            "questions": [
                {
                    "question_id": q["question_id"],
                    "text": q["text"],
                    "follow_up_of": q["follow_up_of"],
                    "status": self._question_status(q),
                    "parts": [
                        {
                            "part": p["part"],
                            "status": p["status"],
                            "proposed_block_id": p["proposed_block_id"],
                            "selected_block_id": p["selected_block_id"],
                        }
                        for p in q["parts"]
                    ],
                }
                for q in self._questions
                if q["parts"]
            ]
        }

    def tracker(self) -> dict[str, Any]:
        """`GET /tracker`: the `tracker.updated` data now."""
        with self._lock:
            return self._tracker()

    def _emit_tracker(self) -> None:
        self._emit("tracker.updated", self._tracker())

    def _emit_latency(
        self,
        stage: str,
        value_ms: float,
        question_id: str | None = None,
        part: int | None = None,
        display_id: int | None = None,
    ) -> None:
        self._emit(
            "latency.sample",
            {
                "stage": stage,
                "value_ms": max(0, round(value_ms)),
                "question_id": question_id,
                "part": part,
                "display_id": display_id,
            },
        )

    def question(self, question_id: str) -> dict[str, Any] | None:
        with self._lock:
            question = self._by_id.get(question_id)
            if question is None:
                return None
            return copy.deepcopy({k: v for k, v in question.items() if k != "detected_mono"})

    # ------------------------------------------------------------------ fan-out, projection, persistence

    def _now(self) -> str:
        return iso_ms(self._clock.now())

    def _project(self, event_type: str, data: dict[str, Any]) -> tuple[str, dict[str, Any]] | None:
        """The fixed Executive projection of one `ir` event (`live_allowlist.json` `exec_projection`)."""
        if event_type == "session.state":
            projected = copy.deepcopy(data)
            if projected["display"]["status"] == "offline":
                projected["display"]["status"] = "cleared"
            return "session.state", projected
        if event_type == "exec.display":
            return "exec.display", dict(data)
        if event_type == "reminder.shown":
            event = next(e for e in self._triggered if e["reminder_event_id"] == data["reminder_event_id"])
            card = {k: event[k] for k in EXEC_REMINDER_KEYS}
            if contains_internal(card):
                log.warning("reminder withheld from executive: internal-only text")
                return None
            return "reminder.triggered", card
        return None

    def _frame(self, stream: str, event_type: str, data: dict[str, Any], ts: str) -> dict[str, Any]:
        return {"type": event_type, "session_id": self.id, "seq": self._seq[stream], "ts": ts, "data": data}

    def _emit(self, event_type: str, data: dict[str, Any]) -> None:
        ts = self._now()
        self._seq["ir"] += 1
        ir_frame = self._frame("ir", event_type, data, ts)
        projection = self._project(event_type, data)
        exec_frame = None
        if projection is not None:
            self._seq["exec"] += 1
            exec_frame = self._frame("exec", projection[0], projection[1], ts)
        self._write(
            "live_event",
            self.store.add_live_event,
            {
                "session_id": self.id,
                "seq": ir_frame["seq"],
                "exec_seq": exec_frame["seq"] if exec_frame else None,
                "ts": ts,
                "type": event_type,
                "data": data,
            },
        )
        self._fan_out("ir", ir_frame)
        if exec_frame is not None:
            self._fan_out("exec", exec_frame)

    def _fan_out(self, stream: str, frame: dict[str, Any]) -> None:
        for fn in list(self._subscribers):
            try:
                fn(stream, frame)
            except Exception as exc:  # noqa: BLE001 - one viewer never stops the others.
                log.warning("live fan-out failed: stream=%s error=%s", stream, type(exc).__name__)

    def _write(self, table: str, fn: Callable[[dict[str, Any]], None], record: dict[str, Any]) -> None:
        """#59: a failed live write is counted and logged by table and error type only; the call goes on."""
        try:
            fn(record)
        except Exception as exc:  # noqa: BLE001
            self._write_failed(table, exc)

    def _update_row(self, fields: dict[str, Any]) -> None:
        try:
            self.store.update_live_session(self.id, fields)
        except Exception as exc:  # noqa: BLE001
            self._write_failed("live_session", exc)

    def _write_failed(self, table: str, exc: Exception) -> None:
        self.write_failures[table] += 1
        log.warning(
            "live write failed: table=%s error=%s failures=%d",
            table,
            type(exc).__name__,
            self.write_failures[table],
        )

    # ------------------------------------------------------------------ connect snapshots and heartbeats

    def snapshot(self, stream: str, viewers: list[dict[str, Any]] | None = None) -> list[dict[str, Any]]:
        """What a client needs to redraw on (re)connect; every frame repeats the stream's current `seq` and
        none is stored."""
        with self._lock:
            ts = self._now()
            ended = self.status == "ended"
            display = self._display_order(self._display())
            shown = None if ended or not self._shown else dict(self._shown)
            if stream == "exec":
                frames = [self._frame("exec", *self._project("session.state", self._state_data(display)), ts)]
                if shown:
                    frames.append(self._frame("exec", "exec.display", shown, ts))
                if not ended:
                    for reid in self._cards:
                        card = self._project("reminder.shown", {"reminder_event_id": reid})
                        if card is not None:
                            frames.append(self._frame("exec", *card, ts))
                return frames
            frames = [
                self._frame("ir", "session.state", self._state_data(display), ts),
                self._frame("ir", "viewers.updated", {"viewers": copy.deepcopy(viewers or [])}, ts),
                self._frame("ir", "tracker.updated", self._tracker(), ts),
            ]
            if shown:
                frames.append(self._frame("ir", "exec.display", shown, ts))
            for question in self._questions:
                if not question["parts"] or not self._selectable(question):
                    continue
                for state in question["parts"]:
                    if state["result"] is not None:
                        frames.append(
                            self._frame(
                                "ir",
                                "candidates.updated",
                                {
                                    "question_id": question["question_id"],
                                    "part": state["part"],
                                    "retriever": state["retriever"],
                                    "result": copy.deepcopy(state["result"]),
                                },
                                ts,
                            )
                        )
            for event in self._triggered:
                frames.append(self._frame("ir", "reminder.triggered", copy.deepcopy(event), ts))
            return frames

    def heartbeat(self, stream: str) -> dict[str, Any]:
        with self._lock:
            return self._frame(stream, "heartbeat", {}, self._now())
