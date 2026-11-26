"""`question.closed` (§7, Rob 2026-11-26): an IR-only, timing-only event at the question close.

Security's conditions on PR #113: emitted through `_emit` with no Executive projection (no exec frame, a null
`exec_seq`), none for speech that is not a question, never in either connect snapshot, and its span and log
fields hold only the question ID and timings, never transcript text.
"""

from __future__ import annotations

import asyncio
import json
import logging
from typing import Any

import pytest
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

from app.live import session as live_session
from app.live.clock import iso_ms
from app.live.runner import run_script
from app.live.script import load_script
from app.live.session import LiveError
from app.retrieval.core import RetrievalCore
from tests.live_fakes import (
    IR_OID,
    FakeRetrieve,
    Speaker,
    assert_gap_free,
    assert_ir_frame,
    ingested,
    new_session,
    projected,
)
from tests.test_live_contract import ALLOWLIST

QUESTION = "What gets you to the top end of the secret range, and how much lands in the first half?"


def started(retrieve: Any = None, **kw: Any):
    session, collector, clock, store = new_session(retrieve=retrieve or FakeRetrieve([("FQ-001", 0.9)]), **kw)
    session.start()
    return session, collector, clock, store, Speaker(session, clock)


def of_type(frames: list[dict[str, Any]], type_: str) -> list[dict[str, Any]]:
    return [f for f in frames if f["type"] == type_]


def inline(job):
    job()


def test_order_is_last_final_then_closed_then_detected_then_parts_in_order():
    retrieve = FakeRetrieve([("FQ-001-P1", 0.9), ("FQ-001-P2", 0.8)])
    session, collector, clock, _, speaker = started(retrieve)
    speaker.say(QUESTION)
    assert speaker.pause() == ["Q-1"]
    ir = collector.stream("ir")
    kinds = [(f["type"], f["data"].get("question_id"), f["data"].get("part")) for f in ir]
    last_final = max(i for i, f in enumerate(ir) if f["type"] == "transcript.final")
    closed = kinds.index(("question.closed", "Q-1", None))
    detected = kinds.index(("question.detected", "Q-1", None))
    parts = [kinds.index(("candidates.updated", "Q-1", n)) for n in (0, 1)]
    assert last_final < closed < detected < parts[0] < parts[1]
    assert len(of_type(ir, "question.closed")) == 1
    assert_gap_free(ir)


@pytest.mark.parametrize("speculate", [None, inline], ids=["close", "early-start"])
def test_payload_is_the_question_id_only_and_ts_is_the_close_time(speculate):
    session, collector, clock, store, speaker = started(speculate=speculate)
    speaker.say(QUESTION)
    clock.advance(0.8)
    close_ts = iso_ms(clock.now())
    assert session.answer_due() == ["Q-1"]
    (frame,) = of_type(collector.stream("ir"), "question.closed")
    assert_ir_frame(frame)
    assert frame["data"] == {"question_id": "Q-1"}
    assert frame["ts"] == close_ts
    (row,) = [r for r in store.list_live_events(session.id) if r["type"] == "question.closed"]
    assert (row["seq"], row["ts"], row["data"]) == (frame["seq"], close_ts, {"question_id": "Q-1"})


def test_it_is_ir_only_no_exec_frame_and_a_null_exec_seq():
    assert ALLOWLIST["event_types"]["question.closed"] == {"ir": "always", "exec": "never"}
    assert "question.closed" not in ALLOWLIST["exec_projection"]["events"]
    session, collector, clock, store, speaker = started()
    exec_before = len(collector.stream("exec"))
    speaker.ask(QUESTION)
    ex = collector.stream("exec")
    assert len(ex) == exec_before, "nothing reaches the Executive before a human confirm"
    assert not of_type(ex, "question.closed")
    assert "Q-1" not in json.dumps(ex)
    (row,) = [r for r in store.list_live_events(session.id) if r["type"] == "question.closed"]
    assert row["exec_seq"] is None
    assert projected(collector.stream("ir")) == [{"type": f["type"], "data": f["data"]} for f in ex]


def test_speech_that_is_not_a_question_closes_nothing():
    session, collector, clock, _, speaker = started()
    speaker.say("Thanks, that is helpful.")
    assert speaker.pause() == []
    speaker.say("Good afternoon everyone.", role="executive", speaker_id="EX-1")
    assert speaker.pause() == []
    assert not of_type(collector.stream("ir"), "question.closed")


def test_neither_snapshot_repeats_it_and_select_stays_unknown_until_detected():
    seen: dict[str, Any] = {}
    fake = FakeRetrieve([("FQ-001", 0.9)])

    def retrieve(*args: Any, **kw: Any):
        # Between the close and the split: the ID is reserved but not published.
        seen["ir"], seen["exec"] = session.snapshot("ir"), session.snapshot("exec")
        with pytest.raises(LiveError) as info:
            session.select("IR", IR_OID, "IR Demo", "Q-1", 0, None, "confirm")
        seen["select"] = (info.value.status, info.value.detail)
        seen["types"] = collector.types("ir")
        return fake(*args, **kw)

    session, collector, clock, _, speaker = started(retrieve)
    speaker.ask(QUESTION)
    assert "question.closed" in seen["types"] and "question.detected" not in seen["types"]
    assert seen["select"] == (409, "unknown_question")
    for stream in ("ir", "exec"):
        assert "question.closed" not in {f["type"] for f in seen[stream]}
        assert "question.closed" not in {f["type"] for f in session.snapshot(stream)}
    assert "Q-1" not in json.dumps(seen["exec"]) and "Q-1" not in json.dumps(seen["ir"])


def test_a_session_ended_before_the_split_sends_nothing_more_for_it():
    session, collector, clock, _, speaker = started()
    fake = session._retrieve

    def retrieve(*args: Any, **kw: Any):
        session.stop()
        return fake(*args, **kw)

    session._retrieve = retrieve
    speaker.say(QUESTION)
    speaker.pause()
    types_ = collector.types("ir")
    closed = types_.index("question.closed")
    assert "question.detected" not in types_ and "candidates.updated" not in types_
    assert collector.stream("ir")[-1]["data"]["status"] == "ended"
    assert closed < len(types_) - 1


def test_a_failed_lookup_still_follows_the_close_with_detected_and_an_abstain():
    retrieve = FakeRetrieve()
    retrieve.fail = RuntimeError("boom")
    session, collector, clock, _, speaker = started(retrieve)
    speaker.ask(QUESTION)
    types_ = collector.types("ir")
    assert (
        types_.index("question.closed")
        < types_.index("question.detected")
        < types_.index("candidates.updated")
    )


def test_span_and_logs_hold_only_the_question_id_and_timings(monkeypatch, caplog):
    exporter = InMemorySpanExporter()
    provider = TracerProvider()
    provider.add_span_processor(SimpleSpanProcessor(exporter))
    monkeypatch.setattr(live_session, "_tracer", provider.get_tracer("test"))
    session, collector, clock, _, speaker = started()
    with caplog.at_level(logging.DEBUG):
        speaker.ask(QUESTION)
    (span,) = [s for s in exporter.get_finished_spans() if s.name == "live.question_closed"]
    attrs = dict(span.attributes)
    assert set(attrs) == {"podium.question_id", "podium.question_end_ms"}
    assert attrs["podium.question_id"] == "Q-1" and attrs["podium.question_end_ms"] >= 700
    assert "secret" not in json.dumps(attrs) and "secret" not in caplog.text
    assert session.id not in caplog.text and session.id not in json.dumps(attrs)
    (frame,) = of_type(collector.stream("ir"), "question.closed")
    assert (
        "secret" not in json.dumps(frame)
        and "AN-1" not in json.dumps(frame)
        and "S-1" not in json.dumps(frame)
    )


def test_sim_a_replay_closes_every_detected_question_once_after_its_last_final():
    adapters, settings = ingested()
    session, collector, clock, _ = new_session(
        retrieve=RetrievalCore(adapters, settings).ask, store=adapters.store, settings=settings
    )
    session.start()
    asyncio.run(run_script(session, load_script(settings.data_path, "SIM-A"), clock))
    ir = collector.stream("ir")
    closed = [f["data"]["question_id"] for f in of_type(ir, "question.closed")]
    detected = of_type(ir, "question.detected")
    assert closed == [d["data"]["question_id"] for d in detected] and closed
    seq = {
        (f["type"], f["data"].get("question_id")): f["seq"] for f in ir if f["type"].startswith("question.")
    }
    finals = {f["data"]["segment_id"]: f["seq"] for f in of_type(ir, "transcript.final")}
    for d in detected:
        qid = d["data"]["question_id"]
        assert max(finals[s] for s in d["data"]["segment_ids"]) < seq[("question.closed", qid)]
        assert seq[("question.closed", qid)] < seq[("question.detected", qid)]
    for frame in of_type(ir, "question.closed"):
        assert_ir_frame(frame)
    assert not of_type(collector.stream("exec"), "question.closed")
