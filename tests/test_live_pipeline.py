"""M6 S2: the live pipeline, from transcript input to the IR and Executive streams (SQUAD_BOOTSTRAP §3.7, §7).

Scripted replays of SIM-A and SIM-B run on a virtual clock against the mock retrieval core, so every frame,
`seq` and `ts` is deterministic. Unit cases drive the session directly with a scripted retriever.
"""

from __future__ import annotations

import asyncio
import json
import logging
from datetime import datetime
from typing import Any

import pytest

from app.live.runner import run_script
from app.live.script import load_script, script_inputs
from app.live.session import load_reminders
from app.retrieval.core import RetrievalCore
from tests.conftest import DATA_DIR, make_settings
from tests.live_fakes import (
    IR_OID,
    FakeRetrieve,
    Speaker,
    assert_exec_frame,
    assert_gap_free,
    assert_ir_frame,
    ingested,
    new_session,
    projected,
)

SCRIPT = json.loads((DATA_DIR / "live_simulation_script.json").read_text(encoding="utf-8"))
SEGMENTS = {s["id"]: {g["seq"]: g for g in s["segments"]} for s in SCRIPT["sessions"]}


@pytest.fixture(scope="module")
def live_adapters():
    return ingested()


def replay(live_adapters, script_id: str, speed: int = 1, gate: str = "ir"):
    adapters, settings = live_adapters
    core = RetrievalCore(adapters, settings)
    session, collector, clock, store = new_session(
        gate=gate,
        retrieve=core.ask,
        store=adapters.store,
        settings=settings,
        script_id=script_id,
        speed=speed,
    )
    session.start()
    asyncio.run(run_script(session, load_script(settings.data_path, script_id), clock))
    return session, collector, store


@pytest.fixture(scope="module")
def sim_a(live_adapters):
    return replay(live_adapters, "SIM-A")


@pytest.fixture(scope="module")
def sim_b(live_adapters):
    return replay(live_adapters, "SIM-B")


def detected(collector) -> list[dict[str, Any]]:
    return [f["data"] for f in collector.stream("ir") if f["type"] == "question.detected"]


def candidates(collector) -> dict[tuple[str, int], dict[str, Any]]:
    return {
        (f["data"]["question_id"], f["data"]["part"]): f["data"]["result"]
        for f in collector.stream("ir")
        if f["type"] == "candidates.updated"
    }


def expected_questions(script_id: str) -> list[tuple[int, dict[str, Any]]]:
    return [
        (seq, g["expected"])
        for seq, g in SEGMENTS[script_id].items()
        if (g.get("expected") or {}).get("is_question")
    ]


# --------------------------------------------------------------------------- scripted source


def test_script_inputs_follow_the_timing_offsets_and_scale_with_speed():
    settings = make_settings()
    script = load_script(settings.data_path, "SIM-A")
    x1, x2 = script_inputs(script, 1), script_inputs(script, 2)
    finals1 = [i for i in x1 if i.kind == "final"]
    finals2 = [i for i in x2 if i.kind == "final"]
    assert [i.segment_id for i in finals1] == [f"S-{g['seq']}" for g in script["segments"]]
    for a, b, g in zip(finals1, finals2, script["segments"], strict=True):
        assert a.at == pytest.approx(g["t_end_s"]) and b.at == pytest.approx(g["t_end_s"] / 2)
        assert (a.t_start, a.t_end, a.text) == (g["t_start_s"], g["t_end_s"], g["text"])
    assert [i.at for i in x1] == sorted(i.at for i in x1)
    partials = [i for i in x1 if i.kind == "partial" and i.segment_id == "S-4"]
    assert partials and all(p.text and finals1[3].text.startswith(p.text) for p in partials)
    assert [len(p.text) for p in partials] == sorted(len(p.text) for p in partials), "partials are cumulative"


def test_unknown_script_is_rejected():
    with pytest.raises(KeyError):
        load_script(make_settings().data_path, "SIM-Z")


# --------------------------------------------------------------------------- SIM-A / SIM-B replays


def test_sim_a_detects_exactly_the_analyst_questions(sim_a):
    session, collector, _ = sim_a
    questions = detected(collector)
    expected = expected_questions("SIM-A")
    assert [q["question_id"] for q in questions] == [f"Q-{i}" for i in range(1, len(expected) + 1)]
    assert [q["segment_ids"] for q in questions] == [[f"S-{seq}"] for seq, _ in expected]
    assert [q["speaker_id"] for q in questions] == [
        SEGMENTS["SIM-A"][seq]["speaker_id"] for seq, _ in expected
    ]
    for q in questions:
        segment = SEGMENTS["SIM-A"][int(q["segment_ids"][0][2:])]
        assert segment["speaker_role"] == "analyst"
        assert q["text"] == segment["text"]
    # "Sorry - go ahead." (crosstalk, no interrogative cue) is not a question.
    assert "S-13" not in {s for q in questions for s in q["segment_ids"]}
    # Taylor Brooks' two-part question reaches retrieval as one question and comes back as two parts.
    q4 = next(q for q in questions if q["segment_ids"] == ["S-11"])
    assert [p["part"] for p in q4["parts"]] == [0, 1]
    # Jamie Rivera's noisy line is still detected as a question.
    assert any(q["segment_ids"] == ["S-19"] for q in questions)
    assert session.status == "stopped"


def test_follow_ups_and_nested_follow_ups_follow_the_analyst_floor(sim_a, sim_b):
    for script_id, (_, collector, _) in ("SIM-A", sim_a), ("SIM-B", sim_b):
        got = {q["question_id"]: q["follow_up_of"] for q in detected(collector)}
        for seq, exp in expected_questions(script_id):
            want = exp["follow_up_of"]
            want = None if want is None else f"Q-{want[1:]}"
            qid = f"Q-{exp['question_id'][1:]}"
            assert got[qid] == want, (script_id, seq, qid)


def test_nested_follow_up_uses_the_parent_of_the_previous_if_pressed_block(sim_a):
    _, collector, _ = sim_a
    questions = {q["question_id"]: q for q in detected(collector)}
    found = candidates(collector)
    proposal = found[("Q-2", 0)]["match"]
    assert proposal and proposal["block_id"] == "FQ-001-P1"
    assert questions["Q-3"]["follow_up_of"] == "Q-2"
    assert questions["Q-3"]["context_block_id"] == "FQ-001"
    assert questions["Q-1"]["context_block_id"] is None


def test_sim_b_deterministic_redirects_and_the_abstain(sim_b):
    _, collector, _ = sim_b
    by_segment = {q["segment_ids"][0]: q["question_id"] for q in detected(collector)}
    found = candidates(collector)
    for seq in (3, 13, 15, 23):
        result = found[(by_segment[f"S-{seq}"], 0)]
        expected = SEGMENTS["SIM-B"][seq]["expected"]["parts"][0]["expected_id"]
        assert result["deterministic"] is True and result["match"]["block_id"] == expected
    europe = found[(by_segment["S-18"], 0)]
    assert europe["abstained"] is True and europe["match"] is None


def test_operator_and_executive_speech_is_never_matched(sim_a, sim_b):
    for _, collector, _ in sim_a, sim_b:
        asked = {s for q in detected(collector) for s in q["segment_ids"]}
        for frame in collector.stream("ir"):
            if frame["type"] == "transcript.final" and frame["data"]["speaker_role"] != "analyst":
                assert frame["data"]["segment_id"] not in asked


def test_operator_cue_opens_the_analyst_turn_before_the_analyst_speaks(sim_a):
    _, collector, _ = sim_a
    ir = collector.stream("ir")
    cue = next(
        k
        for k, f in enumerate(ir)
        if f["type"] == "transcript.final" and "comes from Avery Chen" in f["data"]["text"]
    )
    turn = ir[cue + 1]
    assert turn["type"] == "turn.updated"
    assert turn["data"] == {
        "speaker_role": "analyst",
        "speaker_id": "AN-1",
        "source": "operator_cue",
        "follow_up": False,
    }
    first_analyst = next(
        k
        for k, f in enumerate(ir)
        if f["type"].startswith("transcript.") and f["data"]["speaker_role"] == "analyst"
    )
    assert first_analyst > cue + 1
    executive_turns = [
        f["data"] for f in ir if f["type"] == "turn.updated" and f["data"]["speaker_role"] == "executive"
    ]
    assert executive_turns and all(t["source"] == "script" for t in executive_turns)


def test_every_frame_matches_the_contract_and_each_stream_is_gap_free(sim_a, sim_b):
    for session, collector, _ in sim_a, sim_b:
        ir, ex = collector.stream("ir"), collector.stream("exec")
        for frame in ir:
            assert_ir_frame(frame)
            assert frame["session_id"] == session.id
            datetime.fromisoformat(frame["ts"].replace("Z", "+00:00"))
        for frame in ex:
            assert_exec_frame(frame)
        assert_gap_free(ir)
        assert ir[0]["seq"] == 1
        if ex:
            assert_gap_free(ex)
            assert ex[0]["seq"] == 1


def test_without_a_human_confirm_nothing_but_session_state_reaches_the_executive(sim_a):
    _, collector, _ = sim_a
    assert set(collector.types("exec")) == {"session.state"}
    for frame in collector.stream("exec"):
        assert frame["data"]["display"]["status"] == "none"


def test_exec_stream_is_the_projection_of_the_stored_ir_rows(sim_a):
    session, collector, store = sim_a
    rows = store.list_live_events(session.id)
    ir = collector.stream("ir")
    assert [(r["seq"], r["type"], r["data"]) for r in rows] == [(f["seq"], f["type"], f["data"]) for f in ir]
    assert [p for p in projected(ir)] == [
        {"type": f["type"], "data": f["data"]} for f in collector.stream("exec")
    ]
    exec_rows = [r for r in rows if r["exec_seq"] is not None]
    assert [r["exec_seq"] for r in exec_rows] == [f["seq"] for f in collector.stream("exec")]
    assert {r["type"] for r in exec_rows} <= {"session.state", "exec.display", "reminder.shown"}


def test_partials_are_broadcast_and_stored_at_most_one_per_interval_per_segment(live_adapters):
    session, collector, store = replay(live_adapters, "SIM-B", speed=2)
    partials = [f for f in collector.stream("ir") if f["type"] == "transcript.partial"]
    assert partials, "D8: partials are broadcast and stored"
    stored = [r for r in store.list_live_events(session.id) if r["type"] == "transcript.partial"]
    assert len(stored) == len(partials)
    last: dict[str, datetime] = {}
    for frame in partials:
        ts = datetime.fromisoformat(frame["ts"].replace("Z", "+00:00"))
        sid = frame["data"]["segment_id"]
        if sid in last:
            assert (ts - last[sid]).total_seconds() >= 0.25
        last[sid] = ts


def test_replay_is_deterministic_and_speed_changes_only_timing(live_adapters):
    def shape(collector):
        out = []
        for f in collector.stream("ir"):
            if f["type"] in {"transcript.partial", "latency.sample"}:
                continue
            data = json.loads(json.dumps(f["data"]))
            if f["type"] == "session.state":
                data.pop("speed")
            if f["type"] == "candidates.updated":
                data["result"].pop("timings")
            out.append((f["type"], data))
        return out

    a1 = replay(live_adapters, "SIM-B", speed=1)[1]
    a2 = replay(live_adapters, "SIM-B", speed=1)[1]
    b = replay(live_adapters, "SIM-B", speed=2)[1]
    strip = [(f["type"], f["seq"], f["ts"]) for f in a1.stream("ir") if f["type"] != "candidates.updated"]
    assert strip == [
        (f["type"], f["seq"], f["ts"]) for f in a2.stream("ir") if f["type"] != "candidates.updated"
    ]
    assert shape(a1) == shape(b)


def test_live_match_log_rows_have_mode_live_and_the_session_id(sim_a):
    session, collector, store = sim_a
    rows = [r for r in store.match_log if r.get("session_id") == session.id]
    parts = [k for k in candidates(collector)]
    assert len(rows) == len(parts) > 0
    assert {r["mode"] for r in rows} == {"live"}


def test_latency_samples_cover_question_end_and_candidate_emit(sim_a):
    _, collector, _ = sim_a
    samples = [f["data"] for f in collector.stream("ir") if f["type"] == "latency.sample"]
    stages = {(s["stage"], s["question_id"], s["part"]) for s in samples}
    for question_id, part in candidates(collector):
        assert ("candidates_emit_ms", question_id, part) in stages
        assert ("question_end_ms", question_id, None) in stages
    ends = [s["value_ms"] for s in samples if s["stage"] == "question_end_ms"]
    assert all(v >= 700 for v in ends)


def test_reminders_trigger_on_analyst_speech_with_a_per_analyst_cooldown(sim_a, sim_b):
    for script_id, (_, collector, _) in ("SIM-A", sim_a), ("SIM-B", sim_b):
        ir = collector.stream("ir")
        by_segment: dict[str, set[str]] = {}
        last_final = None
        for f in ir:
            if f["type"] == "transcript.final":
                last_final = f["data"]
            elif f["type"] == "reminder.triggered":
                assert last_final["speaker_role"] == "analyst", "executive and operator speech never trigger"
                by_segment.setdefault(last_final["segment_id"], set()).add(f["data"]["reminder_id"])
                assert f["data"]["question_id"] is None
                assert f["data"]["shown_to_exec"] is False
        for seq, g in SEGMENTS[script_id].items():
            want = set((g.get("expected") or {}).get("reminders") or [])
            assert want <= by_segment.get(f"S-{seq}", set()), (script_id, seq)
        ids = [f["data"]["reminder_event_id"] for f in ir if f["type"] == "reminder.triggered"]
        assert ids == [f"R-{i}" for i in range(1, len(ids) + 1)]


def test_reminder_cooldown_is_per_reminder_and_analyst():
    session, collector, clock, _ = new_session(retrieve=FakeRetrieve())
    session.start()
    speaker = Speaker(session, clock)
    speaker.ask("What about the MBR this year?", "AN-1")
    speaker.ask("And the MBR next year?", "AN-1")
    speaker.ask("On the MBR, what changed?", "AN-2")
    clock.advance(121)
    speaker.ask("Back to the MBR - any update?", "AN-1")
    fired = [f["data"]["reminder_id"] for f in collector.stream("ir") if f["type"] == "reminder.triggered"]
    assert fired == ["REM-10", "REM-10", "REM-10"]


SECRET = "hold the floor price at 41"


def _write_reminders(tmp_path, edits: dict[str, dict[str, Any]]):
    rows = json.loads((DATA_DIR / "reminders.json").read_text(encoding="utf-8"))
    for r in rows:
        r.update(edits.get(r["id"], {}))
    (tmp_path / "reminders.json").write_text(json.dumps(rows), encoding="utf-8")
    return [r["id"] for r in rows]


@pytest.mark.parametrize(
    "edit",
    [
        {"approved_text": f"Approved line. [Internal] {SECRET}"},
        {"approved_text": f"Approved line. [ internal ] {SECRET}"},
        {"approved_text": f"Approved line. [Internal\n] {SECRET}"},
        {"approved_text": f"Approved line. \uff3bInternal\uff3d {SECRET}"},
        {"title": f"MBR [INTERNAL] {SECRET}"},
        {"keywords": ["mbr", f"[Internal] {SECRET}"]},
    ],
)
def test_reminders_with_internal_text_are_dropped_at_load_and_logged_by_id_only(tmp_path, caplog, edit):
    ids = _write_reminders(tmp_path, {"REM-10": edit})
    with caplog.at_level(logging.WARNING, logger="app.live"):
        loaded = load_reminders(tmp_path)
    assert [r["id"] for r in loaded] == [i for i in ids if i != "REM-10"]
    assert "REM-10" in caplog.text
    assert SECRET not in caplog.text and "nternal]" not in caplog.text


def test_benign_internal_prose_in_a_reminder_is_kept(tmp_path):
    ids = _write_reminders(tmp_path, {"REM-10": {"approved_text": "Our internal controls are unchanged."}})
    assert [r["id"] for r in load_reminders(tmp_path)] == ids


def test_a_reminder_tainted_after_load_never_triggers(caplog):
    session, collector, clock, _ = new_session(retrieve=FakeRetrieve())
    rem = next(r for r in session._reminders if r["id"] == "REM-10")
    rem["approved_text"] += f" [Internal] {SECRET}"
    session.start()
    with caplog.at_level(logging.WARNING, logger="app.live"):
        Speaker(session, clock).ask("What about the MBR this year?", "AN-1")
    assert not [f for f in collector.frames if f[1]["type"] == "reminder.triggered"]
    assert "REM-10" in caplog.text and SECRET not in caplog.text


def test_a_shown_reminder_with_internal_text_never_reaches_the_executive(caplog):
    session, collector, clock, _ = new_session(retrieve=FakeRetrieve())
    session.start()
    Speaker(session, clock).ask("What about the MBR this year?", "AN-1")
    (event,) = [f["data"] for f in collector.stream("ir") if f["type"] == "reminder.triggered"]
    session._triggered[0]["approved_text"] = f"\uff3binternal\uff3d {SECRET}"
    with caplog.at_level(logging.WARNING, logger="app.live"):
        session.show_reminder(event["reminder_event_id"], "IR", "IR User")
    assert not [f for f in collector.stream("exec") if f["type"] == "reminder.triggered"]
    assert not [f for f in session.snapshot("exec") if f["type"] == "reminder.triggered"]
    assert SECRET not in caplog.text


def test_session_lifecycle_is_stored_on_live_session(sim_a):
    session, collector, store = sim_a
    row = store.get_live_session(session.id)
    assert row["status"] == "stopped" and row["ended_at"] is None and row["started_at"]
    assert (row["source"], row["script_id"], row["speed"], row["gate"], row["retriever"]) == (
        "script",
        "SIM-A",
        1,
        "ir",
        "search",
    )
    assert row["created_by_role"] == "IR" and row["created_by_oid"]
    statuses = [f["data"]["status"] for f in collector.stream("ir") if f["type"] == "session.state"]
    assert statuses[0] == "running" and statuses[-1] == "stopped"


# --------------------------------------------------------------------------- state machine units


def test_session_ids_are_unguessable_and_the_first_status_is_created():
    session, collector, _, store = new_session()
    assert len(session.id) >= 22 and session.status == "created"
    assert collector.frames == []
    assert store.get_live_session(session.id)["status"] == "created"
    other, *_ = new_session()
    assert other.id != session.id


def test_start_stop_and_the_final_session_state():
    session, collector, _, store = new_session()
    session.start()
    session.stop()
    assert [f["data"]["status"] for f in collector.stream("ir")] == ["running", "ended"]
    assert [f["data"]["status"] for f in collector.stream("exec")] == ["running", "ended"]
    row = store.get_live_session(session.id)
    assert row["status"] == "ended" and row["ended_reason"] == "stopped" and row["ended_at"]
    session.stop()
    assert len(collector.stream("ir")) == 2, "stopping twice emits nothing"


def test_the_session_ends_at_the_maximum_duration():
    settings = make_settings(live_max_session_s=60)
    session, collector, clock, store = new_session(settings=settings)
    session.start()
    clock.advance(59)
    assert session.check_max_duration() is False
    clock.advance(1)
    assert session.check_max_duration() is True
    assert session.status == "ended"
    assert store.get_live_session(session.id)["ended_reason"] == "max_duration"
    assert collector.stream("ir")[-1]["data"]["status"] == "ended"


def test_a_question_closes_only_after_the_silence_window():
    retrieve = FakeRetrieve([("FQ-001", 0.9)])
    session, _, clock, _ = new_session(retrieve=retrieve)
    session.start()
    speaker = Speaker(session, clock)
    speaker.say("What is the EPS range?")
    clock.advance(0.69)
    assert session.answer_due() == []
    assert retrieve.calls == []
    clock.advance(0.01)
    assert session.answer_due() == ["Q-1"]
    assert retrieve.calls[0]["mode"] == "live" and retrieve.calls[0]["session_id"] == session.id


def test_a_scripted_replay_scales_the_silence_window_with_speed():
    """Lead, #85 Q9: the window is 0.7 s of script time, so at ×2 it closes after 0.35 s of session time."""
    retrieve = FakeRetrieve([("FQ-001", 0.9)])
    session, _, clock, _ = new_session(retrieve=retrieve, speed=2)
    session.start()
    Speaker(session, clock).say("What is the EPS range?")
    clock.advance(0.34)
    assert session.answer_due() == []
    clock.advance(0.01)
    assert session.answer_due() == ["Q-1"]


def test_analyst_finals_inside_the_silence_window_make_one_question():
    retrieve = FakeRetrieve([("FQ-001", 0.9), ("FQ-002", 0.8)])
    session, collector, clock, _ = new_session(retrieve=retrieve)
    session.start()
    speaker = Speaker(session, clock)
    first = speaker.say("Two questions on guidance.")
    clock.advance(0.3)
    second = speaker.say("What is the EPS range, and what about revenue?")
    assert speaker.pause() == ["Q-1"]
    (q,) = [f["data"] for f in collector.stream("ir") if f["type"] == "question.detected"]
    assert q["segment_ids"] == [first, second]
    assert (
        retrieve.calls[0]["question"]
        == "Two questions on guidance. What is the EPS range, and what about revenue?"
    )


def test_a_new_analyst_partial_holds_the_question_open():
    retrieve = FakeRetrieve([("FQ-001", 0.9)])
    session, _, clock, _ = new_session(retrieve=retrieve)
    session.start()
    speaker = Speaker(session, clock)
    speaker.say("What is the EPS range?")
    clock.advance(0.5)
    session.transcript_partial("S-9", "analyst", "AN-1", "And", 3.0)
    clock.advance(0.5)
    assert session.answer_due() == []
    session.transcript_final("S-9", "analyst", "AN-1", "And what about buybacks?", 3.0, 4.0, [])
    clock.advance(0.7)
    assert session.answer_due() == ["Q-1"]
    assert len(retrieve.calls) == 1


def test_speech_without_an_interrogative_cue_is_not_a_question():
    retrieve = FakeRetrieve()
    session, collector, clock, _ = new_session(retrieve=retrieve)
    session.start()
    speaker = Speaker(session, clock)
    speaker.say("Sorry - go ahead.", markers=["crosstalk"])
    assert speaker.pause() == []
    speaker.say("Thanks, that's all from me.")
    assert speaker.pause() == []
    assert retrieve.calls == [] and "question.detected" not in collector.types("ir")


@pytest.mark.parametrize(
    "text", ["Could you unpack the range", "how much lands in the first half", "Is acuity stable?"]
)
def test_interrogative_words_or_a_question_mark_mark_a_question(text):
    session, _, clock, _ = new_session(retrieve=FakeRetrieve())
    session.start()
    speaker = Speaker(session, clock)
    speaker.say(text)
    assert speaker.pause() == ["Q-1"]


@pytest.mark.parametrize("role", ["executive", "operator"])
def test_executive_and_operator_speech_is_never_a_question(role):
    retrieve = FakeRetrieve()
    session, _, clock, _ = new_session(retrieve=retrieve)
    session.start()
    speaker = Speaker(session, clock)
    speaker.say("What does the MBR look like next year?", role=role, speaker_id="EX-CFO")
    assert speaker.pause() == []
    assert retrieve.calls == []


def test_unknown_speaker_is_matched_only_while_an_analyst_turn_is_open():
    """D6 fail closed: microphone input has no speaker role; IR's turn buttons decide."""
    retrieve = FakeRetrieve([("FQ-001", 0.9)])
    session, collector, clock, _ = new_session(retrieve=retrieve)
    session.start()
    speaker = Speaker(session, clock)
    speaker.say("What is the EPS range?", role="unknown", speaker_id=None)
    assert speaker.pause() == []
    session.set_turn("analyst", follow_up=False, role="IR")
    turn = collector.stream("ir")[-1]
    assert turn["type"] == "turn.updated"
    assert turn["data"] == {
        "speaker_role": "analyst",
        "speaker_id": None,
        "source": "ir_button",
        "follow_up": False,
    }
    speaker.say("What is the EPS range?", role="unknown", speaker_id=None)
    assert speaker.pause() == ["Q-1"]
    session.set_turn("executive", role="IR")
    speaker.say("What is the EPS range?", role="unknown", speaker_id=None)
    assert speaker.pause() == []


def test_ir_follow_up_button_links_the_next_question_and_carries_the_parent_block(live_adapters):
    adapters, settings = live_adapters
    retrieve = FakeRetrieve([("FQ-001-P1", 0.9)], [("FQ-001-P2", 0.8)])
    session, _, clock, _ = new_session(retrieve=retrieve, store=adapters.store, settings=settings)
    session.start()
    speaker = Speaker(session, clock)
    speaker.ask("What gets you to the top end?", "AN-1")
    session.set_turn("analyst", follow_up=True, role="IR")
    q2 = speaker.ask("And how much lands in the first half?", "AN-2")
    assert q2 == "Q-2"
    assert retrieve.calls[1]["context_block_id"] == "FQ-001"
    question = session.question("Q-2")
    assert question["follow_up_of"] == "Q-1" and question["context_block_id"] == "FQ-001"


def test_a_retrieval_failure_abstains_and_logs_only_the_error_type(caplog):
    retrieve = FakeRetrieve()
    retrieve.fail = RuntimeError("search failed for: What is the secret EPS range?")
    session, collector, clock, _ = new_session(retrieve=retrieve)
    session.start()
    speaker = Speaker(session, clock)
    with caplog.at_level(logging.DEBUG):
        assert speaker.ask("What is the secret EPS range?") == "Q-1"
    (result,) = [f["data"]["result"] for f in collector.stream("ir") if f["type"] == "candidates.updated"]
    assert result["abstained"] is True and result["match"] is None
    assert "RuntimeError" in caplog.text
    assert "secret" not in caplog.text


def _two_part_session(**kw):
    retrieve = FakeRetrieve([("FQ-001-P1", 0.9), ("FQ-001-P2", 0.8)])
    session, collector, clock, store = new_session(retrieve=retrieve, **kw)
    session.start()
    return retrieve, session, collector, clock, Speaker(session, clock)


def _candidates(collector, part=None):
    return [
        f["data"]
        for f in collector.stream("ir")
        if f["type"] == "candidates.updated" and part in (None, f["data"]["part"])
    ]


def test_each_part_is_published_as_soon_as_it_is_ready():
    """M6 Azure eval: part 1 no longer waits for part 2's retrieval; the detected parts come first."""
    retrieve, session, collector, clock, speaker = _two_part_session()
    seen: dict[int, list[dict[str, Any]]] = {}

    def before_part(i):
        seen[i] = [dict(f) for f in collector.stream("ir")]
        if i == 1:
            clock.advance(1.5)  # part 2's retrieval

    retrieve.before_part = before_part
    speaker.say("What gets you to the top end, and how much lands in the first half?")
    assert speaker.pause() == ["Q-1"]
    before_0, before_1 = [[f["type"] for f in seen[i]] for i in (0, 1)]
    assert "question.detected" in before_0 and "candidates.updated" not in before_0
    assert [f["data"]["part"] for f in seen[1] if f["type"] == "candidates.updated"] == [0]
    tracker = [f for f in seen[1] if f["type"] == "tracker.updated"][-1]["data"]["questions"][0]
    assert [p["status"] for p in tracker["parts"]] == ["proposed", "pending"]
    emit = {
        f["data"]["part"]: f["data"]["value_ms"]
        for f in collector.stream("ir")
        if f["type"] == "latency.sample" and f["data"]["stage"] == "candidates_emit_ms"
    }
    assert emit[0] < 1500 <= emit[1]
    ir = collector.types("ir")
    assert ir.index("question.detected") < ir.index("candidates.updated")
    assert [c["part"] for c in _candidates(collector)] == [0, 1]
    assert_gap_free(collector.stream("ir"))
    for frame in collector.stream("ir"):
        assert_ir_frame(frame)


def test_a_session_ended_between_parts_publishes_nothing_more():
    """#85 S3 per part: once the session ends, retrieval stops and no later part is published."""
    retrieve, session, collector, clock, speaker = _two_part_session()
    retrieve.before_part = lambda i: session.stop() if i == 1 else None
    speaker.say("What gets you to the top end, and how much lands in the first half?")
    speaker.pause()
    assert session.status == "ended"
    assert [c["part"] for c in _candidates(collector)] == [0]
    last = collector.stream("ir")[-1]
    assert last["type"] == "session.state" and last["data"]["status"] == "ended"
    assert session.question("Q-1")["parts"][1]["status"] == "pending"


def test_a_retrieval_failure_after_the_first_part_abstains_only_the_rest(caplog):
    """Rob, M6 eval plan: a search failure mid-call abstains; parts already answered stand."""
    retrieve, session, collector, clock, speaker = _two_part_session()

    def fail(i):
        if i == 1:
            raise TimeoutError("search timed out for: the secret first half")

    retrieve.before_part = fail
    speaker.say("What gets you to the top end, and how much lands in the first half?")
    with caplog.at_level(logging.DEBUG):
        assert speaker.pause() == ["Q-1"]
    (detected,) = [f["data"] for f in collector.stream("ir") if f["type"] == "question.detected"]
    first, second = _candidates(collector)
    assert first["result"]["match"]["block_id"] == "FQ-001-P1"
    assert second["part"] == 1 and second["result"]["abstained"] is True and second["result"]["match"] is None
    assert second["result"]["text"] == detected["parts"][1]["text"]
    assert "TimeoutError" in caplog.text and "secret" not in caplog.text


@pytest.mark.parametrize(
    ("action", "block_id", "status"),
    [("override", "FQ-002", "displayed"), ("clear", None, "cleared"), ("offline", None, "offline")],
)
def test_an_ir_action_on_a_pending_part_stands_when_its_candidates_arrive(
    live_adapters, action, block_id, status
):
    """Lead N2 / Security N1 on #104: IR's action stands; the tracker keeps the audit row's proposal."""
    adapters, settings = live_adapters
    retrieve, session, collector, clock, speaker = _two_part_session(store=adapters.store, settings=settings)

    def act(i):
        if i == 1:
            session.select("IR", IR_OID, "IR Demo", "Q-1", 1, block_id, action)

    retrieve.before_part = act
    speaker.say("What gets you to the top end, and how much lands in the first half?")
    assert speaker.pause() == ["Q-1"]
    state = session.question("Q-1")["parts"][1]
    assert state["status"] == status and state["selected_block_id"] == block_id
    (audit,) = [r for r in adapters.store.list_selection_audit(session.id) if r["question_id"] == "Q-1"]
    assert (audit["proposed_block_id"], audit["proposed_confidence"]) == (None, None)
    assert (state["proposed_block_id"], state["proposed_confidence"]) == (None, None)
    trackers = [f for f in collector.stream("ir") if f["type"] == "tracker.updated"]
    tracker = trackers[-1]["data"]["questions"][0]
    assert tracker["parts"][1]["proposed_block_id"] is None and tracker["parts"][1]["status"] == status
    (late,) = _candidates(collector, part=1)
    assert late["result"]["match"]["block_id"] == "FQ-001-P2"


def test_a_part_whose_publish_fails_after_its_candidates_were_sent_is_not_resent(monkeypatch):
    """Lead N1 / Security N2 on #104: one candidates.updated per part, even if publishing fails midway."""
    retrieve, session, collector, clock, speaker = _two_part_session()
    original = session._emit_state_if_changed
    calls = {"n": 0}

    def flaky():
        calls["n"] += 1
        if calls["n"] == 1:
            raise RuntimeError("fan-out failed")
        return original()

    monkeypatch.setattr(session, "_emit_state_if_changed", flaky)
    speaker.say("What gets you to the top end, and how much lands in the first half?")
    assert speaker.pause() == ["Q-1"]
    assert [c["part"] for c in _candidates(collector)] == [0, 1]
    assert _candidates(collector, part=0)[0]["result"]["match"]["block_id"] == "FQ-001-P1"


def test_no_transcript_or_question_text_is_logged(live_adapters, caplog):
    with caplog.at_level(logging.DEBUG):
        _, collector, _ = replay(live_adapters, "SIM-A")
    texts = {f["data"]["text"] for f in collector.stream("ir") if f["type"].startswith("transcript.")}
    for text in texts:
        for chunk in (text[:40], text[-40:]):
            if len(chunk) >= 20:
                assert chunk not in caplog.text
    for frame in collector.stream("ir"):
        assert frame["session_id"] not in caplog.text
