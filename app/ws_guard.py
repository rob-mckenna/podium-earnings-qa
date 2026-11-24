"""Shared guard for every app WebSocket (M6 S1; #37 S1/S4/S7, #60).

* `admit(ws, roles)`: before accept, checks the Origin header and the Easy Auth (or mock) principal and its
  role, server side. Any failure is accepted then closed `1008 session_unavailable`, the same generic reason a
  route uses for an unknown, busy or foreign session, so the browser sees the code and learns nothing more.
* `accept(ws, release=...)`: accepts; if `accept()` raises, `release()` undoes the caller's claim (for example
  "connected") before the error propagates, so the owner can reconnect.
* `GuardedSocket.receive()`: per-frame size cap (`1009 too_big`) and frame/byte token-bucket rate caps
  (`1013 rate_limited`). After a violation the socket is closed and nothing more is read from it.
* `GuardedSocket.heartbeat()`: an application-level `{"type": "heartbeat"}` frame every `WS_HEARTBEAT_S`, so
  idle sockets stay open through proxies and a dead client is noticed when the send fails.

Uvicorn's `--ws-max-size` bounds a message before the app sees it (infra); the app-level cap here is the
contract. Frame contents, principals and tokens are never logged.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import time
from collections.abc import Callable, Iterable
from typing import Any
from urllib.parse import urlsplit

from fastapi import HTTPException, WebSocketException
from opentelemetry import trace
from starlette.websockets import WebSocket

from app.auth import Principal, get_principal
from app.config import Settings

CLOSE_POLICY = 1008
CLOSE_TOO_BIG = 1009
CLOSE_TRY_AGAIN = 1013
REASON_UNAVAILABLE = "session_unavailable"
REASON_TOO_BIG = "too_big"
REASON_RATE = "rate_limited"
HEARTBEAT_FRAME = {"type": "heartbeat"}

_LOCAL_HOSTS = {"localhost", "127.0.0.1", "[::1]"}

_log = logging.getLogger(__name__)
_tracer = trace.get_tracer("podium.ws")


def _settings(ws: Any) -> Settings:
    return ws.app.state.settings


def _norm_origin(value: str) -> str:
    return value.strip().rstrip("/").lower()


def origin_allowed(ws: Any, settings: Settings) -> bool:
    """Same host as the request (or `WEBSITE_HOSTNAME`), or listed in `WS_ALLOWED_ORIGINS`. Missing = denied.

    https is required, except in mock mode and on localhost (`scripts/run-local.sh`).
    """
    origin = ws.headers.get("origin")
    if not origin:
        return False
    norm = _norm_origin(origin)
    extra = {_norm_origin(o) for o in settings.ws_allowed_origins.split(",") if o.strip()}
    if norm in extra:
        return True
    try:
        parts = urlsplit(norm)
    except ValueError:
        return False
    if parts.path or parts.query or parts.fragment or parts.username or parts.password or not parts.netloc:
        return False
    hosts = {
        h.strip().lower() for h in (settings.website_hostname, ws.headers.get("host")) if h and h.strip()
    }
    if parts.netloc not in hosts:
        return False
    if parts.scheme == "https":
        return True
    local = (parts.hostname or "") in _LOCAL_HOSTS or parts.netloc.rsplit(":", 1)[0] in _LOCAL_HOSTS
    return parts.scheme == "http" and (settings.mock_azure or local)


async def reject(ws: WebSocket, code: int = CLOSE_POLICY, reason: str = REASON_UNAVAILABLE) -> None:
    """Accept, then close with `code`, so the browser sees the code and not a failed handshake (1006)."""
    with contextlib.suppress(Exception):
        await ws.accept()
        await ws.close(code=code, reason=reason)


async def admit(ws: WebSocket, roles: Iterable[str]) -> Principal | None:
    """Origin + principal + role check before accept. Returns the principal, or rejects and returns None."""
    allowed = set(roles)
    settings = _settings(ws)
    with _tracer.start_as_current_span("ws.admit") as span:
        outcome = "ok"
        principal: Principal | None = None
        if not origin_allowed(ws, settings):
            outcome = "origin"
        else:
            try:
                principal = get_principal(ws, settings)
            except (HTTPException, WebSocketException):
                outcome = "identity"
            else:
                if not principal.oid or not set(principal.roles) & allowed:
                    outcome, principal = "role", None
        span.set_attribute("ws.admit.outcome", outcome)
    if principal is None:
        _log.info("websocket rejected (%s)", outcome)
        await reject(ws)
    return principal


async def accept(
    ws: WebSocket,
    *,
    release: Callable[[], Any],
    max_frame_bytes: int | None = None,
) -> GuardedSocket:
    """Accept the socket. If accept raises, run `release()` (undo the caller's claim), then re-raise."""
    try:
        await ws.accept()
    except BaseException as exc:
        release()
        _log.warning("websocket accept failed (%s)", type(exc).__name__)
        raise
    return GuardedSocket(ws, _settings(ws), max_frame_bytes=max_frame_bytes)


class _Bucket:
    """Token bucket: `rate` tokens per second, at most `capacity` stored; starts full."""

    def __init__(self, rate: float, capacity: float, clock: Callable[[], float]) -> None:
        self.rate, self.capacity, self.clock = rate, capacity, clock
        self.tokens, self.at = capacity, clock()

    def take(self, n: float) -> bool:
        now = self.clock()
        self.tokens = min(self.capacity, self.tokens + (now - self.at) * self.rate)
        self.at = now
        if n > self.tokens:
            return False
        self.tokens -= n
        return True


def _frame_bytes(msg: dict[str, Any], cap: int) -> int:
    """Size of a frame in bytes; text is only encoded when its length alone cannot decide against the cap."""
    text = msg.get("text")
    if text is not None:
        if len(text) > cap or len(text) * 4 <= cap:
            return len(text)
        return len(text.encode("utf-8", "surrogatepass"))
    data = msg.get("bytes")
    return len(data) if data is not None else 0


class GuardedSocket:
    """An accepted WebSocket with capped receive, a serialised send and a heartbeat."""

    def __init__(
        self,
        ws: WebSocket,
        settings: Settings,
        *,
        max_frame_bytes: int | None = None,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.ws = ws
        self.max_frame_bytes = min(
            max_frame_bytes or settings.ws_max_frame_bytes, settings.ws_max_frame_bytes
        )
        self.heartbeat_s = settings.ws_heartbeat_s
        self._frames = _Bucket(settings.ws_max_frames_per_s, settings.ws_frame_burst, clock)
        byte_capacity = max(self.max_frame_bytes, 2 * settings.ws_max_bytes_per_s)
        self._bytes = _Bucket(settings.ws_max_bytes_per_s, byte_capacity, clock)
        self._send_lock = asyncio.Lock()
        self.closed_code: int | None = None

    async def receive(self) -> dict[str, Any]:
        """Next ASGI message. A cap violation closes the socket and returns a disconnect with its code."""
        if self.closed_code is not None:
            return {"type": "websocket.disconnect", "code": self.closed_code}
        msg = await self.ws.receive()
        if msg["type"] != "websocket.receive":
            return msg
        size = _frame_bytes(msg, self.max_frame_bytes)
        if size > self.max_frame_bytes:
            return await self._violation(CLOSE_TOO_BIG, REASON_TOO_BIG)
        if not self._frames.take(1) or not self._bytes.take(size):
            return await self._violation(CLOSE_TRY_AGAIN, REASON_RATE)
        return msg

    async def _violation(self, code: int, reason: str) -> dict[str, Any]:
        self.closed_code = code
        _log.warning("websocket closed by guard (%s)", reason)
        trace.get_current_span().add_event(
            "ws.guard.close", {"ws.close.code": code, "ws.close.reason": reason}
        )
        await self.close(code, reason)
        return {"type": "websocket.disconnect", "code": code}

    async def send_json(self, data: Any) -> None:
        async with self._send_lock:
            await self.ws.send_json(data)

    async def close(self, code: int = 1000, reason: str | None = None) -> None:
        with contextlib.suppress(Exception):
            async with self._send_lock:
                await self.ws.close(code=code, reason=reason)

    async def heartbeat(self, frame: Callable[[], Any] = lambda: dict(HEARTBEAT_FRAME)) -> str:
        """Send `frame()` every `WS_HEARTBEAT_S` (0 = off: wait forever); "disconnected" when a send fails."""
        if self.heartbeat_s <= 0:
            await asyncio.Event().wait()
        while True:
            await asyncio.sleep(self.heartbeat_s)
            try:
                await self.send_json(frame())
            except Exception:  # noqa: BLE001 - any send failure means the client is gone
                return "disconnected"
