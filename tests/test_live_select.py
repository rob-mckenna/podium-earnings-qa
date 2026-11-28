"""M6 S2: human selection on a live session (POST /select semantics, the gates, the iPad display, snapshots).

The checks follow SQUAD_BOOTSTRAP.md §7 /select, Rob's #75 decisions (Q1 the banner keeps the previous block,
Q2 blind confirm, Q3 IR acts on any open question) and Security #61 item 4 (check order; Executives cannot
tell the 409 codes apart).
"""

from __future__ import annotations

import pytest

from app.live.session import LiveError
from tests.live_fakes import (
    EXEC_OID,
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
from tests.test_live_contract import _ipad


def started(gate="ir", *plans, store=None):
    adapters, settings = ingested()
    retrieve = FakeRetrieve(*plans)
    session, collector, clock, store = new_session(
        gate=gate, retrieve=retrieve, store=store if store is not None else adapters.store, settings=settings
    )
    session.start()
    return session, collector, Speaker(session, clock), clock


def ir(session, question_id, part, action="confirm", block_id=None, role="IR"):
    return session.select(role, IR_OID, "IR Demo", question_id, part, block_id, action)


def ex(session, question_id, part, action="confirm", block_id=None):
    return session.select("Executive", EXEC_OID, "Exec Demo", question_id, part, block_id, action)


def display(frame):
    return frame["data"]["display"]


def reject(call, status, detail):
    with pytest.raises(LiveError) as info:
        call()
    assert (info.value.status, info.value.detail) == (status, detail)


# --------------------------------------------------------------------------- gate=ir


def test_nothing_reaches_the_executive_before_ir_confirms():
    session, collector, speaker, _ = started("ir", [("FQ-001", 0.91)])
    speaker.ask()
    assert collector.types("exec") == ["session.state"]
    mark = collector.mark()
    assert ir(session, "Q-1", 0) == 1
    assert [f["type"] for f in collector.since(mark, "ir")] == [
        "selection.made",
        "exec.display",
        "session.state",
        "tracker.updated",
    ]
    made = collector.since(mark, "ir")[0]["data"]
    assert made == {
        "question_id": "Q-1",
        "part": 0,
        "action": "confirm",
        "proposed_block_id": "FQ-001",
        "proposed_confidence": 0.91,
        "selected_block_id": "FQ-001",
        "source": "podium",
        "actor_role": "IR",
        "actor_name": "IR Demo",
        "display_id": 1,
        "latency_ms": made["latency_ms"],
    }
    assert made["latency_ms"] >= 0
    assert [f["type"] for f in collector.since(mark, "exec")] == ["exec.display", "session.state"]
    assert collector.since(mark, "exec")[0]["data"] == {
        "question_id": "Q-1",
        "part": 0,
        "block_id": "FQ-001",
        "display_id": 1,
    }
    assert display(collector.stream("exec")[-1]) == {
        "status": "showing",
        "display_id": 1,
        "question_id": "Q-1",
        "part": 0,
        "block_id": "FQ-001",
    }


def test_confirm_with_the_proposed_block_id_and_proposal_changed():
    session, _, speaker, _ = started("ir", [("FQ-001", 0.91)], [("FQ-002", 0.9)])
    speaker.ask()
    speaker.ask("And revenue?", "AN-2")
    reject(lambda: ir(session, "Q-1", 0, block_id="FQ-002"), 409, "proposal_changed")
    assert ir(session, "Q-1", 0, block_id="FQ-001") == 1


def test_override_shows_any_approved_block_and_rejects_placemats_and_unknown_ids():
    session, collector, speaker, _ = started("ir", [None])
    speaker.ask()
    reject(lambda: ir(session, "Q-1", 0), 409, "nothing_to_confirm")
    reject(lambda: ir(session, "Q-1", 0, "override", "PM-CFO"), 422, "unknown_block")
    reject(lambda: ir(session, "Q-1", 0, "override", "FQ-999"), 422, "unknown_block")
    reject(lambda: ir(session, "Q-1", 0, "override", None), 422, "unknown_block")
    mark = collector.mark()
    assert ir(session, "Q-1", 0, "override", "FQ-R03") == 1
    made = collector.since(mark, "ir")[0]["data"]
    assert (
        made["source"],
        made["proposed_block_id"],
        made["proposed_confidence"],
        made["selected_block_id"],
    ) == (
        "ir",
        None,
        None,
        "FQ-R03",
    )


@pytest.mark.parametrize("action", ["clear", "offline"])
def test_clear_and_offline_take_a_null_block(action):
    session, _, speaker, _ = started("ir", [("FQ-001", 0.9)])
    speaker.ask()
    reject(lambda: ir(session, "Q-1", 0, action, "FQ-001"), 422, "unknown_block")
    assert ir(session, "Q-1", 0, action) is None


def test_reconfirming_the_block_on_display_returns_its_display_id_and_emits_nothing():
    session, collector, speaker, _ = started("ir", [("FQ-001", 0.9)])
    speaker.ask()
    assert ir(session, "Q-1", 0) == 1
    audits = len(session.store.list_selection_audit(session.id))
    mark = collector.mark()
    assert ir(session, "Q-1", 0) == 1
    assert ir(session, "Q-1", 0, block_id="FQ-001") == 1
    assert collector.frames[mark:] == []
    assert len(session.store.list_selection_audit(session.id)) == audits


def test_ir_may_act_on_any_open_question_and_the_display_question_stays_selectable():
    session, collector, speaker, _ = started("ir", [("FQ-001", 0.9), ("FQ-002", 0.8)], [("FQ-003", 0.9)])
    speaker.ask("What about EPS, and revenue?")
    speaker.ask("And utilization?", "AN-2")
    assert ir(session, "Q-1", 1) == 1, "IR may answer an earlier question that is still open"
    assert ir(session, "Q-2", 0) == 2
    tracker = collector.stream("ir")[-1]["data"]["questions"]
    assert [q["status"] for q in tracker] == ["open", "answered"]
    assert ir(session, "Q-1", 0, "clear") is None
    tracker = collector.stream("ir")[-1]["data"]["questions"]
    assert tracker[0]["status"] == "answered"
    assert [p["status"] for p in tracker[0]["parts"]] == ["cleared", "displayed"]
    # Q-1 is no longer open and not on display: closed.
    reject(lambda: ir(session, "Q-1", 0, "override", "FQ-001"), 409, "question_closed")
    # Q-2 is closed in the tracker but on display, so IR can still override or take it offline.
    assert ir(session, "Q-2", 0, "override", "FQ-004") == 3
    assert ir(session, "Q-2", 0, "offline") is None
    reject(lambda: ir(session, "Q-2", 0, "override", "FQ-004"), 409, "question_closed")


def test_unknown_questions_and_parts():
    session, _, speaker, _ = started("ir", [("FQ-001", 0.9)])
    speaker.ask()
    reject(lambda: ir(session, "Q-7", 0), 409, "unknown_question")
    reject(lambda: ir(session, "Q-1", 1), 409, "unknown_question")


def test_session_must_be_active_and_stopped_still_accepts_selection():
    adapters, settings = ingested()
    session, *_ = new_session(retrieve=FakeRetrieve(), store=adapters.store, settings=settings)
    reject(lambda: ir(session, "Q-1", 0), 409, "session_not_active")
    session, _, speaker, _ = started("ir", [("FQ-001", 0.9)])
    speaker.ask()
    session.input_finished()
    assert session.status == "stopped"
    assert ir(session, "Q-1", 0) == 1
    session.stop()
    reject(lambda: ir(session, "Q-1", 0, "clear"), 409, "session_not_active")


def test_roles_without_live_access_are_forbidden_first():
    adapters, settings = ingested()
    session, *_ = new_session(retrieve=FakeRetrieve(), store=adapters.store, settings=settings)
    reject(lambda: ir(session, "Q-1", 0, role="Analyst"), 403, "forbidden")


def test_executives_are_forbidden_on_gate_ir_and_for_every_action_but_confirm():
    session, _, speaker, _ = started("ir", [("FQ-001", 0.9)])
    speaker.ask()
    reject(lambda: ex(session, "Q-1", 0), 403, "forbidden")
    session, _, speaker, _ = started("exec", [("FQ-001", 0.9)])
    speaker.ask()
    for action in ("override", "clear", "offline"):
        reject(lambda action=action: ex(session, "Q-1", 0, action), 403, "forbidden")
    reject(lambda: ex(session, "Q-1", 0, "confirm", "FQ-001"), 403, "forbidden")


# --------------------------------------------------------------------------- gate=exec


def test_gate_exec_blind_confirm_keeps_the_previous_block_under_the_banner():
    session, collector, speaker, _ = started(
        "exec", [("FQ-001", 0.91)], [("FQ-001-P1", 0.88), ("FQ-001-P2", 0.84)], [("FQ-003", 0.86)]
    )
    speaker.ask()
    assert display(collector.stream("exec")[-1])["status"] == "awaiting_confirm"
    assert ex(session, "Q-1", 0) == 1
    speaker.say("What gets you to the top end, and how much lands in the first half?")
    mark = collector.mark()
    speaker.pause()
    ir_types = [
        f["type"]
        for f in collector.since(mark, "ir")
        if f["type"] not in {"latency.sample", "tracker.updated"}
    ]
    assert ir_types == [
        "question.closed",
        "question.detected",
        "candidates.updated",
        "session.state",
        "candidates.updated",
    ]
    awaiting = display(collector.stream("exec")[-1])
    assert awaiting == {
        "status": "awaiting_confirm",
        "display_id": None,
        "question_id": "Q-2",
        "part": 0,
        "block_id": None,
    }
    # The iPad keeps FQ-001 under the banner and has no answer text for the proposal (blind confirm).
    answer, banner = _ipad(collector.stream("exec"))
    assert answer == ("FQ-001", 1) and banner and banner.startswith("Question 2 · Part 1")
    for frame in collector.since(mark, "exec"):
        assert "FQ-001-P1" not in str(frame)

    # IR clears Q-2 part 1 (not on display): nothing changes on the iPad.
    mark = collector.mark()
    assert ir(session, "Q-2", 1, "clear") is None
    assert collector.since(mark, "exec") == []
    # Only the part named by awaiting_confirm can be confirmed by the Executive.
    reject(lambda: ex(session, "Q-2", 1), 409, "nothing_to_confirm")
    reject(lambda: ex(session, "Q-1", 0), 409, "nothing_to_confirm")
    assert ex(session, "Q-2", 0) == 2
    assert display(collector.stream("exec")[-1])["status"] == "showing"

    speaker.ask("On medical cost trend, what are you assuming?", "AN-2")
    assert display(collector.stream("exec")[-1])["question_id"] == "Q-3"
    # IR takes the part on display offline while Q-3 awaits: the block goes and the banner stays.
    mark = collector.mark()
    assert ir(session, "Q-2", 0, "offline") is None
    ir_frames = collector.since(mark, "ir")
    assert [f["type"] for f in ir_frames][:3] == ["selection.made", "session.state", "session.state"]
    assert [display(f)["status"] for f in ir_frames[1:3]] == ["offline", "awaiting_confirm"]
    exec_frames = collector.since(mark, "exec")
    assert [display(f)["status"] for f in exec_frames] == ["cleared", "awaiting_confirm"]
    answer, banner = _ipad(collector.stream("exec"))
    assert answer is None and banner and banner.startswith("Question 3 · Part 1")


def test_gate_exec_queue_skips_abstained_parts_and_moves_when_ir_resolves_the_named_part():
    session, collector, speaker, _ = started("exec", [None, ("FQ-002", 0.8), ("FQ-003", 0.8)])
    speaker.ask("EPS, revenue, and utilization?")
    assert display(collector.stream("exec")[-1])["part"] == 1
    reject(lambda: ex(session, "Q-1", 0), 409, "nothing_to_confirm")
    assert ir(session, "Q-1", 1, "clear") is None
    assert display(collector.stream("exec")[-1])["part"] == 2
    assert ir(session, "Q-1", 2) == 1, "IR may confirm in gate exec too"
    assert display(collector.stream("exec")[-1])["status"] == "showing"


@pytest.mark.parametrize(("action", "closed_status"), [("clear", "cleared"), ("offline", "offline")])
def test_gate_exec_closing_the_banner_part_moves_the_banner_and_keeps_the_block_on_display(
    action, closed_status
):
    """Rob, #75 comment 7134496016 (edge case 2), #86: IR clears or takes offline the part the banner names
    while another proposal waits. The banner moves to the next waiting part and the block on display stays,
    on the live stream, on a reconnecting iPad and once the queue empties."""
    session, collector, speaker, _ = started(
        "exec", [("FQ-001", 0.91)], [("FQ-002", 0.85)], [("FQ-003", 0.86)]
    )
    speaker.ask()
    assert ex(session, "Q-1", 0) == 1
    speaker.ask("And revenue?", "AN-2")
    speaker.ask("On medical cost trend, what are you assuming?", "AN-3")
    answer, banner = _ipad(collector.stream("exec"))
    assert answer == ("FQ-001", 1) and banner and banner.startswith("Question 2 · Part 1")

    mark = collector.mark()
    assert ir(session, "Q-2", 0, action) is None
    exec_frames = collector.since(mark, "exec")
    assert [(f["type"], display(f)) for f in exec_frames] == [
        (
            "session.state",
            {
                "status": "awaiting_confirm",
                "display_id": None,
                "question_id": "Q-3",
                "part": 0,
                "block_id": None,
            },
        )
    ], "the banner moves to Q-3 in one frame; no exec.display and no cleared view"
    ir_frames = collector.since(mark, "ir")
    made = ir_frames[0]["data"]
    assert (ir_frames[0]["type"], made["question_id"], made["action"]) == ("selection.made", "Q-2", action)
    assert [display(f) for f in ir_frames if f["type"] == "session.state"] == [display(exec_frames[0])]
    parts = {q["question_id"]: q["parts"] for q in ir_frames[-1]["data"]["questions"]}
    assert [p["status"] for p in parts["Q-1"]] == ["displayed"]
    assert [p["status"] for p in parts["Q-2"]] == [closed_status]
    assert [p["status"] for p in parts["Q-3"]] == ["proposed"]
    answer, banner = _ipad(collector.stream("exec"))
    assert answer == ("FQ-001", 1), "the block on display stays under the moved banner"
    assert banner and banner.startswith("Question 3 · Part 1")

    # A reconnecting iPad redraws the same thing: Q-1's block under the Q-3 banner.
    snap = session.snapshot("exec")
    assert [f["type"] for f in snap] == ["session.state", "exec.display"]
    assert display(snap[0])["question_id"] == "Q-3"
    assert snap[1]["data"] == {"question_id": "Q-1", "part": 0, "block_id": "FQ-001", "display_id": 1}
    for frame in snap:
        assert_exec_frame(frame)

    # When IR resolves the last waiting part too, the banner goes and FQ-001 is still the block shown.
    mark = collector.mark()
    assert ir(session, "Q-3", 0, action) is None
    assert [display(f) for f in collector.since(mark, "exec")] == [
        {"status": "showing", "display_id": 1, "question_id": "Q-1", "part": 0, "block_id": "FQ-001"}
    ]
    assert _ipad(collector.stream("exec")) == (("FQ-001", 1), None)


@pytest.mark.parametrize(("action", "closed_status"), [("clear", "cleared"), ("offline", "offline")])
def test_gate_exec_closing_the_banner_part_of_the_question_on_display_keeps_its_other_part_shown(
    action, closed_status
):
    """#86, Lead's review of #94: the usual edge-case-2 shape is a multi-part question. Part 1 is on the
    iPad and the banner names part 2 of the same question; closing part 2 must not take part 1 off the
    iPad. The banner moves to the next waiting question and the block on display stays."""
    session, collector, speaker, _ = started(
        "exec", [("FQ-003", 0.91), ("FQ-003-P1", 0.9)], [("FQ-002", 0.85)]
    )
    speaker.ask("What about EPS, and revenue?")
    assert ex(session, "Q-1", 0) == 1
    speaker.ask("And utilization?", "AN-2")
    answer, banner = _ipad(collector.stream("exec"))
    assert answer == ("FQ-003", 1) and banner and banner.startswith("Question 1 · Part 2")

    mark = collector.mark()
    assert ir(session, "Q-1", 1, action) is None
    exec_frames = collector.since(mark, "exec")
    assert [(f["type"], display(f)) for f in exec_frames] == [
        (
            "session.state",
            {
                "status": "awaiting_confirm",
                "display_id": None,
                "question_id": "Q-2",
                "part": 0,
                "block_id": None,
            },
        )
    ], "the banner moves to Q-2 in one frame; no exec.display and no cleared view"
    ir_frames = collector.since(mark, "ir")
    made = ir_frames[0]["data"]
    assert (ir_frames[0]["type"], made["question_id"], made["part"], made["action"]) == (
        "selection.made",
        "Q-1",
        1,
        action,
    )
    parts = {q["question_id"]: q["parts"] for q in ir_frames[-1]["data"]["questions"]}
    assert [p["status"] for p in parts["Q-1"]] == ["displayed", closed_status]
    assert [p["status"] for p in parts["Q-2"]] == ["proposed"]
    answer, banner = _ipad(collector.stream("exec"))
    assert answer == ("FQ-003", 1), "part 1 of the same question stays on display under the moved banner"
    assert banner and banner.startswith("Question 2 · Part 1")

    snap = session.snapshot("exec")
    assert [f["type"] for f in snap] == ["session.state", "exec.display"]
    assert display(snap[0])["question_id"] == "Q-2"
    assert snap[1]["data"] == {"question_id": "Q-1", "part": 0, "block_id": "FQ-003", "display_id": 1}
    for frame in snap:
        assert_exec_frame(frame)

    mark = collector.mark()
    assert ir(session, "Q-2", 0, action) is None
    assert [display(f) for f in collector.since(mark, "exec")] == [
        {"status": "showing", "display_id": 1, "question_id": "Q-1", "part": 0, "block_id": "FQ-003"}
    ]
    assert _ipad(collector.stream("exec")) == (("FQ-003", 1), None)


def test_gate_exec_the_question_of_the_block_under_the_banner_stays_selectable_after_a_reload():
    """Rob, #75 comment 7134496016 (edge case 1): IR can clear the block under the banner, so a reloaded
    console must get its candidates; the selectable rule and the IR snapshot are the same."""
    session, collector, speaker, _ = started("exec", [("FQ-001", 0.91)], [("FQ-002", 0.8)])
    speaker.ask()
    assert ex(session, "Q-1", 0) == 1
    speaker.ask("And revenue?", "AN-2")
    assert display(collector.stream("exec")[-1])["question_id"] == "Q-2"
    snap = session.snapshot("ir")
    assert [
        (f["data"]["question_id"], f["data"]["part"]) for f in snap if f["type"] == "candidates.updated"
    ] == [
        ("Q-1", 0),
        ("Q-2", 0),
    ]
    mark = collector.mark()
    assert ir(session, "Q-1", 0, "clear") is None
    assert [display(f)["status"] for f in collector.since(mark, "exec")] == ["cleared", "awaiting_confirm"]
    after = session.snapshot("ir")
    assert [f["data"]["question_id"] for f in after if f["type"] == "candidates.updated"] == ["Q-2"]
    reject(lambda: ir(session, "Q-1", 0, "override", "FQ-004"), 409, "question_closed")


def test_executive_409s_do_not_reveal_whether_a_question_exists():
    """#61 item 4: an Executive gets nothing_to_confirm for any part that is not awaiting, known or not."""
    session, _, speaker, _ = started("exec", [("FQ-001", 0.9)])
    speaker.ask()
    for question_id, part in (("Q-1", 3), ("Q-9", 0), ("Q-x", 0)):
        reject(lambda q=question_id, p=part: ex(session, q, p), 409, "nothing_to_confirm")
    assert ex(session, "Q-1", 0) == 1
    reject(lambda: ex(session, "Q-1", 0), 409, "nothing_to_confirm")


# --------------------------------------------------------------------------- projection, audit, snapshots


def test_every_frame_validates_and_the_exec_stream_is_the_projection():
    session, collector, speaker, _ = started(
        "exec", [("FQ-001", 0.91)], [("FQ-001-P1", 0.88), ("FQ-001-P2", 0.84)], [("FQ-003", 0.86)]
    )
    speaker.ask("What about EPS and the MBR?")
    ex(session, "Q-1", 0)
    speaker.ask("What gets you to the top end, and how much in the first half?")
    (reminder,) = [f["data"] for f in collector.stream("ir") if f["type"] == "reminder.triggered"]
    session.show_reminder(reminder["reminder_event_id"], "IR", "IR Demo")
    ir(session, "Q-2", 1, "clear")
    ex(session, "Q-2", 0)
    speaker.ask("On medical cost trend?", "AN-2")
    ir(session, "Q-2", 0, "offline")
    ir(session, "Q-3", 0, "override", "FQ-004")
    session.stop()
    irs, exs = collector.stream("ir"), collector.stream("exec")
    for frame in irs:
        assert_ir_frame(frame)
    for frame in exs:
        assert_exec_frame(frame)
    assert_gap_free(irs)
    assert_gap_free(exs)
    assert projected(irs) == [{"type": f["type"], "data": f["data"]} for f in exs]
    rows = session.store.list_live_events(session.id)
    assert [r["exec_seq"] for r in rows if r["exec_seq"] is not None] == [f["seq"] for f in exs]
    assert "offline" not in [display(f)["status"] for f in exs if f["type"] == "session.state"]


def test_each_accepted_action_writes_one_audit_row_with_the_actor_oid_server_side_only():
    session, collector, speaker, clock = started("ir", [("FQ-001", 0.9), None])
    speaker.ask("EPS and revenue?")
    clock.advance(3)
    ir(session, "Q-1", 0)
    ir(session, "Q-1", 1, "offline")
    rows = session.store.list_selection_audit(session.id)
    assert [(r["question_id"], r["part"], r["action"], r["display_id"]) for r in rows] == [
        ("Q-1", 0, "confirm", 1),
        ("Q-1", 1, "offline", None),
    ]
    assert {r["actor_oid"] for r in rows} == {IR_OID}
    assert rows[0]["latency_ms"] >= 3000
    assert rows[0]["proposed_block_id"] == "FQ-001" and rows[0]["selected_block_id"] == "FQ-001"
    for _, frame in collector.frames:
        assert IR_OID not in str(frame) and EXEC_OID not in str(frame)


def test_snapshots_repeat_the_current_seq_and_are_not_stored():
    session, collector, speaker, _ = started("exec", [("FQ-001", 0.91)], [("FQ-002", 0.8)])
    speaker.ask("What about the EPS outlook?")
    ex(session, "Q-1", 0)
    (reminder,) = [f["data"] for f in collector.stream("ir") if f["type"] == "reminder.triggered"]
    session.show_reminder(reminder["reminder_event_id"], "IR", "IR Demo")
    speaker.ask("And revenue?", "AN-2")
    stored = len(session.store.list_live_events(session.id))
    viewers = [
        {
            "connection_id": "C-1",
            "name": "IR Demo",
            "role": "IR",
            "stream": "ir",
            "connected_at": "2027-01-29T13:00:00.100Z",
        }
    ]
    ir_snap = session.snapshot("ir", viewers)
    ex_snap = session.snapshot("exec")
    assert len(session.store.list_live_events(session.id)) == stored
    assert {f["seq"] for f in ir_snap} == {collector.stream("ir")[-1]["seq"]}
    assert {f["seq"] for f in ex_snap} == {collector.stream("exec")[-1]["seq"]}
    assert [f["type"] for f in ir_snap] == [
        "session.state",
        "viewers.updated",
        "tracker.updated",
        "exec.display",
        "candidates.updated",
        "candidates.updated",
        "reminder.triggered",
    ]
    assert ir_snap[1]["data"]["viewers"] == viewers
    assert [f["data"]["question_id"] for f in ir_snap[4:6]] == ["Q-1", "Q-2"], (
        "selectable questions: Q-1's block is under the banner, Q-2 awaits"
    )
    assert ir_snap[6]["data"]["shown_to_exec"] is True
    assert [f["type"] for f in ex_snap] == ["session.state", "exec.display", "reminder.triggered"]
    assert display(ex_snap[0])["status"] == "awaiting_confirm"
    assert ex_snap[1]["data"]["block_id"] == "FQ-001"
    assert set(ex_snap[2]["data"]) == {
        "reminder_event_id",
        "reminder_id",
        "title",
        "severity",
        "approved_text",
    }
    for frame in ir_snap:
        assert_ir_frame(frame)
    for frame in ex_snap:
        assert_exec_frame(frame)
    heartbeat = session.heartbeat("exec")
    assert heartbeat["data"] == {} and heartbeat["seq"] == ex_snap[0]["seq"]


def test_snapshot_before_any_event_uses_seq_zero():
    adapters, settings = ingested()
    session, *_ = new_session(retrieve=FakeRetrieve(), store=adapters.store, settings=settings)
    (state,) = session.snapshot("exec")
    assert state["seq"] == 0 and state["data"]["status"] == "created"


def test_reminder_cards_leave_the_ipad_with_the_next_display_or_a_clear():
    session, collector, speaker, _ = started("ir", [("FQ-001", 0.9)], [("FQ-002", 0.9)])
    speaker.ask("What about the EPS outlook?")
    ir(session, "Q-1", 0)
    (reminder,) = [f["data"] for f in collector.stream("ir") if f["type"] == "reminder.triggered"]
    session.show_reminder(reminder["reminder_event_id"], "IR", "IR Demo")
    assert [f["type"] for f in session.snapshot("exec")][-1] == "reminder.triggered"
    speaker.ask("And revenue?", "AN-2")
    ir(session, "Q-2", 0)
    assert "reminder.triggered" not in [f["type"] for f in session.snapshot("exec")]


def test_show_reminder_is_idempotent_and_unknown_reminders_are_404():
    session, collector, speaker, _ = started("ir", [("FQ-001", 0.9)])
    speaker.ask("What about the EPS outlook?")
    reject(lambda: session.show_reminder("R-99", "IR", "IR Demo"), 404, "unknown_reminder")
    session.show_reminder("R-1", "IR", "IR Demo")
    mark = collector.mark()
    session.show_reminder("R-1", "IR", "IR Demo")
    assert collector.frames[mark:] == []
    assert collector.types("exec").count("reminder.triggered") == 1


def test_render_ack_counts_once_per_display():
    session, collector, speaker, clock = started("ir", [("FQ-001", 0.9)])
    speaker.ask()
    ir(session, "Q-1", 0)
    clock.advance(0.2)
    session.ack(1)
    session.ack(1)
    session.ack(7)
    samples = [
        f["data"]
        for f in collector.stream("ir")
        if f["type"] == "latency.sample" and f["data"]["stage"] == "exec_render_ms"
    ]
    assert samples == [
        {"stage": "exec_render_ms", "value_ms": 200, "question_id": "Q-1", "part": 0, "display_id": 1}
    ]


def test_ending_the_session_clears_the_ipad():
    session, collector, speaker, _ = started("ir", [("FQ-001", 0.9)])
    speaker.ask()
    ir(session, "Q-1", 0)
    session.stop()
    assert _ipad(collector.stream("exec")) == (None, None)
    assert "exec.display" not in [f["type"] for f in session.snapshot("exec")]
