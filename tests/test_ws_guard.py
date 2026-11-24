"""M6 S1: shared WebSocket guard (app.ws_guard) — #37 S1/S4/S7, #60.

Close codes: 1008 `session_unavailable` (origin, identity, role, owner), 1009 `too_big`, 1013 `rate_limited`.
"""

from __future__ import annotations

import asyncio
import base64
import random
from types import SimpleNamespace

import pytest
from fastapi import FastAPI, WebSocket
from fastapi.testclient import TestClient
from starlette.websockets import WebSocket as StarletteWebSocket
from starlette.websockets import WebSocketDisconnect

from app import ws_guard
from tests.conftest import client_for, make_settings
from tests.test_auth import principal_header
from tests.test_rehearsal_api import ANSWERS, create, frames_until

ORIGIN = "http://testserver"


@pytest.fixture
def make_client(ingested):
    adapters, _ = ingested

    def build(**settings_kw):
        client = client_for(adapters, make_settings(**settings_kw), "Executive")
        client.app.state.rehearsal_rng = random.Random(0)
        return client, adapters

    return build


def guard_app(roles=("IR", "Admin"), headers=None, **settings_kw):
    """A minimal app with one guarded echo socket; returns (client, seen frames, release calls)."""
    app = FastAPI()
    app.state.settings = make_settings(**settings_kw)
    seen: list = []
    released: list = []

    @app.websocket("/ws/t")
    async def echo(ws: WebSocket) -> None:
        principal = await ws_guard.admit(ws, roles)
        if principal is None:
            return
        gs = await ws_guard.accept(ws, release=lambda: released.append(True))
        beat = asyncio.create_task(gs.heartbeat())
        try:
            while True:
                msg = await gs.receive()
                if msg["type"] == "websocket.disconnect":
                    return
                seen.append(msg.get("text") if msg.get("text") is not None else msg.get("bytes"))
                await gs.send_json({"type": "echo", "n": len(seen)})
        finally:
            beat.cancel()

    base = {"Origin": ORIGIN, "X-Mock-Role": "IR"}
    base.update(headers or {})
    return TestClient(app, headers={k: v for k, v in base.items() if v is not None}), seen, released


def closed_with(ws, limit=20) -> WebSocketDisconnect:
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
