"""M6 S1: shared WebSocket guard (app.ws_guard) — #37 S1/S4/S7, #60.

Close codes: 1008 `session_unavailable` (origin, identity, role, owner), 1009 `too_big`, 1013 `rate_limited`.
"""

from __future__ import annotations

import asyncio
import base64
import contextlib
import random
import threading
import time
from types import SimpleNamespace

import pytest
from fastapi import FastAPI, WebSocket
from fastapi.testclient import TestClient
from starlette.websockets import WebSocket as StarletteWebSocket
from starlette.websockets import WebSocketDisconnect

from app import ws_guard
from app.rehearsal import voice_mock
from tests.conftest import client_for, make_settings
from tests.test_auth import principal_header
from tests.test_rehearsal_api import ANSWERS, create, frames_until

ORIGIN = "http://testserver"
END = '{"type": "end"}'
PCM = base64.b64encode(b"\x00\x00" * 480).decode()


@pytest.fixture
def make_client(ingested):
    adapters, _ = ingested

    def build(**settings_kw):
        client = client_for(adapters, make_settings(**settings_kw), "Executive")
        client.app.state.rehearsal_rng = random.Random(0)
        return client, adapters

    return build


@pytest.fixture
def clock(monkeypatch):
    """Freeze the guard's clock (token buckets and reconnect interval); advance it with `clock[0] += s`."""
    now = [1000.0]
    monkeypatch.setattr(ws_guard, "_monotonic", lambda: now[0])
    return now


def guard_app(roles=("IR", "Admin"), headers=None, accept_kw=None, keyed=False, **settings_kw):
    """A minimal app with one guarded echo socket; returns (client, seen frames, release calls).

    `keyed`: rate state is keyed by ("t", "s", user OID), as a route keys it by (endpoint, session, OID).
    """
    app = FastAPI()
    app.state.settings = make_settings(**settings_kw)
    seen: list = []
    released: list = []

    @app.websocket("/ws/t")
    async def echo(ws: WebSocket) -> None:
        principal = await ws_guard.admit(ws, roles)
        if principal is None:
            return
        key = ("t", "s", principal.oid) if keyed else None
        if key is not None and await ws_guard.hold_off(ws, key):
            return
        kw = dict(accept_kw or {})
        if key is not None:
            kw["key"] = key
        gs = await ws_guard.accept(ws, release=lambda: released.append(True), **kw)
        beat = asyncio.create_task(gs.heartbeat())
        try:
            while True:
                msg = await gs.receive()
                if msg["type"] == "websocket.disconnect":
                    return
                if msg.get("text") == END:
                    await gs.close(1000)
                    return
                seen.append(msg.get("text") if msg.get("text") is not None else msg.get("bytes"))
                await gs.send_json({"type": "echo", "n": len(seen)})
        finally:
            beat.cancel()

    base = {"Origin": ORIGIN, "X-Mock-Role": "IR"}
    base.update(headers or {})
    return TestClient(app, headers={k: v for k, v in base.items() if v is not None}), seen, released


def closed_with(ws, limit=20) -> WebSocketDisconnect:
    """Read until the server closes. Sends `end` first, so a socket the guard failed to close ends with 1000
    and the test fails instead of blocking on a receive that never comes."""
    ws.send_text(END)
    for _ in range(limit):
        try:
            ws.receive_json()
        except WebSocketDisconnect as exc:
            return exc
    raise AssertionError("socket was not closed")


# ----------------------------------------------------------------------------- frame size (1009)


def test_oversize_text_frame_closes_1009_and_nothing_after_it_is_read():
    client, seen, _ = guard_app(ws_max_frame_bytes=100)
    with client.websocket_connect("/ws/t") as ws:
        ws.send_text("a")
        assert ws.receive_json() == {"type": "echo", "n": 1}
        ws.send_text("x" * 101)
        ws.send_text("b")
        exc = closed_with(ws)
    assert (exc.code, exc.reason) == (1009, "too_big")
    assert seen == ["a"]


def test_frame_cap_counts_utf8_bytes_and_binary_frames():
    client, seen, _ = guard_app(ws_max_frame_bytes=100)
    with client.websocket_connect("/ws/t") as ws:
        ws.send_text("é" * 50)  # 50 chars, 100 bytes: at the cap
        assert ws.receive_json()["n"] == 1
        ws.send_text("é" * 51)
        assert closed_with(ws).code == 1009
    client, seen, _ = guard_app(ws_max_frame_bytes=100)
    with client.websocket_connect("/ws/t") as ws:
        ws.send_bytes(b"\x00" * 101)
        assert closed_with(ws).code == 1009
    assert seen == []


# ----------------------------------------------------------------------------- rate (1013)


def test_frames_over_the_rate_close_1013():
    client, seen, _ = guard_app(ws_max_frames_per_s=1, ws_frame_burst=2)
    with client.websocket_connect("/ws/t") as ws:
        for _ in range(3):
            ws.send_text("hi")
        assert ws.receive_json()["n"] == 1
        assert ws.receive_json()["n"] == 2
        exc = closed_with(ws)
    assert (exc.code, exc.reason) == (1013, "rate_limited")
    assert len(seen) == 2


def test_bytes_over_the_rate_close_1013():
    client, seen, _ = guard_app(ws_max_frame_bytes=100, ws_max_bytes_per_s=10)
    with client.websocket_connect("/ws/t") as ws:
        ws.send_text("x" * 60)
        assert ws.receive_json()["n"] == 1
        ws.send_text("x" * 60)
        assert closed_with(ws).code == 1013
    assert len(seen) == 1


def test_byte_rate_counts_text_in_utf8_bytes(clock):
    # Security 3: 100 "é" = 100 chars but 200 bytes. The 400-byte bucket takes two such frames, not four.
    client, seen, _ = guard_app(ws_max_frame_bytes=400, ws_max_bytes_per_s=100)
    with client.websocket_connect("/ws/t") as ws:
        for _ in range(3):
            ws.send_text("é" * 100)
        assert ws.receive_json()["n"] == 1
        assert ws.receive_json()["n"] == 2
        exc = closed_with(ws)
    assert (exc.code, exc.reason) == (1013, "rate_limited")
    assert len(seen) == 2


# ----------------------------------------------------------------------------- reconnects keep the rate state


def test_reconnect_after_1013_does_not_get_a_fresh_burst(clock):
    # Security B1: the buckets are keyed by (endpoint, session, OID), so a reconnect carries the debt forward.
    client, seen, _ = guard_app(keyed=True, ws_max_frames_per_s=1, ws_frame_burst=3)
    with client.websocket_connect("/ws/t") as ws:
        for _ in range(4):
            ws.send_text("hi")
        assert [ws.receive_json()["n"] for _ in range(3)] == [1, 2, 3]
        assert closed_with(ws).code == 1013
    with client.websocket_connect("/ws/t") as ws:  # straight back: refused, still retryable (not 1008)
        exc = closed_with(ws)
    assert (exc.code, exc.reason) == (1013, "rate_limited")
    clock[0] += ws_guard.RECONNECT_MIN_S  # one second later: one frame's worth of tokens, not a full burst
    with client.websocket_connect("/ws/t") as ws:
        ws.send_text("a")
        ws.send_text("b")
        assert ws.receive_json()["n"] == 4
        assert closed_with(ws).code == 1013
    assert len(seen) == 4


def test_another_users_socket_does_not_share_rate_state(clock):
    client, _, _ = guard_app(keyed=True, ws_max_frames_per_s=1, ws_frame_burst=1)
    with client.websocket_connect("/ws/t") as ws:
        ws.send_text("a")
        ws.send_text("b")
        assert ws.receive_json()["n"] == 1
        assert closed_with(ws).code == 1013
    other = TestClient(client.app, headers={"Origin": ORIGIN, "X-Mock-Role": "Admin"})
    with other.websocket_connect("/ws/t") as ws:
        ws.send_text("c")
        assert ws.receive_json()["n"] == 2


def test_idle_rate_state_is_dropped_once_it_would_be_full_again(clock):
    client, _, _ = guard_app(keyed=True, ws_max_frames_per_s=1, ws_frame_burst=2)
    with client.websocket_connect("/ws/t") as ws:
        ws.send_text("a")
        assert ws.receive_json()["n"] == 1
    assert len(client.app.state.ws_rate) == 1
    clock[0] += 3600
    other = TestClient(client.app, headers={"Origin": ORIGIN, "X-Mock-Role": "Admin"})
    with other.websocket_connect("/ws/t") as ws:
        ws.send_text("b")
        assert ws.receive_json()["n"] == 2
    assert len(client.app.state.ws_rate) == 1


# ----------------------------------------------------------------------------- per-endpoint caps only lower


def test_endpoint_frame_rate_cap_lowers_the_shared_cap_and_scales_the_burst(clock):
    # Fact Checker R3: 1 frame/s against the shared 50/s keeps the shared 2 s burst window: burst 2, not 100.
    client, seen, _ = guard_app(accept_kw={"max_frames_per_s": 1}, ws_max_frames_per_s=50, ws_frame_burst=100)
    with client.websocket_connect("/ws/t") as ws:
        for _ in range(3):
            ws.send_text("hi")
        assert [ws.receive_json()["n"] for _ in range(2)] == [1, 2]
        assert closed_with(ws).code == 1013
    assert len(seen) == 2


def test_endpoint_caps_cannot_raise_the_shared_caps(clock):
    client, seen, _ = guard_app(
        accept_kw={"max_frames_per_s": 1000, "max_frame_bytes": 10_000},
        ws_max_frames_per_s=1,
        ws_frame_burst=2,
        ws_max_frame_bytes=100,
    )
    with client.websocket_connect("/ws/t") as ws:
        for n in (1, 2):
            ws.send_text("hi")
            assert ws.receive_json()["n"] == n
        clock[0] += 0.01  # the shared 1/s refills 0.01 of a frame; 1000/s would refill 10
        ws.send_text("hi")
        assert closed_with(ws).code == 1013
    client, seen, _ = guard_app(accept_kw={"max_frame_bytes": 10_000}, ws_max_frame_bytes=100)
    with client.websocket_connect("/ws/t") as ws:
        ws.send_text("x" * 101)
        assert closed_with(ws).code == 1009
    assert seen == []


def test_endpoint_frame_size_cap_lowers_the_shared_cap():
    client, seen, _ = guard_app(accept_kw={"max_frame_bytes": 50}, ws_max_frame_bytes=100)
    with client.websocket_connect("/ws/t") as ws:
        ws.send_text("x" * 50)
        assert ws.receive_json()["n"] == 1
        ws.send_text("x" * 51)
        assert closed_with(ws).code == 1009


@pytest.mark.parametrize("kw", [{"max_frames_per_s": 0}, {"max_frames_per_s": -1}, {"max_frame_bytes": 0}])
def test_endpoint_caps_must_be_positive(kw):
    with pytest.raises(ValueError):
        ws_guard.GuardedSocket(SimpleNamespace(), make_settings(), **kw)


# ----------------------------------------------------------------------------- origin, identity, role (1008)


@pytest.mark.parametrize(
    "origin",
    [
        None,
        "https://evil.example",
        "null",
        "http://testserver.evil.example",
        "http://evil.example/testserver",
        "",
    ],
)
def test_missing_or_foreign_origin_closes_1008(origin):
    client, seen, released = guard_app(headers={"Origin": origin})
    with client.websocket_connect("/ws/t") as ws:
        exc = closed_with(ws)
    assert (exc.code, exc.reason) == (1008, "session_unavailable")
    assert seen == [] and released == []


def test_same_host_and_configured_origins_are_allowed():
    for origin, kw in (
        ("https://testserver", {}),
        ("HTTP://TestServer", {}),
        (
            "https://ir.contoso.example",
            {"ws_allowed_origins": "https://ir.contoso.example, https://x.example"},
        ),
        ("https://app.azurewebsites.net", {"website_hostname": "app.azurewebsites.net"}),
    ):
        client, _, _ = guard_app(headers={"Origin": origin}, **kw)
        with client.websocket_connect("/ws/t") as ws:
            ws.send_text("hi")
            assert ws.receive_json()["n"] == 1, origin


def test_plain_http_origin_is_only_allowed_for_mock_or_localhost():
    def fake(origin, host):
        return SimpleNamespace(headers={"origin": origin, "host": host})

    live = make_settings(mock_azure=False, auth_mode="easyauth")
    assert ws_guard.origin_allowed(fake("https://podium.example", "podium.example"), live)
    assert not ws_guard.origin_allowed(fake("http://podium.example", "podium.example"), live)
    assert ws_guard.origin_allowed(fake("http://localhost:8000", "localhost:8000"), live)
    assert not ws_guard.origin_allowed(fake("https://podium.example:444", "podium.example"), live)


def test_website_hostname_is_the_only_same_host_origin_and_host_is_not_trusted():
    # Security 4: on App Service, a matching request Host (DNS rebinding locally) is not enough.
    def fake(origin, host):
        return SimpleNamespace(headers={"origin": origin, "host": host})

    live = make_settings(
        mock_azure=False,
        auth_mode="easyauth",
        website_hostname="podium.azurewebsites.net",
        ws_allowed_origins="https://ir.contoso.example",
    )
    assert ws_guard.origin_allowed(fake("https://podium.azurewebsites.net", "evil.example"), live)
    assert not ws_guard.origin_allowed(fake("https://evil.example", "evil.example"), live)
    assert ws_guard.origin_allowed(fake("https://ir.contoso.example", "evil.example"), live)


def test_matching_host_is_refused_when_website_hostname_is_set():
    client, seen, _ = guard_app(website_hostname="app.azurewebsites.net", ws_heartbeat_s=0.01)
    with client.websocket_connect("/ws/t") as ws:
        exc = closed_with(ws)
    assert (exc.code, exc.reason) == (1008, "session_unavailable")
    assert seen == []


def test_wrong_role_closes_1008_with_a_generic_reason():
    client, seen, released = guard_app(headers={"X-Mock-Role": "Executive"})
    with client.websocket_connect("/ws/t") as ws:
        exc = closed_with(ws)
    assert (exc.code, exc.reason) == (1008, "session_unavailable")
    assert seen == [] and released == []


@pytest.mark.parametrize("header", [None, "not-base64!!", principal_header(roles=())])
def test_easy_auth_missing_bad_or_roleless_principal_closes_1008_generic(header):
    client, _, _ = guard_app(
        auth_mode="easyauth", headers={"X-Mock-Role": None, "X-MS-CLIENT-PRINCIPAL": header}
    )
    with client.websocket_connect("/ws/t") as ws:
        exc = closed_with(ws)
    assert (exc.code, exc.reason) == (1008, "session_unavailable")


def test_easy_auth_principal_with_an_allowed_role_is_admitted():
    client, _, _ = guard_app(
        auth_mode="easyauth",
        headers={"X-Mock-Role": None, "X-MS-CLIENT-PRINCIPAL": principal_header(("IR",))},
    )
    with client.websocket_connect("/ws/t") as ws:
        ws.send_text("hi")
        assert ws.receive_json()["n"] == 1


# ----------------------------------------------------------------------------- accept failure, heartbeat


def test_accept_failure_runs_release_and_propagates(monkeypatch):
    async def boom(self, *a, **kw):
        raise RuntimeError("handshake failed")

    monkeypatch.setattr(StarletteWebSocket, "accept", boom)
    client, _, released = guard_app()
    with pytest.raises(RuntimeError), client.websocket_connect("/ws/t"):
        pass
    assert released == [True]


def test_heartbeat_frames_are_sent_while_idle():
    client, _, _ = guard_app(ws_heartbeat_s=0.05)
    with client.websocket_connect("/ws/t") as ws:
        assert ws.receive_json() == {"type": "heartbeat"}
        assert ws.receive_json() == {"type": "heartbeat"}


@pytest.mark.parametrize(
    "kw",
    [
        {"ws_max_frame_bytes": 0},
        {"ws_max_frames_per_s": 0},
        {"ws_frame_burst": 0},
        {"ws_max_bytes_per_s": 0},
        {"ws_heartbeat_s": -1},
    ],
)
def test_guard_settings_reject_unsafe_values(kw):
    with pytest.raises(ValueError):
        make_settings(**kw)


# ----------------------------------------------------------------------------- rehearsal on the guard


def test_rehearsal_oversize_frame_closes_1009_and_later_frames_are_not_processed(make_client):
    client, adapters = make_client(ws_max_frame_bytes=200_000)
    sid = create(client).json()["session_id"]
    with client.websocket_connect(f"/ws/rehearsal/{sid}") as ws:
        panel = frames_until(ws, "figures.panel")[-1]
        ws.send_json({"type": "text", "text": "x" * 200_001})
        ws.send_json({"type": "text", "text": ANSWERS[panel["block_id"]]})
        exc = closed_with(ws, limit=40)
    assert (exc.code, exc.reason) == (1009, "too_big")
    assert [t["role"] for t in adapters.store.list_rehearsal_turns(sid)] == ["analyst"]


def test_rehearsal_frames_over_the_rate_close_1013(make_client):
    client, _ = make_client(ws_max_frames_per_s=1, ws_frame_burst=2)
    sid = create(client).json()["session_id"]
    pcm = base64.b64encode(b"\x00\x00" * 480).decode()
    with client.websocket_connect(f"/ws/rehearsal/{sid}") as ws:
        frames_until(ws, "figures.panel")
        for _ in range(4):
            ws.send_json({"type": "audio", "data": pcm})
        exc = closed_with(ws, limit=40)
    assert (exc.code, exc.reason) == (1013, "rate_limited")


@pytest.mark.parametrize("origin", [None, "https://evil.example"])
def test_rehearsal_rejects_missing_or_foreign_origin(make_client, origin):
    client, _ = make_client()
    sid = create(client).json()["session_id"]
    headers = {"X-Mock-Role": "Executive", **({"Origin": origin} if origin else {})}
    other = TestClient(client.app, headers=headers)
    with other.websocket_connect(f"/ws/rehearsal/{sid}") as ws:
        exc = closed_with(ws)
    assert (exc.code, exc.reason) == (1008, "session_unavailable")
    assert client.app.state.rehearsals[sid].connected is False
    with client.websocket_connect(f"/ws/rehearsal/{sid}") as ws:
        assert frames_until(ws, "figures.panel")[-1]["block_id"]


def test_rehearsal_roleless_easy_auth_principal_closes_1008_generic(make_client):
    client, _ = make_client(auth_mode="easyauth")
    other = TestClient(
        client.app, headers={"Origin": ORIGIN, "X-MS-CLIENT-PRINCIPAL": principal_header(roles=())}
    )
    with other.websocket_connect("/ws/rehearsal/anything") as ws:
        exc = closed_with(ws)
    assert (exc.code, exc.reason) == (1008, "session_unavailable")


def test_rehearsal_accept_failure_does_not_leave_the_session_connected(make_client, monkeypatch):
    client, _ = make_client()
    sid = create(client).json()["session_id"]
    real_accept = StarletteWebSocket.accept
    calls = {"n": 0}

    async def flaky(self, *a, **kw):
        calls["n"] += 1
        if calls["n"] == 1:
            raise RuntimeError("handshake failed")
        return await real_accept(self, *a, **kw)

    monkeypatch.setattr(StarletteWebSocket, "accept", flaky)
    with pytest.raises(RuntimeError), client.websocket_connect(f"/ws/rehearsal/{sid}"):
        pass
    rs = client.app.state.rehearsals[sid]
    assert rs.connected is False and rs.started is None
    with client.websocket_connect(f"/ws/rehearsal/{sid}") as ws:
        assert frames_until(ws, "figures.panel")[-1]["block_id"]
        ws.send_json({"type": "end"})
        assert frames_until(ws, "session.closed")[-1]["reason"] == "ended"


# ----------------------------------------------------------------------------- rehearsal: resume (Q7)


def _trip_guard(ws, code):
    frames_until(ws, "figures.panel")
    if code == 1009:
        ws.send_json({"type": "text", "text": "x" * 200_001})
    else:
        for _ in range(4):
            ws.send_json({"type": "audio", "data": PCM})
    exc = closed_with(ws, limit=40)
    assert exc.code == code


@pytest.mark.parametrize("code", [1009, 1013])
def test_rehearsal_owner_resumes_after_a_guard_close(make_client, clock, code):
    # Q7 (#7 comment 7124876496): 1009 and 1013 are resumable drops for the owner; only 1008 is terminal.
    client, _ = make_client(ws_max_frame_bytes=200_000, ws_max_frames_per_s=1, ws_frame_burst=2)
    sid = create(client).json()["session_id"]
    with client.websocket_connect(f"/ws/rehearsal/{sid}") as ws:
        _trip_guard(ws, code)
    assert sid in client.app.state.rehearsals
    with client.websocket_connect(f"/ws/rehearsal/{sid}") as ws:  # too soon: retryable, never 1008
        exc = closed_with(ws)
    assert (exc.code, exc.reason) == (1013, "rate_limited")
    assert sid in client.app.state.rehearsals
    clock[0] += ws_guard.RECONNECT_MIN_S
    with client.websocket_connect(f"/ws/rehearsal/{sid}") as ws:
        assert ws.receive_json()["type"] == "session.resumed"
        ws.send_json({"type": "end"})
        assert frames_until(ws, "session.closed", limit=40)[-1]["reason"] == "ended"


def test_rehearsal_reconnect_after_1013_does_not_get_a_fresh_burst(make_client, clock):
    # Security B1 on the route: with fresh buckets the resumed socket would take both frames and end cleanly.
    client, _ = make_client(ws_max_frames_per_s=1, ws_frame_burst=2)
    sid = create(client).json()["session_id"]
    with client.websocket_connect(f"/ws/rehearsal/{sid}") as ws:
        _trip_guard(ws, 1013)
    clock[0] += ws_guard.RECONNECT_MIN_S
    with client.websocket_connect(f"/ws/rehearsal/{sid}") as ws:
        assert ws.receive_json()["type"] == "session.resumed"
        ws.send_json({"type": "audio", "data": PCM})
        ws.send_json({"type": "audio", "data": PCM})
        ws.send_json({"type": "end"})
        exc = closed_with(ws, limit=40)
    assert (exc.code, exc.reason) == (1013, "rate_limited")


def test_rehearsal_fast_reconnect_while_the_old_upstream_closes_is_not_refused_as_busy(
    make_client, clock, monkeypatch
):
    # Security 5: the old connection is released before its upstream close is awaited; until then the owner
    # gets a retryable 1013, never the terminal 1008 the page treats as "cannot be resumed".
    gate = threading.Event()
    closes = []
    real_close = voice_mock.MockVoiceSession.close

    async def slow_first_close(self):
        closes.append(self)
        while closes[0] is self and not gate.is_set():
            await asyncio.sleep(0.01)
        await real_close(self)

    monkeypatch.setattr(voice_mock.MockVoiceSession, "close", slow_first_close)
    client, _ = make_client(ws_max_frames_per_s=1, ws_frame_burst=2)
    sid = create(client).json()["session_id"]
    with contextlib.ExitStack() as stack:
        ws1 = stack.enter_context(client.websocket_connect(f"/ws/rehearsal/{sid}"))
        stack.callback(gate.set)
        _trip_guard(ws1, 1013)
        clock[0] += ws_guard.RECONNECT_MIN_S
        refused = []
        for _ in range(200):
            with client.websocket_connect(f"/ws/rehearsal/{sid}") as ws:
                try:
                    first = ws.receive_json()
                except WebSocketDisconnect as exc:
                    refused.append(exc.code)
                    time.sleep(0.01)
                    continue
                assert first["type"] == "session.resumed"
                assert not gate.is_set()
                break
        else:
            raise AssertionError(f"owner never resumed; refusals {set(refused)}")
    assert set(refused) <= {1013}


def test_rehearsal_reconnect_while_a_guard_closed_socket_still_holds_the_session_is_retryable(
    make_client, clock, monkeypatch
):
    # Security 5: the guard has closed the socket, but the route is still tearing down and holds the session.
    # The owner's reconnect gets a retryable 1013, not the 1008 "busy" the page treats as final.
    gate = threading.Event()
    first = []
    real_events = voice_mock.MockVoiceSession.events

    async def slow_teardown_events(self):
        first.append(self)
        try:
            async for ev in real_events(self):
                yield ev
        except asyncio.CancelledError:
            while first[0] is self and not gate.is_set():
                await asyncio.sleep(0.01)
            raise

    monkeypatch.setattr(voice_mock.MockVoiceSession, "events", slow_teardown_events)
    client, _ = make_client(ws_max_frames_per_s=1, ws_frame_burst=2)
    sid = create(client).json()["session_id"]
    rs = client.app.state.rehearsals[sid]
    with contextlib.ExitStack() as stack:
        ws1 = stack.enter_context(client.websocket_connect(f"/ws/rehearsal/{sid}"))
        stack.callback(gate.set)
        _trip_guard(ws1, 1013)
        clock[0] += ws_guard.RECONNECT_MIN_S
        assert rs.connected is True
        with client.websocket_connect(f"/ws/rehearsal/{sid}") as ws:
            exc = closed_with(ws)
        assert (exc.code, exc.reason) == (1013, "rate_limited")
        gate.set()
        for _ in range(500):
            if not rs.connected:
                break
            time.sleep(0.01)
        with client.websocket_connect(f"/ws/rehearsal/{sid}") as ws:
            assert ws.receive_json()["type"] == "session.resumed"
