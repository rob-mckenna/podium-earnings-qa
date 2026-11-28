"""M6 latency option J: the split and pick start at the last analyst final, during the end-of-question wait.

Nothing is published before the question closes; speech that arrives before the close discards the early run
and the close reruns on the full text; `candidates_emit_ms` is measured from the close; abstain is unchanged.
"""

from __future__ import annotations

import logging
import threading
import types
from typing import Any

import pytest

from app.live.session import LiveError
from app.retrieval.core import RetrievalCore
from tests.live_fakes import IR_OID, FakeRetrieve, Speaker, assert_gap_free, ingested, new_session

PUBLISHED = {"question.detected", "candidates.updated", "exec.display", "tracker.updated"}


def inline(job):
    """Runs the early work to completion at the final (deterministic)."""
    job()


class Threads:
    """Runs the early work on real threads, as the app does, and keeps them for joining."""

    def __init__(self) -> None:
        self.threads: list[threading.Thread] = []

    def __call__(self, job) -> None:
        thread = threading.Thread(target=job, daemon=True)
        self.threads.append(thread)
        thread.start()

    def join(self) -> None:
        for thread in self.threads:
            thread.join(5)
            assert not thread.is_alive()


def published(collector, mark: int = 0) -> list[str]:
    return [f["type"] for f in collector.since(mark, "ir") if f["type"] in PUBLISHED] + [
        f["data"]["stage"]
        for f in collector.since(mark, "ir")
        if f["type"] == "latency.sample" and f["data"]["stage"] == "candidates_emit_ms"
    ]


def candidates(collector) -> list[dict[str, Any]]:
    return [f["data"] for f in collector.stream("ir") if f["type"] == "candidates.updated"]


def latency(collector, stage: str) -> dict[int, int]:
    return {
        f["data"]["part"] if f["data"]["part"] is not None else -1: f["data"]["value_ms"]
        for f in collector.stream("ir")
        if f["type"] == "latency.sample" and f["data"]["stage"] == stage
    }


def test_early_work_starts_at_the_final_and_nothing_is_published_before_the_close():
    retrieve = FakeRetrieve([("FQ-001", 0.9)])
    session, collector, clock, store = new_session(retrieve=retrieve, speculate=inline)
    session.start()
    speaker = Speaker(session, clock)
    mark = collector.mark()
    speaker.say("What is the EPS range?")
    assert [c["mode"] for c in retrieve.calls] == ["live"]
    assert retrieve.calls[0]["session_id"] == session.id
    clock.advance(0.69)
    assert session.answer_due() == []
    assert published(collector, mark) == []
    assert not [e for e in store.list_live_events(session.id) if e["type"] in PUBLISHED]
    clock.advance(0.01)
    assert session.answer_due() == ["Q-1"]
    assert len(retrieve.calls) == 1  # the early run is used, not repeated
    types_ = collector.types("ir")
    assert types_.index("question.detected") < types_.index("candidates.updated")
    assert session.question("Q-1")["parts"][0]["status"] == "proposed"
    # Guardrail 2: the Executive sees nothing until a human confirms.
    assert "exec.display" not in collector.types("exec")
    session.select("IR", IR_OID, "IR Demo", "Q-1", 0, None, "confirm")
    assert "exec.display" in collector.types("exec")
    assert_gap_free(collector.stream("ir"))


def test_late_speech_discards_the_early_result_and_reruns_on_the_full_text():
    retrieve = FakeRetrieve([("FQ-001", 0.9)], [("FQ-002", 0.8)])
    session, collector, clock, _ = new_session(retrieve=retrieve, speculate=inline)
    session.start()
    speaker = Speaker(session, clock)
    speaker.say("What is the EPS range?")
    clock.advance(0.3)
    speaker.say("And what about revenue?")
    assert published(collector) == []
    assert speaker.pause() == ["Q-1"]
    assert [c["question"] for c in retrieve.calls] == [
        "What is the EPS range?",
        "What is the EPS range? And what about revenue?",
    ]
    (only,) = candidates(collector)
    assert only["result"]["match"]["block_id"] == "FQ-002"
    assert "FQ-001" not in str(collector.frames)


def test_speech_arriving_while_the_early_work_runs_cancels_it():
    retrieve = FakeRetrieve([("FQ-001", 0.9), ("FQ-001-P1", 0.9)], [("FQ-002", 0.8)])
    threads = Threads()
    release = threading.Event()
    reached: list[int] = []

    def before_part(i):
        if len(retrieve.calls) == 1:
            reached.append(i)
            release.wait(5)

    retrieve.before_part = before_part
    session, collector, clock, _ = new_session(retrieve=retrieve, speculate=threads)
    session.start()
    speaker = Speaker(session, clock)
    speaker.say("What gets you to the top end, and how much lands in the first half?")
    while not reached:
        threading.Event().wait(0.01)
    speaker.say("And what about revenue?")
    release.set()
    threads.join()
    assert reached == [0]  # the first run stopped at its next step; part 1 was never retrieved
    assert speaker.pause() == ["Q-1"]
    (only,) = candidates(collector)
    assert only["result"]["match"]["block_id"] == "FQ-002"
    assert len(retrieve.calls) == 2


def test_a_follow_up_change_before_the_close_reruns_with_the_new_context():
    adapters, settings = ingested()
    retrieve = FakeRetrieve([("FQ-001-P1", 0.9)], [("FQ-001-P2", 0.8)], [("FQ-002", 0.8)])
    session, collector, clock, _ = new_session(
        retrieve=retrieve, store=adapters.store, settings=settings, speculate=inline
    )
    session.start()
    speaker = Speaker(session, clock)
    speaker.ask("What gets you to the top end?", "AN-1")
    speaker.say("And how much lands in the first half?", speaker_id="AN-1")
    assert retrieve.calls[1]["context_block_id"] == "FQ-001"  # the early run saw a follow-up
    session.set_turn("analyst", follow_up=False, role="IR")  # IR: a new question, not a follow-up
    assert speaker.pause() == ["Q-2"]
    assert retrieve.calls[2]["context_block_id"] is None
    question = session.question("Q-2")
    assert question["follow_up_of"] is None
    assert question["parts"][0]["proposed_block_id"] == "FQ-002"


def test_candidates_emit_is_measured_from_the_question_close(monkeypatch):
    retrieve = FakeRetrieve([("FQ-001-P1", 0.9), ("FQ-001-P2", 0.8)])
    threads = Threads()
    session, collector, clock, _ = new_session(retrieve=retrieve, speculate=threads)
    # Wall time follows the virtual clock, so the samples are exact.
    monkeypatch.setattr("app.live.session.time", types.SimpleNamespace(perf_counter=clock.monotonic))
    detected = threading.Event()
    collector_call = collector.__call__

    def watch(stream, frame):
        collector_call(stream, frame)
        if frame["type"] == "question.detected":
            detected.set()

    session.unsubscribe(collector)
    session.subscribe(watch)

    def before_part(i):
        if i == 0:
            clock.advance(0.5)  # part 0 finishes inside the 0.7 s wait
        else:
            detected.wait(5)  # part 1 is still running at the close
            clock.advance(0.4)

    retrieve.before_part = before_part
    session.start()
    speaker = Speaker(session, clock)
    speaker.say("What gets you to the top end, and how much lands in the first half?")
    while not retrieve.calls or clock.monotonic() < 2.5:
        threading.Event().wait(0.01)
    clock.advance(0.2)  # the close: 0.7 s after the final
    assert session.answer_due() == ["Q-1"]
    threads.join()
    assert latency(collector, "question_end_ms") == {-1: 700}
    assert latency(collector, "candidates_emit_ms") == {0: 0, 1: 400}
    assert [c["part"] for c in candidates(collector)] == [0, 1]


@pytest.mark.parametrize("fail", [False, True])
def test_the_abstain_path_still_works_with_an_early_start(fail, caplog):
    retrieve = FakeRetrieve([None])
    if fail:
        retrieve.fail = RuntimeError("search failed for: the secret EPS range")
    session, collector, clock, _ = new_session(retrieve=retrieve, speculate=inline)
    session.start()
    speaker = Speaker(session, clock)
    speaker.say("What is the secret EPS range in Europe?")
    assert published(collector) == []
    with caplog.at_level(logging.DEBUG):
        assert speaker.pause() == ["Q-1"]
    (only,) = candidates(collector)
    assert only["result"]["abstained"] is True and only["result"]["match"] is None
    assert session.question("Q-1")["parts"][0]["status"] == "abstained"
    with pytest.raises(LiveError) as exc:
        session.select("IR", IR_OID, "IR Demo", "Q-1", 0, None, "confirm")
    assert exc.value.detail == "nothing_to_confirm"
    assert "exec.display" not in collector.types("exec")
    assert len(retrieve.calls) == 1
    if fail:
        assert "RuntimeError" in caplog.text
    assert "secret" not in caplog.text


def test_a_session_ended_before_the_close_publishes_nothing():
    retrieve = FakeRetrieve([("FQ-001", 0.9)])
    session, collector, clock, _ = new_session(retrieve=retrieve, speculate=inline)
    session.start()
    speaker = Speaker(session, clock)
    speaker.say("What is the EPS range?")
    session.stop()
    assert speaker.pause() == []
    assert published(collector) == []


def test_speech_without_a_question_starts_no_early_work():
    retrieve = FakeRetrieve()
    session, _, clock, _ = new_session(retrieve=retrieve, speculate=inline)
    session.start()
    speaker = Speaker(session, clock)
    speaker.say("Sorry - go ahead.")
    speaker.say("What is the EPS range?", role="operator", speaker_id=None)
    assert speaker.pause() == []
    assert retrieve.calls == []


def test_only_the_used_run_writes_match_log_rows():
    """Lead (option J): `match_log` is deferred to the run that is used; a discarded run writes nothing."""
    adapters, settings = ingested()
    session, _, clock, store = new_session(
        retrieve=RetrievalCore(adapters, settings).ask,
        store=adapters.store,
        settings=settings,
        speculate=inline,
    )
    session.start()
    speaker = Speaker(session, clock)
    speaker.say("What is the EPS range?")
    assert [r for r in store.match_log if r["session_id"] == session.id] == []
    speaker.say("And what drives the top end of revenue guidance?")
    assert [r for r in store.match_log if r["session_id"] == session.id] == []
    assert speaker.pause() == ["Q-1"]
    rows = [r for r in store.match_log if r["session_id"] == session.id]
    assert rows and {r["mode"] for r in rows} == {"live"}
    assert {r["question"] for r in rows} == {
        "What is the EPS range? And what drives the top end of revenue guidance?"
    }
    assert sorted(r["sub_index"] for r in rows) == list(range(len(session.question("Q-1")["parts"])))
