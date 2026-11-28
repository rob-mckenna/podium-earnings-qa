"""Shared helpers for the M6 S2 live tests: a scripted retriever, a frame collector, contract checks."""

from __future__ import annotations

import json
from collections.abc import Callable, Sequence
from functools import lru_cache
from typing import Any

from app.adapters.factory import build_adapters
from app.adapters.mock_store_speech import InMemoryStore
from app.ingest.pipeline import ingest_collateral
from app.live.clock import VirtualClock
from app.live.session import LiveSession, SessionConfig
from app.retrieval.core import AskResult, PartResult
from tests.conftest import DATA_DIR, make_settings
from tests.test_live_contract import ALLOWLIST, _assert_exec_shape, _project, errors


@lru_cache(maxsize=1)
def ingested():
    """Mock adapters with the approved collateral ingested once per test run (blocks for /select checks)."""
    settings = make_settings()
    adapters = build_adapters(settings)
    ingest_collateral(
        (DATA_DIR / "focus_questions.pdf").read_bytes(), "focus_questions.pdf", adapters, settings
    )
    return adapters, settings


IR_OID = "oid-ir-demo-0001"
EXEC_OID = "oid-exec-demo-0002"


def match(block_id: str, confidence: float = 0.9, kind: str = "focus_question") -> dict[str, Any]:
    return {
        "block_id": block_id,
        "kind": kind,
        "topic": "Topic",
        "speaker": "Morgan Lee (CFO)",
        "question": None,
        "approved_answer": [f"Approved answer for {block_id}."],
        "if_pressed": [],
        "pages": [9],
        "regions": [{"page": 9, "polygon": [0.1, 0.1, 1.0, 0.1, 1.0, 1.0, 0.1, 1.0]}],
        "placemat_ref": None,
        "confidence": confidence,
    }


class FakeRetrieve:
    """Stands in for RetrievalCore.ask: each call pops the next plan, a list of parts given as
    (block_id, confidence), or None for an abstained part. Records every call's arguments. Like the core it
    streams the part texts to `on_split` and each part to `on_part`; `before_part(i)` runs before part i."""

    def __init__(self, *plans: Sequence[tuple[str, float] | None]) -> None:
        self.plans = list(plans)
        self.calls: list[dict[str, Any]] = []
        self.fail: Exception | None = None
        self.before_part: Callable[[int], None] | None = None

    def __call__(
        self,
        question: str,
        context_block_id: str | None = None,
        retriever: str | None = None,
        *,
        mode: str = "ask",
        session_id: str | None = None,
        on_split: Callable[[list[str]], None] | None = None,
        on_part: Callable[[int, PartResult], None] | None = None,
    ) -> AskResult:
        self.calls.append(
            {
                "question": question,
                "context_block_id": context_block_id,
                "retriever": retriever,
                "mode": mode,
                "session_id": session_id,
            }
        )
        if self.fail is not None:
            raise self.fail
        plan = self.plans.pop(0) if self.plans else [None]
        texts = [f"{question} (part {i})" for i in range(len(plan))]
        if on_split is not None:
            on_split(list(texts))
        parts = []
        for i, (text, item) in enumerate(zip(texts, plan, strict=True)):
            if self.before_part is not None:
                self.before_part(i)
            if item is None:
                part = PartResult(text=text, timings={"total_ms": 5})
            else:
                block_id, confidence = item
                kind = "if_pressed" if "-P" in block_id else "focus_question"
                part = PartResult(
                    text=text,
                    abstained=False,
                    match=match(block_id, confidence, kind),
                    timings={"total_ms": 5},
                )
            parts.append(part)
            if on_part is not None:
                on_part(i, part)
        return AskResult(question=question, retriever=retriever or "search", parts=parts)


class Collector:
    def __init__(self) -> None:
        self.frames: list[tuple[str, dict[str, Any]]] = []

    def __call__(self, stream: str, frame: dict[str, Any]) -> None:
        self.frames.append((stream, json.loads(json.dumps(frame))))

    def stream(self, name: str) -> list[dict[str, Any]]:
        return [f for s, f in self.frames if s == name]

    def types(self, name: str) -> list[str]:
        return [f["type"] for f in self.stream(name)]

    def mark(self) -> int:
        return len(self.frames)

    def since(self, mark: int, name: str) -> list[dict[str, Any]]:
        return [f for s, f in self.frames[mark:] if s == name]


def new_session(
    gate: str = "ir",
    retrieve: Callable[..., Any] | None = None,
    store: Any = None,
    settings: Any = None,
    script_id: str | None = "SIM-A",
    speed: int = 1,
    clock: VirtualClock | None = None,
    speculate: Callable[[Callable[[], None]], None] | None = None,
) -> tuple[LiveSession, Collector, VirtualClock, Any]:
    """`speculate` is the early-start spawner (option J); None (the default here) closes questions as
    before, so the unit cases stay single-threaded. The app and the eval harness use the threaded default."""
    clock = clock or VirtualClock()
    store = store if store is not None else InMemoryStore()
    session = LiveSession.create(
        SessionConfig(source="script", script_id=script_id, speed=speed, gate=gate, retriever="search"),
        store=store,
        retrieve=retrieve or FakeRetrieve(),
        settings=settings or make_settings(),
        clock=clock,
        created_by_oid=IR_OID,
        created_by_role="IR",
        speculate=speculate,
    )
    collector = Collector()
    session.subscribe(collector)
    return session, collector, clock, store


class Speaker:
    """Feeds transcript finals into a session with increasing segment IDs and a 0.7 s+ pause to close."""

    def __init__(self, session: LiveSession, clock: VirtualClock) -> None:
        self.session, self.clock, self.n, self.t = session, clock, 0, 0.0

    def say(self, text: str, role: str = "analyst", speaker_id: str | None = "AN-1", markers=()) -> str:
        self.n += 1
        segment_id = f"S-{self.n}"
        start = self.t
        self.t += 2.0
        self.clock.advance(2.0)
        self.session.transcript_final(segment_id, role, speaker_id, text, start, self.t, list(markers))
        return segment_id

    def pause(self, seconds: float = 0.8) -> list[str]:
        self.t += seconds
        self.clock.advance(seconds)
        return self.session.answer_due()

    def ask(self, text: str = "What is the EPS range?", speaker_id: str = "AN-1") -> str:
        self.say(text, "analyst", speaker_id)
        (question_id,) = self.pause()
        return question_id


def assert_ir_frame(frame: dict[str, Any]) -> None:
    assert errors(frame, "envelope.json") == [], frame
    name = f"event.{frame['type']}.json"
    doc = json.loads(json.dumps(frame))
    assert errors(doc, name) == [], frame
    if frame["type"] in {"session.state", "reminder.triggered"}:
        assert errors(frame["data"], name, "/$defs/data") == [], frame


def assert_exec_frame(frame: dict[str, Any]) -> None:
    assert frame["type"] in {"session.state", "exec.display", "reminder.triggered", "heartbeat"}, frame
    assert errors(frame, "envelope.json") == [], frame
    if frame["type"] != "heartbeat":
        _assert_exec_shape(frame)


def assert_gap_free(frames: list[dict[str, Any]]) -> None:
    seqs = [f["seq"] for f in frames]
    assert seqs == list(range(seqs[0], seqs[0] + len(seqs))), seqs


def projected(ir: list[dict[str, Any]]) -> list[dict[str, Any]]:
    triggered = {e["data"]["reminder_event_id"]: e["data"] for e in ir if e["type"] == "reminder.triggered"}
    return [p for e in ir if (p := _project(e, triggered))]


__all__ = ["ALLOWLIST", "projected"]
