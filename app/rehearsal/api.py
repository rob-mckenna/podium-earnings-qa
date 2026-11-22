"""Rehearsal API: create a session (REST), run it over a native FastAPI WebSocket (BOOTSTRAP 3.6)."""

from __future__ import annotations

import asyncio
import base64
import binascii
import contextlib
import json
import random
import uuid
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request, WebSocket
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel
from starlette.websockets import WebSocketDisconnect

from app.auth import Principal, require_roles
from app.models import VoiceConfig, VoiceEvent
from app.rehearsal.personas import load_persona, load_personas, public_persona
from app.rehearsal.prompts import AI_ANALYST_LABEL, AI_COACH_LABEL, build_instructions, question_bank
from app.rehearsal.session import (
    RehearsalSession,
    TurnRecorder,
    coach_line,
    now_iso,
    provider_error,
    prune,
)
from app.rehearsal.tools import RehearsalTools
from app.retrieval.core import RetrievalCore

router = APIRouter()

MAX_FRAME_CHARS = 1 << 20
MAX_AUDIO_B64_CHARS = 128 * 1024  # ~96 KB of PCM16, about 2 s at 24 kHz
MAX_TEXT_CHARS = 4000
ANY_ROLE = ("Executive", "IR", "Admin")


class CreateSession(BaseModel):
    persona_id: str
    sections: list[str] = []
    provider: str | None = None


@router.get("/api/rehearsal/personas")
async def list_personas(request: Request, _: Principal = Depends(require_roles(*ANY_ROLE))) -> dict[str, Any]:
    app = request.app
    rows = await run_in_threadpool(load_personas, app.state.adapters.store, app.state.settings)
    return {
        "personas": [public_persona(p) for p in rows],
        "default_provider": app.state.settings.voice_provider,
    }


@router.post("/api/rehearsal/sessions", status_code=201)
async def create_session(
    body: CreateSession, request: Request, principal: Principal = Depends(require_roles(*ANY_ROLE))
) -> dict[str, Any]:
    app = request.app
    settings, store = app.state.settings, app.state.adapters.store
    persona = await run_in_threadpool(load_persona, store, settings, body.persona_id)
    if persona is None:
        raise HTTPException(status_code=404, detail="unknown persona")
    sections = body.sections or list(persona.get("focus_sections", []))
    known = {b["section"] for b in await run_in_threadpool(store.list_blocks) if b.get("section")}
    if not sections or any(s not in known for s in sections):
        raise HTTPException(status_code=422, detail="unknown section")
    provider = body.provider or settings.voice_provider
    problem = provider_error(settings, provider)
    if problem:
        raise HTTPException(status_code=409, detail=problem)
    registry: dict[str, RehearsalSession] = app.state.rehearsals
    prune(registry)
    sid = uuid.uuid4().hex
    registry[sid] = RehearsalSession(sid, principal.oid, persona, provider, sections)
    await run_in_threadpool(
        store.add_rehearsal_session,
        {
            "id": sid,
            "user_oid": principal.oid,
            "persona_id": persona["id"],
            "provider": provider,
            "sections": sections,
            "started_at": now_iso(),
        },
    )
    return {
        "session_id": sid,
        "persona": public_persona(persona),
        "provider": provider,
        "sections": sections,
        "ws_url": f"/ws/rehearsal/{sid}",
        "max_minutes": round(settings.rehearsal_max_session_s / 60, 2),
        "ai_generated": True,
    }


def _transcript(speaker: str, text: str, final: bool) -> dict[str, Any]:
    frame: dict[str, Any] = {"type": "transcript", "speaker": speaker, "text": text, "final": final}
    if speaker == "analyst":
        frame["label"] = AI_ANALYST_LABEL
    elif speaker == "coach":
        frame["label"] = AI_COACH_LABEL
    return frame


def to_frames(ev: VoiceEvent, rec: TurnRecorder) -> list[dict[str, Any]]:
    """Map a provider event to browser frames and record it. Only approved/derived data is forwarded."""
    d = ev.data
    if ev.type == "session.started":
        return [{"type": "session.started", **d}]
    if ev.type in ("audio", "audio.clear"):
        return [{"type": ev.type, **d}]
    if ev.type in ("transcript.delta", "transcript.final"):
        final = ev.type == "transcript.final"
        if final:
            rec.transcript(d["speaker"], d["text"])
        return [_transcript(d["speaker"], d["text"], final)]
    if ev.type == "figures.panel":
        rec.panel(d["block_id"])
        return [{"type": "figures.panel", **d}]
    if ev.type == "scorecard":
        line = coach_line(d)
        rec.scorecard(d, line)
        return [{"type": "scorecard", **d}, _transcript("coach", line, True)]
    if ev.type == "status":
        return [{"type": "status", **d}]
    if ev.type == "error":
        return [{"type": "error", "code": d.get("code", "error")}]
    return []


def _parse_inbound(msg: dict[str, Any]) -> tuple[str, Any]:
    """Validate one browser frame: returns (kind, payload) or ("error", code)."""
    raw = msg.get("text")
    if raw is None or len(raw) > MAX_FRAME_CHARS:
        return "error", "bad_frame"
    try:
        frame = json.loads(raw)
    except ValueError:
        return "error", "bad_frame"
    kind = frame.get("type") if isinstance(frame, dict) else None
    if kind == "audio":
        data = frame.get("data")
        if not isinstance(data, str):
            return "error", "bad_audio"
        if len(data) > MAX_AUDIO_B64_CHARS:
            return "error", "audio_too_large"
        try:
            return "audio", base64.b64decode(data, validate=True)
        except (binascii.Error, ValueError):
            return "error", "bad_audio"
    if kind == "text":
        text = frame.get("text")
        if not isinstance(text, str) or not text.strip() or len(text) > MAX_TEXT_CHARS:
            return "error", "bad_frame"
        return "text", text.strip()
    if kind == "end":
        return "end", None
    return "error", "bad_frame"


@router.websocket("/ws/rehearsal/{session_id}")
async def rehearsal_ws(
    ws: WebSocket, session_id: str, principal: Principal = Depends(require_roles(*ANY_ROLE))
) -> None:
    app = ws.app
    settings, adapters = app.state.settings, app.state.adapters
    rs: RehearsalSession | None = app.state.rehearsals.get(session_id)
    if rs is None or rs.user_oid != principal.oid or rs.connected:
        await ws.close(code=1008)
        return
    rs.connected = True
    await ws.accept()
    rec = TurnRecorder()
    reason = "disconnected"
    session = None
    try:
        tools = RehearsalTools(RetrievalCore(adapters, settings), adapters, session_id)
        bank = await run_in_threadpool(question_bank, adapters.store, rs.sections)
        config = VoiceConfig(
            persona=rs.persona,
            instructions=build_instructions(rs.persona, bank, rs.provider),
            tools=tools,
            provider=rs.provider,
            bank=bank,
            rng=getattr(app.state, "rehearsal_rng", None) or random.Random(),
        )
        session = adapters.voice.open_session(config)
        if hasattr(session, "_max_s"):
            session._max_s = settings.rehearsal_max_session_s
        try:
            await session.start(rs.persona["id"])
        except RuntimeError:
            with contextlib.suppress(Exception):
                await ws.send_json({"type": "error", "code": "voice_unavailable"})
            reason = "voice_unavailable"
            session = None
        if session is not None:
            reason = await _run(ws, session, rec, settings.rehearsal_max_session_s)
    finally:
        if session is not None:
            with contextlib.suppress(Exception):
                await session.close()
        await _finalise(adapters.store, session_id, rec)
        rs.connected = False
        app.state.rehearsals.pop(session_id, None)
        if reason != "disconnected":
            with contextlib.suppress(Exception):
                await ws.send_json({"type": "session.closed", "reason": reason})
        with contextlib.suppress(Exception):
            await ws.close()


async def _run(ws: WebSocket, session: Any, rec: TurnRecorder, max_s: float) -> str:
    async def pump() -> str:
        try:
            async for ev in session.events():
                if ev.type == "session.closed":
                    return str(ev.data.get("reason", "ended"))
                for frame in to_frames(ev, rec):
                    await ws.send_json(frame)
        except (WebSocketDisconnect, RuntimeError):
            return "disconnected"
        return "ended"

    async def receive() -> str:
        try:
            while True:
                msg = await ws.receive()
                if msg["type"] == "websocket.disconnect":
                    return "disconnected"
                kind, payload = _parse_inbound(msg)
                if kind == "error":
                    await ws.send_json({"type": "error", "code": payload})
                elif kind == "audio":
                    await session.send_audio(payload)
                elif kind == "text":
                    await session.send_text(payload)
                else:
                    return "ended"
        except (WebSocketDisconnect, RuntimeError):
            return "disconnected"

    async def deadline() -> str:
        await asyncio.sleep(max_s)
        return "max_duration"

    tasks = [asyncio.create_task(c()) for c in (pump, receive, deadline)]
    done, pending = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
    for t in pending:
        t.cancel()
    await asyncio.gather(*pending, return_exceptions=True)
    return next(iter(done)).result()


async def _finalise(store: Any, session_id: str, rec: TurnRecorder) -> None:
    """Persist the transcript and end time before the final frame, so a client that sees it can read them."""
    try:
        for turn in rec.finish():
            await run_in_threadpool(store.add_rehearsal_turn, {"session_id": session_id, **turn})
        await run_in_threadpool(store.end_rehearsal_session, session_id, now_iso())
    except Exception:  # noqa: BLE001 - never lose the connection teardown to a store error
        pass
