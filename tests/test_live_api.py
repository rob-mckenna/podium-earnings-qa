"""M6 S3: the live REST and WebSocket transport (§7 "Live contract", frozen in S0 #75).

Scripted sessions replay on a virtual clock through the real routes and sockets (mock mode), so every frame a
browser receives is checked against the contract schemas, and the Executive stream against the per-role
allow-list (#61): nothing display-bearing before a human confirm, no IR-only events or fields, no transcript
or internal text.
"""

from __future__ import annotations

import asyncio
import functools
import inspect
import json
import logging
import time
from contextlib import contextmanager
from typing import Any

import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from app import ws_guard
from app.live.clock import VirtualClock
from app.live.session import LiveSession
from app.main import create_app
from tests.conftest import DATA_DIR, make_settings
from tests.live_fakes import (
    FakeRetrieve,
    assert_exec_frame,
    assert_gap_free,
    assert_ir_frame,
    ingested,
    projected,
)
from tests.test_live_contract import errors

SCRIPT = json.loads((DATA_DIR / "live_simulation_script.json").read_text(encoding="utf-8"))
IR_ONLY_KEYS = {"guard_swapped", "picked_block_id", "confidence", "alternatives", "low_retrieval_support"}
EXEC_TYPES = {"session.state", "exec.display", "reminder.triggered", "heartbeat"}


@contextmanager
def live_app(retrieve: Any = None, **overrides: Any):
    """One app and one TestClient portal (so the runner task and the sockets share one loop)."""
    values = {"live_viewers_coalesce_ms": 0, "ws_heartbeat_s": 0, **overrides}
    settings = make_settings(**values)
    app = create_app(settings)
    adapters, _ = ingested()
    app.state.adapters = adapters
    app.state.live_clock = VirtualClock()
    if retrieve is not None:
        app.state.live_retrieve = retrieve
    with TestClient(app, headers={"X-Mock-Role": "IR", "Origin": "http://testserver"}) as client:
        yield client


def as_role(role: str) -> dict[str, str]:
    return {"X-Mock-Role": role}


def create(client: TestClient, **body: Any) -> dict[str, Any]:
    r = client.post("/api/live/sessions", json={"source": "script", "script_id": "SIM-A", **body})
    assert r.status_code == 201, r.text
    return r.json()


def recv_until(ws: Any, pred: Any, limit: int = 5000) -> list[dict[str, Any]]:
    frames = []
    for _ in range(limit):
        frame = ws.receive_json()
        frames.append(frame)
        if pred(frame):
            return frames
    raise AssertionError("expected frame never arrived")


def status_is(status: str) -> Any:
    return lambda f: f["type"] == "session.state" and f["data"]["status"] == status


def drain_to_close(ws: Any) -> tuple[list[dict[str, Any]], int, str]:
    frames = []
    while True:
        try:
            frames.append(ws.receive_json())
        except WebSocketDisconnect as exc:
            return frames, exc.code, exc.reason


def close_code(client: TestClient, url: str, **kw: Any) -> tuple[int, str]:
    with client.websocket_connect(url, **kw) as ws, pytest.raises(WebSocketDisconnect) as exc:
        ws.receive_json()
    return exc.value.code, exc.value.reason


def first_proposed(frames: list[dict[str, Any]]) -> dict[str, Any]:
    return next(
        f["data"]
        for f in frames
        if f["type"] == "candidates.updated" and not f["data"]["result"]["abstained"]
    )


# --------------------------------------------------------------------------- end to end, role filter (#61)


@pytest.mark.parametrize("script_id", ["SIM-A", "SIM-B"])
def test_exec_stream_carries_only_allowed_frames_and_nothing_before_a_human_confirm(script_id):
    adapters, _ = ingested()
    internal = [t for texts in adapters.store._internal.values() for t in texts]
    transcript = [g["text"] for s in SCRIPT["sessions"] if s["id"] == script_id for g in s["segments"]]
    with live_app() as client:
        sid = create(client, script_id=script_id)["session_id"]
        with (
            client.websocket_connect(f"/ws/live/{sid}?role=ir") as ir,
            client.websocket_connect(f"/ws/live/{sid}?role=exec", headers=as_role("Executive")) as ex,
        ):
            assert client.post(f"/api/live/sessions/{sid}/start").json() == {}
            ir_frames = recv_until(ir, status_is("stopped"))
            proposal = first_proposed(ir_frames)
            r = client.post(
                f"/api/live/sessions/{sid}/select",
                json={
                    "question_id": proposal["question_id"],
                    "part": proposal["part"],
                    "block_id": None,
                    "action": "confirm",
                },
            )
            assert r.status_code == 200 and r.json() == {"display_id": 1}
            ir_frames += recv_until(ir, lambda f: f["type"] == "tracker.updated")
            assert client.post(f"/api/live/sessions/{sid}/stop").json() == {}
            ir_rest, ir_code, ir_reason = drain_to_close(ir)
            ex_frames, ex_code, ex_reason = drain_to_close(ex)
    ir_frames += ir_rest
    assert (ir_code, ir_reason) == (ex_code, ex_reason) == (1000, "session_ended")

    for frame in ir_frames:
        assert frame["session_id"] == sid
        assert_ir_frame(frame)
    for frame in ex_frames:
        assert frame["session_id"] == sid
        assert_exec_frame(frame)
    assert {f["type"] for f in ex_frames} <= EXEC_TYPES
    # §7 question.closed: one per detected question on the IR socket, never on the Executive socket.
    closed = [f["data"]["question_id"] for f in ir_frames if f["type"] == "question.closed"]
    assert closed and closed == [
        f["data"]["question_id"] for f in ir_frames if f["type"] == "question.detected"
    ]
    assert "question.closed" not in {f["type"] for f in ex_frames}
    exec_text = json.dumps(ex_frames)
    for key in IR_ONLY_KEYS:
        assert f'"{key}"' not in exec_text, key
    for text in internal + transcript:
        assert text not in exec_text
    assert "offline" not in exec_text

    # Broadcasts (after each socket's snapshot) are gap free and the exec stream is the IR projection.
    ir_live = [f for f in ir_frames if f["seq"] > ir_frames[0]["seq"]]
    assert_gap_free([f for f in ir_live if f["type"] != "heartbeat"])
    ex_live = [f for f in ex_frames if f["seq"] > ex_frames[0]["seq"]]
    assert_gap_free(ex_live)
    assert [{"type": f["type"], "data": f["data"]} for f in ex_live] == projected(ir_live)

    displays = [f for f in ex_frames if f["type"] == "exec.display"]
    assert [d["data"]["display_id"] for d in displays] == [1], "only the one confirm reaches the iPad"
    assert displays[0]["data"]["block_id"] == proposal["result"]["match"]["block_id"]
    before = ex_frames[: ex_frames.index(displays[0])]
    assert all(f["data"]["display"]["status"] in {"none"} for f in before if f["type"] == "session.state")


def test_exec_view_text_is_the_approved_block_verbatim_and_never_internal():
    adapters, _ = ingested()
    with live_app() as client:
        r = client.get("/api/blocks/FQ-001", headers=as_role("Executive"))
    assert r.status_code == 200
    block = r.json()
    assert block["answer_bullets"] == adapters.store.get_block("FQ-001")["answer_bullets"]
    assert "internal_notes" not in block
    for text in adapters.store._internal["FQ-001"]:
        assert text not in json.dumps(block)


def test_an_ir_principal_previewing_role_exec_gets_the_filtered_stream():
    with live_app() as client:
        sid = create(client)["session_id"]
        with (
            client.websocket_connect(f"/ws/live/{sid}?role=exec") as ex,
            client.websocket_connect(f"/ws/live/{sid}?role=ir") as ir,
        ):
            client.post(f"/api/live/sessions/{sid}/start")
            recv_until(ir, status_is("stopped"))
            client.post(f"/api/live/sessions/{sid}/stop")
            frames, code, _ = drain_to_close(ex)
    assert code == 1000
    assert [f["type"] for f in frames] == ["session.state"] * len(frames)
    for frame in frames:
        assert_exec_frame(frame)


def test_select_reads_no_model_and_writes_one_audit_row_per_action(monkeypatch):
    adapters, _ = ingested()
    with live_app() as client:
        sid = create(client)["session_id"]
        with client.websocket_connect(f"/ws/live/{sid}?role=ir") as ir:
            client.post(f"/api/live/sessions/{sid}/start")
            frames = recv_until(ir, status_is("stopped"))
            calls = []
            monkeypatch.setattr(adapters.picker, "pick", lambda *a, **k: calls.append("pick"))
            monkeypatch.setattr(adapters.splitter, "split", lambda *a, **k: calls.append("split"))
            p = first_proposed(frames)
            base = {"question_id": p["question_id"], "part": p["part"]}
            sel = f"/api/live/sessions/{sid}/select"
            assert client.post(sel, json={**base, "block_id": None, "action": "confirm"}).json() == {
                "display_id": 1
            }
            # Idempotent re-confirm: same display, no row.
            assert client.post(sel, json={**base, "block_id": None, "action": "confirm"}).json() == {
                "display_id": 1
            }
            assert client.post(sel, json={**base, "block_id": "FQ-002", "action": "override"}).json() == {
                "display_id": 2
            }
            assert client.post(sel, json={**base, "block_id": None, "action": "offline"}).json() == {
                "display_id": None
            }
            stale = client.post(sel, json={**base, "block_id": None, "action": "clear"})
            assert stale.status_code == 409 and stale.json() == {"detail": "question_closed"}
            r = client.get(f"/api/live/sessions/{sid}/audit")
    assert calls == []
    body = r.json()
    assert set(body) == {"rows", "audit_write_failures"} and body["audit_write_failures"] == 0
    rows = body["rows"]
    assert [row["action"] for row in rows] == ["confirm", "override", "offline"]
    assert all("actor_oid" not in row for row in rows)
    assert {row["actor_role"] for row in rows} == {"IR"} and rows[0]["actor_name"] == "Mock IR"
    assert [row["display_id"] for row in rows] == [1, 2, None]


def test_gate_exec_executive_confirms_blind_and_gate_ir_forbids_the_executive():
    with live_app() as client:
        ir_sid = create(client)["session_id"]
        ex_sid = create(client, gate="exec")["session_id"]
        for sid in (ir_sid, ex_sid):
            with client.websocket_connect(f"/ws/live/{sid}?role=ir") as ir:
                client.post(f"/api/live/sessions/{sid}/start")
                frames = recv_until(ir, status_is("stopped"))
            p = first_proposed(frames)
            body = {"question_id": p["question_id"], "part": p["part"], "block_id": None, "action": "confirm"}
            r = client.post(f"/api/live/sessions/{sid}/select", json=body, headers=as_role("Executive"))
            if sid == ir_sid:
                assert r.status_code == 403 and r.json() == {"detail": "forbidden"}
            else:
                assert r.status_code == 200 and r.json() == {"display_id": 1}
                named = client.post(
                    f"/api/live/sessions/{sid}/select",
                    json={**body, "block_id": p["result"]["match"]["block_id"]},
                    headers=as_role("Executive"),
                )
                assert named.status_code == 403, "blind confirm: an Executive never names the block"


def test_exec_ack_records_render_latency_once_and_stale_acks_are_ignored():
    with live_app() as client:
        sid = create(client)["session_id"]
        with (
            client.websocket_connect(f"/ws/live/{sid}?role=ir") as ir,
            client.websocket_connect(f"/ws/live/{sid}?role=exec", headers=as_role("Executive")) as ex,
        ):
            client.post(f"/api/live/sessions/{sid}/start")
            p = first_proposed(recv_until(ir, status_is("stopped")))
            body = {"question_id": p["question_id"], "part": p["part"], "block_id": None, "action": "confirm"}
            client.post(f"/api/live/sessions/{sid}/select", json=body)
            recv_until(ex, lambda f: f["type"] == "exec.display")
            for display_id in (1, 1, 7):
                ex.send_json({"type": "ack", "display_id": display_id})
            client.post(f"/api/live/sessions/{sid}/stop")
            frames, _, _ = drain_to_close(ir)
            _, code, _ = drain_to_close(ex)
    assert code == 1000, "a stale or duplicate ack is ignored, not closed 1008"
    samples = [f for f in frames if f["type"] == "latency.sample" and f["data"]["stage"] == "exec_render_ms"]
    assert len(samples) == 1 and samples[0]["data"]["display_id"] == 1


# --------------------------------------------------------------------------- REST roles and errors


def test_controls_are_ir_admin_only_and_unknown_sessions_are_404_first():
    with live_app() as client:
        r = client.post("/api/live/sessions", json={"source": "script"}, headers=as_role("Executive"))
        assert r.status_code == 403 and r.json() == {"detail": "forbidden"}
        admin = client.post("/api/live/sessions", json={"source": "script"}, headers=as_role("Admin"))
        assert admin.status_code == 201
        sid = admin.json()["session_id"]
        routes = [
            ("post", "start", None),
            ("post", "stop", None),
            ("post", "turn", {"speaker_role": "analyst"}),
            ("post", "reminders/R-1/show", None),
            ("get", "tracker", None),
            ("get", "audit", None),
        ]
        for method, path, body in routes:
            kw = {"json": body} if body is not None else {}
            missing = getattr(client, method)(
                f"/api/live/sessions/nope/{path}", headers=as_role("Executive"), **kw
            )
            assert missing.status_code == 404 and missing.json() == {"detail": "session_not_found"}, path
            denied = getattr(client, method)(
                f"/api/live/sessions/{sid}/{path}", headers=as_role("Executive"), **kw
            )
            assert denied.status_code == 403 and denied.json() == {"detail": "forbidden"}, path
        body = {"question_id": "Q-1", "part": 0, "block_id": None, "action": "confirm"}
        missing = client.post("/api/live/sessions/nope/select", json=body, headers=as_role("Executive"))
        assert missing.json() == {"detail": "session_not_found"}
        not_active = client.post(f"/api/live/sessions/{sid}/select", json=body)
        assert not_active.status_code == 409 and not_active.json() == {"detail": "session_not_active"}
        client.app.state.live_retrieve = FakeRetrieve()
        mic = client.post("/api/live/sessions", json={"source": "microphone"}).json()["session_id"]
        client.post(f"/api/live/sessions/{mic}/start")
        unknown = client.post(f"/api/live/sessions/{mic}/reminders/R-9/show")
        assert unknown.status_code == 404 and unknown.json() == {"detail": "unknown_reminder"}
        for detail in (missing, not_active, unknown):
            assert errors(detail.json(), "live.error.json") == []


def test_executive_non_confirm_select_is_forbidden_in_the_route_before_the_session(monkeypatch):
    """Lead B2 (D11, Security S3 condition 3): the route rejects an Executive's override, clear, offline,
    named confirm or gate=ir confirm with 403 before the request reaches the session's control executor."""
    calls = []
    real = LiveSession.select
    monkeypatch.setattr(LiveSession, "select", lambda self, *a: calls.append(a) or real(self, *a))
    with live_app() as client:
        ex_sid = create(client, gate="exec")["session_id"]
        ir_sid = create(client)["session_id"]
        exec_headers = as_role("Executive")
        base = {"question_id": "Q-1", "part": 0}
        missing = client.post(
            "/api/live/sessions/nope/select",
            json={**base, "block_id": None, "action": "clear"},
            headers=exec_headers,
        )
        assert missing.status_code == 404 and missing.json() == {"detail": "session_not_found"}
        for sid, body in (
            (ex_sid, {**base, "block_id": "FQ-001", "action": "override"}),
            (ex_sid, {**base, "block_id": None, "action": "clear"}),
            (ex_sid, {**base, "block_id": None, "action": "offline"}),
            (ex_sid, {**base, "block_id": "FQ-001", "action": "confirm"}),
            (ir_sid, {**base, "block_id": None, "action": "confirm"}),
        ):
            r = client.post(f"/api/live/sessions/{sid}/select", json=body, headers=exec_headers)
            assert r.status_code == 403 and r.json() == {"detail": "forbidden"}, body
        assert calls == [], "rejected in the route, never queued on the control executor"
        blind = client.post(
            f"/api/live/sessions/{ex_sid}/select",
            json={**base, "block_id": None, "action": "confirm"},
            headers=exec_headers,
        )
        assert blind.json() == {"detail": "session_not_active"} and len(calls) == 1, (
            "a blind confirm goes through"
        )


def test_select_is_rate_limited_per_user_per_session():
    """Rob, S3: 429 `rate_limited` over LIVE_SELECT_MAX_PER_S (burst twice that), one budget per user (OID)
    per session, checked in the route before the session (a not-started session answers 409 when allowed)."""
    with live_app(live_select_max_per_s=1) as client:
        clock = client.app.state.live_clock
        sid = create(client)["session_id"]
        other_sid = create(client)["session_id"]
        body = {"question_id": "Q-1", "part": 0, "block_id": None, "action": "confirm"}

        def select(session_id: str, role: str = "IR") -> tuple[int, str]:
            r = client.post(f"/api/live/sessions/{session_id}/select", json=body, headers=as_role(role))
            return r.status_code, r.json()["detail"]

        under = (409, "session_not_active")
        assert [select(sid), select(sid)] == [under, under], "the burst (2) is allowed"
        over = client.post(f"/api/live/sessions/{sid}/select", json=body)
        assert over.status_code == 429 and over.json() == {"detail": "rate_limited"}
        assert errors(over.json(), "live.error.json") == []
        assert select(sid, "Admin") == under, "another user in the same session has their own budget"
        assert select(other_sid) == under, "the same user in another session has their own budget"
        clock.advance(1)
        assert [select(sid), select(sid)] == [under, (429, "rate_limited")], "one token per second refills"


def test_no_live_session_call_runs_on_the_event_loop(monkeypatch):
    """Security S3 condition 1 (Lead B1): every public `LiveSession` call, including the socket teardown's
    unsubscribe after the session has ended, runs off the event loop."""
    on_loop: list[str] = []

    def probe(name: str, fn: Any) -> Any:
        @functools.wraps(fn)
        def wrapper(*args: Any, **kw: Any) -> Any:
            try:
                asyncio.get_running_loop()
            except RuntimeError:
                pass
            else:
                on_loop.append(name)
            return fn(*args, **kw)

        return wrapper

    for name, attr in list(vars(LiveSession).items()):
        if not name.startswith("_") and inspect.isfunction(attr):
            monkeypatch.setattr(LiveSession, name, probe(name, attr))
    with live_app() as client:
        sid = create(client)["session_id"]
        session = client.app.state.live[sid].session
        with (
            client.websocket_connect(f"/ws/live/{sid}?role=ir") as ir,
            client.websocket_connect(f"/ws/live/{sid}?role=exec", headers=as_role("Executive")) as ex,
        ):
            client.post(f"/api/live/sessions/{sid}/start")
            p = first_proposed(recv_until(ir, status_is("stopped")))
            body = {"question_id": p["question_id"], "part": p["part"], "block_id": None, "action": "confirm"}
            assert client.post(f"/api/live/sessions/{sid}/select", json=body).status_code == 200
            recv_until(ex, lambda f: f["type"] == "exec.display")
            ex.send_json({"type": "ack", "display_id": 1})
            assert client.get(f"/api/live/sessions/{sid}/tracker").status_code == 200
            client.post(f"/api/live/sessions/{sid}/stop")
            drain_to_close(ir)
            drain_to_close(ex)
        deadline = time.monotonic() + 5
        while session._subscribers and time.monotonic() < deadline:
            time.sleep(0.01)
    assert on_loop == []
    assert session._subscribers == [], "both sockets still unsubscribe after the session ended"


def test_create_returns_the_contract_fields_and_validates_the_body():
    with live_app() as client:
        out = create(client, gate="exec", speed=2)
        sid = out["session_id"]
        assert out == {
            "session_id": sid,
            "status": "created",
            "source": "script",
            "script_id": "SIM-A",
            "speed": 2,
            "gate": "exec",
            "ws_url": f"/ws/live/{sid}?role=ir",
            "exec_ws_url": f"/ws/live/{sid}?role=exec",
            "exec_link": f"/static/live-exec.html#session={sid}",
        }
        assert client.post("/api/live/sessions", json={"source": "script"}).json()["gate"] == "ir"
        for bad in (
            {"source": "script", "script_id": "SIM-Z"},
            {"source": "script", "speed": 3},
            {"source": "script", "gate": "both"},
            {"source": "script", "extra": 1},
            {"source": "microphone", "script_id": "SIM-A"},
        ):
            r = client.post("/api/live/sessions", json=bad)
            assert r.status_code == 422 and isinstance(r.json()["detail"], list), bad
        mic = client.post("/api/live/sessions", json={"source": "microphone"}).json()
        assert (mic["source"], mic["script_id"]) == ("microphone", None)


def test_start_twice_is_409_and_turn_emits_turn_updated():
    with live_app(retrieve=FakeRetrieve()) as client:
        sid = client.post("/api/live/sessions", json={"source": "microphone"}).json()["session_id"]
        with client.websocket_connect(f"/ws/live/{sid}?role=ir") as ir:
            assert client.post(f"/api/live/sessions/{sid}/start").status_code == 200
            again = client.post(f"/api/live/sessions/{sid}/start")
            assert again.status_code == 409 and again.json() == {"detail": "session_not_active"}
            r = client.post(f"/api/live/sessions/{sid}/turn", json={"speaker_role": "executive"})
            assert r.json() == {}
            turn = recv_until(ir, lambda f: f["type"] == "turn.updated")[-1]
            assert turn["data"]["source"] == "ir_button" and turn["data"]["speaker_role"] == "executive"
            assert client.get(f"/api/live/sessions/{sid}/tracker").json() == {"questions": []}


# --------------------------------------------------------------------------- WebSocket guard and caps


def test_ws_refusals_close_with_the_contract_codes():
    with live_app() as client:
        sid = create(client)["session_id"]
        assert close_code(client, f"/ws/live/{sid}?role=ir", headers=as_role("Executive")) == (
            1008,
            "session_unavailable",
        )
        assert close_code(client, f"/ws/live/{sid}?role=both") == (1008, "session_unavailable")
        assert close_code(client, f"/ws/live/{sid}") == (1008, "session_unavailable")
        assert close_code(client, "/ws/live/nope?role=ir") == (1008, "session_unavailable")
        assert close_code(client, f"/ws/live/{sid}?role=ir", headers={"Origin": "https://evil.example"}) == (
            1008,
            "session_unavailable",
        )
        client.post(f"/api/live/sessions/{sid}/stop")
        assert close_code(client, f"/ws/live/{sid}?role=exec") == (1008, "session_unavailable")


@pytest.mark.parametrize(
    ("stream", "frame", "code"),
    [
        ("ir", {"type": "ack", "display_id": 1}, 1008),
        ("exec", {"type": "ack", "display_id": 0}, 1008),
        ("exec", {"type": "ack", "display_id": True}, 1008),
        ("exec", {"type": "ack", "display_id": 1, "x": 1}, 1008),
        ("exec", {"type": "select"}, 1008),
        ("exec", {"type": "ack", "display_id": 1, "pad": "x" * 5000}, 1009),
    ],
)
def test_inbound_frames_other_than_a_valid_ack_close_the_socket(stream, frame, code):
    with live_app() as client:
        sid = create(client)["session_id"]
        with client.websocket_connect(f"/ws/live/{sid}?role={stream}") as ws:
            recv_until(ws, lambda f: f["type"] == "session.state")
            ws.send_text(json.dumps(frame))
            _, got, _ = drain_to_close(ws)
    assert got == code


def test_inbound_rate_over_the_live_cap_closes_1013():
    with live_app() as client:
        sid = create(client)["session_id"]
        with client.websocket_connect(f"/ws/live/{sid}?role=exec") as ws:
            ws.receive_json()
            for _ in range(40):
                ws.send_json({"type": "ack", "display_id": 1})
            _, code, reason = drain_to_close(ws)
    assert (code, reason) == (1013, "rate_limited")


def test_socket_caps_reserve_ir_slots_and_refusals_are_held_off(monkeypatch):
    now = [100.0]
    monkeypatch.setattr(ws_guard, "_monotonic", lambda: now[0])
    with live_app(live_max_viewers=4, live_ir_reserved_viewers=2) as client:
        sid = create(client)["session_id"]
        url = f"/ws/live/{sid}?role="
        with (
            client.websocket_connect(url + "exec", headers=as_role("Executive")) as a,
            client.websocket_connect(url + "exec", headers=as_role("Executive")) as b,
        ):
            a.receive_json(), b.receive_json()
            # 2 open = LIVE_MAX_VIEWERS - LIVE_IR_RESERVED_VIEWERS: role=exec is refused ...
            assert close_code(client, url + "exec", headers=as_role("Admin")) == (1013, "rate_limited")
            # ... and the refused user is held off for RECONNECT_MIN_S, even on role=ir which has room.
            assert close_code(client, url + "ir", headers=as_role("Admin")) == (1013, "rate_limited")
            now[0] += ws_guard.RECONNECT_MIN_S
            with (
                client.websocket_connect(url + "ir", headers=as_role("Admin")) as c,
                client.websocket_connect(url + "ir") as d,
            ):
                c.receive_json(), d.receive_json()
                # 4 open = LIVE_MAX_VIEWERS: even role=ir is refused.
                assert close_code(client, url + "ir") == (1013, "rate_limited")


def test_per_user_socket_cap():
    with live_app(live_max_sockets_per_user=2) as client:
        sid = create(client)["session_id"]
        url = f"/ws/live/{sid}?role=exec"
        with client.websocket_connect(url) as a, client.websocket_connect(url) as b:
            a.receive_json(), b.receive_json()
            assert close_code(client, url) == (1013, "rate_limited")
            with client.websocket_connect(url, headers=as_role("Executive")) as other_user:
                assert other_user.receive_json()["type"] == "session.state"


def test_a_full_socket_queue_closes_1013(monkeypatch):
    """A client that reads slower than the session publishes is closed, never buffered without bound."""
    monkeypatch.setattr("app.live.transport.QUEUE_MAX", 4)
    send_json = ws_guard.GuardedSocket.send_json

    async def slow_send(self, data):
        await asyncio.sleep(0.05)
        await send_json(self, data)

    monkeypatch.setattr(ws_guard.GuardedSocket, "send_json", slow_send)
    with live_app() as client:
        sid = create(client)["session_id"]
        with client.websocket_connect(f"/ws/live/{sid}?role=ir") as ws:
            client.post(f"/api/live/sessions/{sid}/start")
            _, code, reason = drain_to_close(ws)
    assert (code, reason) == (1013, "rate_limited")


# --------------------------------------------------------------------------- snapshots, viewers, heartbeat


def test_connect_snapshot_order_and_seq_and_viewers_without_object_ids():
    with live_app() as client:
        sid = create(client)["session_id"]
        with client.websocket_connect(f"/ws/live/{sid}?role=exec", headers=as_role("Executive")) as ex:
            ex_snap = ex.receive_json()
            with client.websocket_connect(f"/ws/live/{sid}?role=ir") as ir:
                snap = [ir.receive_json() for _ in range(3)]
                assert [f["type"] for f in snap] == ["session.state", "viewers.updated", "tracker.updated"]
                assert len({f["seq"] for f in snap}) == 1
                for frame in snap:
                    assert_ir_frame(frame)
                viewers = snap[1]["data"]["viewers"]
                assert [(v["connection_id"], v["role"], v["stream"]) for v in viewers] == [
                    ("C-1", "Executive", "exec"),
                    ("C-2", "IR", "ir"),
                ]
                assert "oid" not in json.dumps(viewers)
                update = recv_until(ir, lambda f: f["type"] == "viewers.updated")[-1]
                assert update["seq"] == snap[0]["seq"] + 1 and update["data"]["viewers"] == viewers
    assert ex_snap["type"] == "session.state" and ex_snap["seq"] == 0
    assert_exec_frame(ex_snap)


def test_viewers_updated_is_merged_per_window():
    with live_app(live_viewers_coalesce_ms=1000) as client:
        sid = create(client)["session_id"]
        with client.websocket_connect(f"/ws/live/{sid}?role=ir") as ir:
            [ir.receive_json() for _ in range(3)]
            first = recv_until(ir, lambda f: f["type"] == "viewers.updated")[-1]
            assert len(first["data"]["viewers"]) == 1
            url = f"/ws/live/{sid}?role=exec"
            for _ in range(3):
                with client.websocket_connect(url, headers=as_role("Executive")) as ex:
                    ex.receive_json()
            with client.websocket_connect(url, headers=as_role("Executive")) as ex:
                ex.receive_json()
                frames = recv_until(
                    ir,
                    lambda f: (
                        f["type"] == "viewers.updated"
                        and [v["stream"] for v in f["data"]["viewers"]] == ["ir", "exec"]
                    ),
                )
                updates = [f for f in frames if f["type"] == "viewers.updated"]
                # 4 connects + 3 disconnects inside about one window become at most two events.
                assert len(updates) <= 2, [u["data"]["viewers"] for u in updates]
    adapters, _ = ingested()
    stored = [e for e in adapters.store.list_live_events(sid) if e["type"] == "viewers.updated"]
    assert len(stored) <= 3


def test_heartbeat_is_enveloped_and_repeats_the_stream_seq():
    with live_app(ws_heartbeat_s=0.05) as client:
        sid = create(client)["session_id"]
        with client.websocket_connect(f"/ws/live/{sid}?role=exec") as ex:
            snap = ex.receive_json()
            beat = recv_until(ex, lambda f: f["type"] == "heartbeat")[-1]
    assert beat["data"] == {} and beat["seq"] == snap["seq"] and beat["session_id"] == sid
    assert_exec_frame(beat)


# --------------------------------------------------------------------------- persistence and logs (D8)


def test_partials_are_stored_but_no_transcript_or_internal_text_is_logged(caplog):
    adapters, _ = ingested()
    internal = [t for texts in adapters.store._internal.values() for t in texts]
    transcript = [g["text"] for s in SCRIPT["sessions"] for g in s["segments"]]
    caplog.set_level(logging.DEBUG)
    with live_app() as client:
        sid = create(client, script_id="SIM-B", speed=2)["session_id"]
        with client.websocket_connect(f"/ws/live/{sid}?role=ir") as ir:
            client.post(f"/api/live/sessions/{sid}/start")
            recv_until(ir, status_is("stopped"))
            ir.send_json({"type": "ack", "display_id": 1})  # unexpected on role=ir: an error path
            drain_to_close(ir)
        client.post(f"/api/live/sessions/{sid}/stop")
    stored = adapters.store.list_live_events(sid)
    assert any(e["type"] == "transcript.partial" for e in stored), "D8: partials are stored"
    logged = "\n".join(r.getMessage() for r in caplog.records if r.name.startswith("app"))
    assert sid not in logged
    for text in transcript + internal:
        assert text[:40] not in logged


def test_an_answer_that_lands_after_the_session_ended_is_dropped():
    import threading

    gate = threading.Event()

    class SlowRetrieve(FakeRetrieve):
        def __call__(self, *args: Any, **kw: Any):
            self.entered = True
            gate.wait(5)
            return super().__call__(*args, **kw)

    retrieve = SlowRetrieve([("FQ-001", 0.9)])
    with live_app(retrieve=retrieve) as client:
        sid = create(client)["session_id"]
        with client.websocket_connect(f"/ws/live/{sid}?role=ir") as ir:
            client.post(f"/api/live/sessions/{sid}/start")
            deadline = time.monotonic() + 5
            while not getattr(retrieve, "entered", False) and time.monotonic() < deadline:
                time.sleep(0.01)
            assert getattr(retrieve, "entered", False), "the first question reached retrieval"
            assert client.post(f"/api/live/sessions/{sid}/stop").json() == {}
            gate.set()
            frames, code, _ = drain_to_close(ir)
    assert code == 1000
    assert not [f for f in frames if f["type"] in {"question.detected", "candidates.updated"}]
    adapters, _ = ingested()
    stored = {e["type"] for e in adapters.store.list_live_events(sid)}
    assert "question.detected" not in stored
