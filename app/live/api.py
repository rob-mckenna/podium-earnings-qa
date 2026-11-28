"""Live REST and WebSocket API (M6 S3, SQUAD_BOOTSTRAP.md §7 "Live contract"; frozen in S0 #75).

REST controls go to the session's control executor (`app.live.transport`); `/ws/live/{id}?role=ir|exec` and
the microphone's `/ws/live/{id}/audio` (S4) run on the shared WebSocket guard (`app.ws_guard`). Roles come
only from the validated principal: create, start, stop, turn, show, tracker, audit and audio are IR/Admin;
`/select` is IR/Admin, or an Executive blind confirm on a gate `exec` session (checked in the route and again
inside the session), rate-limited per user per session (429 `rate_limited`). An unknown session is 404
`session_not_found` before any 403.
Nothing here generates text: the Executive gets block IDs only after a human confirm or override.
"""

from __future__ import annotations

import asyncio
import functools
import json
import logging
from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Request, WebSocket
from fastapi.exceptions import RequestValidationError
from pydantic import BaseModel, ConfigDict, Field
from starlette.websockets import WebSocketDisconnect

from app import ws_guard
from app.auth import Principal, get_principal
from app.live.clock import RealClock
from app.live.mic import make_diarizer, make_transcriber, pump
from app.live.script import load_script, script_ids
from app.live.session import CONTROL_ROLES, LIVE_ROLES, LiveError, LiveSession, SessionConfig
from app.live.transport import Connection, LiveHandle
from app.live.warmup import warm_up
from app.retrieval.core import RetrievalCore

router = APIRouter()
log = logging.getLogger("app.live")

STREAM_ROLES = {"ir": CONTROL_ROLES, "exec": LIVE_ROLES}
WS_ENDPOINT = "/ws/live/{id}"
AUDIO_ENDPOINT = "/ws/live/{id}/audio"
CLOSE_ENDED = 1000
REASON_ENDED = "session_ended"


class CreateLive(BaseModel):
    model_config = ConfigDict(extra="forbid")
    source: Literal["script", "microphone"]
    script_id: str | None = None
    speed: Literal[1, 2] = 1
    gate: Literal["ir", "exec"] = "ir"


class SelectBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    question_id: str
    part: int = Field(ge=0)
    block_id: str | None
    action: Literal["confirm", "override", "clear", "offline"]


class TurnBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    speaker_role: Literal["analyst", "executive", "operator"]
    follow_up: bool = False


def _deny(status: int, detail: str) -> HTTPException:
    return HTTPException(status_code=status, detail=detail)


def acting_role(principal: Principal) -> str | None:
    """The role a multi-role principal acts as on a live route: IR, then Admin, then Executive."""
    for role in ("IR", "Admin", "Executive"):
        if role in principal.roles:
            return role
    return None


def _handles(app: Any) -> dict[str, LiveHandle]:
    return app.state.live


def _handle(request: Request, session_id: str) -> LiveHandle:
    handle = _handles(request.app).get(session_id)
    if handle is None:
        raise _deny(404, "session_not_found")
    return handle


def _control(principal: Principal) -> str:
    role = acting_role(principal)
    if role not in CONTROL_ROLES:
        raise _deny(403, "forbidden")
    return role


def _retrieve(app: Any) -> Any:
    override = getattr(app.state, "live_retrieve", None)
    if override is not None:
        return override
    return RetrievalCore(app.state.adapters, app.state.settings).ask


def _clock(app: Any) -> Any:
    return getattr(app.state, "live_clock", None) or RealClock()


def _urls(session_id: str) -> dict[str, str]:
    return {
        "ws_url": f"/ws/live/{session_id}?role=ir",
        "exec_ws_url": f"/ws/live/{session_id}?role=exec",
        # The fragment keeps the session ID out of the page request (and so its Referer); the WS and REST
        # paths still carry it in their URLs, acceptable because the ID is not a credential (Rob, S3).
        "exec_link": f"/static/live-exec.html#session={session_id}",
    }


@router.post("/api/live/sessions", status_code=201)
async def create_session(
    body: CreateLive, request: Request, principal: Principal = Depends(get_principal)
) -> dict[str, Any]:
    role = _control(principal)
    app = request.app
    settings = app.state.settings
    script = None
    script_id = None
    if body.source == "script":
        known = await asyncio.to_thread(script_ids, settings.data_path)
        script_id = body.script_id or known[0]
        if script_id not in known:
            raise RequestValidationError(
                [{"type": "value_error", "loc": ("body", "script_id"), "msg": "unknown script"}]
            )
        script = await asyncio.to_thread(load_script, settings.data_path, script_id)
    elif body.script_id is not None:
        raise RequestValidationError(
            [
                {
                    "type": "value_error",
                    "loc": ("body", "script_id"),
                    "msg": "script_id is only for source script",
                }
            ]
        )
    clock = _clock(app)
    cfg = SessionConfig(
        source=body.source,
        script_id=script_id,
        speed=body.speed,
        gate=body.gate,
        retriever=settings.retriever,
    )
    session = await asyncio.to_thread(
        LiveSession.create,
        cfg,
        store=app.state.adapters.store,
        retrieve=_retrieve(app),
        settings=settings,
        clock=clock,
        created_by_oid=principal.oid,
        created_by_role=role,
    )
    _handles(app)[session.id] = LiveHandle(
        session,
        settings=settings,
        clock=clock,
        script=script,
        warm_up=functools.partial(warm_up, app.state.adapters, cfg.retriever),
    )
    return {
        "session_id": session.id,
        "status": session.status,
        "source": cfg.source,
        "script_id": cfg.script_id,
        "speed": cfg.speed,
        "gate": cfg.gate,
        **_urls(session.id),
    }


async def _live(handle: LiveHandle, fn: Any, *args: Any) -> Any:
    try:
        return await handle.call(fn, *args)
    except LiveError as exc:
        raise _deny(exc.status, exc.detail) from None


@router.post("/api/live/sessions/{session_id}/start")
async def start_session(
    session_id: str, request: Request, principal: Principal = Depends(get_principal)
) -> dict[str, Any]:
    handle = _handle(request, session_id)
    _control(principal)
    try:
        await handle.start()
    except LiveError as exc:
        raise _deny(exc.status, exc.detail) from None
    return {}


@router.post("/api/live/sessions/{session_id}/stop")
async def stop_session(
    session_id: str, request: Request, principal: Principal = Depends(get_principal)
) -> dict[str, Any]:
    handle = _handle(request, session_id)
    _control(principal)
    await handle.stop()
    return {}


@router.post("/api/live/sessions/{session_id}/select")
async def select(
    session_id: str, body: SelectBody, request: Request, principal: Principal = Depends(get_principal)
) -> dict[str, Any]:
    handle = _handle(request, session_id)
    role = acting_role(principal)
    if role is None:
        raise _deny(403, "forbidden")
    # D11 in the route too (Security S3 condition 3; the session checks again): an Executive may only confirm
    # blind on a gate=exec session, so its other requests never queue on the control executor.
    if role == "Executive" and (
        body.action != "confirm" or body.block_id is not None or handle.session.cfg.gate != "exec"
    ):
        raise _deny(403, "forbidden")
    if not handle.select_allowed(principal.oid):
        raise _deny(429, "rate_limited")
    display_id = await _live(
        handle,
        handle.session.select,
        role,
        principal.oid,
        principal.name,
        body.question_id,
        body.part,
        body.block_id,
        body.action,
    )
    return {"display_id": display_id}


@router.post("/api/live/sessions/{session_id}/reminders/{reminder_event_id}/show")
async def show_reminder(
    session_id: str, reminder_event_id: str, request: Request, principal: Principal = Depends(get_principal)
) -> dict[str, Any]:
    handle = _handle(request, session_id)
    role = _control(principal)
    await _live(handle, handle.session.show_reminder, reminder_event_id, role, principal.name)
    return {}


@router.post("/api/live/sessions/{session_id}/turn")
async def set_turn(
    session_id: str, body: TurnBody, request: Request, principal: Principal = Depends(get_principal)
) -> dict[str, Any]:
    handle = _handle(request, session_id)
    role = _control(principal)
    await _live(handle, handle.session.set_turn, body.speaker_role, body.follow_up, role)
    return {}


@router.get("/api/live/sessions/{session_id}/tracker")
async def tracker(
    session_id: str, request: Request, principal: Principal = Depends(get_principal)
) -> dict[str, Any]:
    handle = _handle(request, session_id)
    _control(principal)
    return await handle.call(handle.session.tracker)


@router.get("/api/live/sessions/{session_id}/audit")
async def audit(
    session_id: str, request: Request, principal: Principal = Depends(get_principal)
) -> dict[str, Any]:
    handle = _handle(request, session_id)
    _control(principal)
    rows = await handle.call(request.app.state.adapters.store.list_selection_audit, session_id)
    return {
        "rows": [{k: v for k, v in row.items() if k != "actor_oid"} for row in rows],
        # A failed audit write is counted, never silent (Security, #85): IR sees the audit may be incomplete.
        "audit_write_failures": handle.session.write_failures["selection_audit"],
    }


# ---------------------------------------------------------------------- WebSocket


def _parse_ack(msg: dict[str, Any]) -> int | None:
    """The only inbound frame on role=exec: `{"type": "ack", "display_id": n}`; anything else is None."""
    text = msg.get("text")
    if text is None:
        return None
    try:
        frame = json.loads(text)
    except ValueError:
        return None
    if not isinstance(frame, dict) or set(frame) != {"type", "display_id"} or frame["type"] != "ack":
        return None
    display_id = frame["display_id"]
    if type(display_id) is not int or display_id < 1:
        return None
    return display_id


def _ended(frame: dict[str, Any]) -> bool:
    return frame["type"] == "session.state" and frame["data"]["status"] == "ended"


@router.websocket("/ws/live/{session_id}")
async def live_ws(ws: WebSocket, session_id: str) -> None:
    stream = ws.query_params.get("role")
    roles = STREAM_ROLES.get(stream or "", frozenset())
    principal = await ws_guard.admit(ws, roles or LIVE_ROLES)
    if principal is None:
        return
    handle = _handles(ws.app).get(session_id)
    if not roles or handle is None or handle.session.status == "ended":
        await ws_guard.reject(ws)
        return
    key = (WS_ENDPOINT, session_id, principal.oid)
    if await ws_guard.hold_off(ws, key):
        return
    if handle.refusal(stream, principal.oid):
        await ws_guard.refuse(ws, key)
        return
    role = acting_role(principal) or "Executive"
    viewer = handle.register(principal.name, role, stream, principal.oid)
    settings = ws.app.state.settings
    gs = await ws_guard.accept(
        ws,
        release=lambda: handle.unregister(viewer),
        key=key,
        max_frame_bytes=settings.live_ws_max_frame_bytes,
        max_frames_per_s=settings.live_ws_max_frames_per_s,
    )
    conn = Connection(stream=stream, loop=asyncio.get_running_loop())
    session = handle.session
    close: tuple[int, str] | None = None
    try:
        viewers = [*handle.viewer_list(), viewer.public()]  # the snapshot already lists this connection
        snapshot = await handle.call(session.attach, conn.on_frame, stream, viewers)
        handle.announce(viewer)
        for frame in snapshot:
            await gs.send_json(frame)
        if _ended(snapshot[0]):
            close = (CLOSE_ENDED, REASON_ENDED)
        else:
            close = await _serve(gs, conn, handle, stream)
    except (WebSocketDisconnect, RuntimeError):
        close = None
    finally:
        # Synchronous first: a cancelled handler (server shutdown, client torn down) cannot await.
        handle.unregister(viewer)
        conn.closed = True
        handle.detach(conn.on_frame)
        if close is not None:
            if close[0] == ws_guard.CLOSE_TRY_AGAIN:
                ws_guard.mark_refused(ws, key)
            await gs.close(*close)
        else:
            await gs.close()


async def _serve(
    gs: ws_guard.GuardedSocket, conn: Connection, handle: LiveHandle, stream: str
) -> tuple[int, str] | None:
    """Pump the queue out, read inbound frames, send heartbeats. Returns the close (code, reason), or None
    when the client went away or the guard already closed the socket."""

    async def send() -> tuple[int, str] | None:
        while True:
            frame = await conn.queue.get()
            try:
                await gs.send_json(frame)
            except Exception:  # noqa: BLE001 - any send failure means the client is gone
                return None
            if _ended(frame):
                return CLOSE_ENDED, REASON_ENDED

    async def receive() -> tuple[int, str] | None:
        while True:
            msg = await gs.receive()
            if msg["type"] == "websocket.disconnect":
                return None
            display_id = _parse_ack(msg) if stream == "exec" else None
            if display_id is None:
                log.info("live socket closed: unexpected inbound frame (stream=%s)", stream)
                return ws_guard.CLOSE_POLICY, ws_guard.REASON_UNAVAILABLE
            await handle.call(handle.session.ack, display_id)

    async def heartbeat() -> tuple[int, str] | None:
        if gs.heartbeat_s <= 0:
            await asyncio.Event().wait()
        while True:
            await asyncio.sleep(gs.heartbeat_s)
            conn.put(await handle.call(handle.session.heartbeat, stream))

    async def overflow() -> tuple[int, str] | None:
        await conn.overflow.wait()
        return ws_guard.CLOSE_TRY_AGAIN, ws_guard.REASON_RATE

    tasks = [asyncio.create_task(c()) for c in (send, receive, heartbeat, overflow)]
    try:
        done, _ = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
    finally:
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
    result = next(iter(done))
    if result.exception() is not None:
        exc = result.exception()
        if isinstance(exc, (WebSocketDisconnect, RuntimeError)):
            return None
        raise exc
    return result.result()


# ---------------------------------------------------------------------- microphone audio (S4)


def _pcm16(msg: dict[str, Any]) -> bytes | None:
    """The only inbound frame on the audio socket: one binary message of raw PCM16 (24 kHz, mono, little
    endian), not empty and a whole number of samples. Anything else is None."""
    if msg.get("text") is not None:
        return None
    data = msg.get("bytes")
    if not data or len(data) % 2:
        return None
    return data


@router.websocket("/ws/live/{session_id}/audio")
async def live_audio_ws(ws: WebSocket, session_id: str) -> None:
    """IR's microphone into the session's transcription (§7). One socket per session, IR/Admin only, not a
    viewer. Audio is forwarded and dropped: never stored, never logged."""
    principal = await ws_guard.admit(ws, CONTROL_ROLES)
    if principal is None:
        return
    handle = _handles(ws.app).get(session_id)
    if handle is None or handle.session.status == "ended" or handle.session.cfg.source != "microphone":
        await ws_guard.reject(ws)
        return
    key = (AUDIO_ENDPOINT, session_id, principal.oid)
    if await ws_guard.hold_off(ws, key, busy=handle.audio_busy):
        return
    if not handle.claim_audio():
        await ws_guard.reject(ws)
        return
    settings = ws.app.state.settings
    gs = await ws_guard.accept(
        ws,
        release=handle.release_audio,
        key=key,
        max_frame_bytes=settings.live_audio_max_frame_bytes,
        max_frames_per_s=settings.live_audio_max_frames_per_s,
    )
    transcriber = make_transcriber(ws.app, settings, handle.clock)
    close: tuple[int, str] | None = None
    try:
        await transcriber.start()
        close = await _serve_audio(gs, handle, transcriber, make_diarizer(settings))
    except (WebSocketDisconnect, RuntimeError):
        close = None
    finally:
        # Synchronous first: a cancelled handler cannot await.
        handle.input_lost()
        handle.release_audio()
        try:
            await transcriber.close()
        except asyncio.CancelledError:
            asyncio.get_running_loop().create_task(transcriber.close())
            raise
        finally:
            if close is not None:
                if close[0] == ws_guard.CLOSE_TRY_AGAIN:
                    ws_guard.mark_refused(ws, key)
                await gs.close(*close)
            else:
                await gs.close()


async def _serve_audio(
    gs: ws_guard.GuardedSocket, handle: LiveHandle, transcriber: Any, diarizer: Any
) -> tuple[int, str] | None:
    session = handle.session

    async def receive() -> tuple[int, str] | None:
        while True:
            msg = await gs.receive()
            if msg["type"] == "websocket.disconnect":
                return None
            pcm = _pcm16(msg)
            if pcm is None:
                log.info("live audio socket closed: unexpected inbound frame")
                return ws_guard.CLOSE_POLICY, ws_guard.REASON_UNAVAILABLE
            if session.status == "running":  # before start (and after the end) audio is dropped
                await transcriber.send_audio(pcm)

    async def transcripts() -> tuple[int, str] | None:
        await pump(handle, transcriber, diarizer)
        await asyncio.Event().wait()  # the transcriber only ends when closed; the socket decides
        return None

    async def heartbeat() -> tuple[int, str] | None:
        if gs.heartbeat_s <= 0:
            await asyncio.Event().wait()
        while True:
            await asyncio.sleep(gs.heartbeat_s)
            await gs.send_json(await handle.call(session.heartbeat, "ir"))

    async def ended() -> tuple[int, str] | None:
        await handle.ended.wait()
        return CLOSE_ENDED, REASON_ENDED

    tasks = [asyncio.create_task(c()) for c in (receive, transcripts, heartbeat, ended)]
    try:
        done, _ = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
    finally:
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
    result = next(iter(done))
    exc = result.exception()
    if exc is not None:
        if isinstance(exc, (WebSocketDisconnect, RuntimeError)):
            return None
        raise exc
    return result.result()
