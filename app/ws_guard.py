"""Shared guard for every app WebSocket (M6 S1; #37 S1/S4/S7, #60).

* `admit(ws, roles)`: before accept, checks the Origin header and the Easy Auth (or mock) principal and its
  role, server side. Any failure is accepted then closed `1008 session_unavailable`, the same generic reason a
  route uses for an unknown, busy or foreign session, so the browser sees the code and learns nothing more.
* `refuse(ws, key)`: a route's socket-cap refusal (`1013 rate_limited`, before the socket is registered); the
  key is then held off like a guard close (#75 Lead Q4).
* `hold_off(ws, key, busy=...)`: before the route claims a session, refuses a reconnect with a retryable
  `1013 rate_limited` if this key's last socket was closed by the guard less than `RECONNECT_MIN_S` ago, or
  (when the route still sees the session as busy) that guard-closed socket has not released its claim yet.
* `accept(ws, release=..., key=...)`: accepts; if `accept()` raises, `release()` undoes the caller's claim
  (for example "connected") before the error propagates, so the owner can reconnect. A route may pass its own
  `max_frame_bytes` / `max_frames_per_s`; they can only lower the shared `WS_*` caps, never raise them.
* `GuardedSocket.receive()`: per-frame size cap (`1009 too_big`) and frame/byte token-bucket rate caps
  (`1013 rate_limited`), text counted in UTF-8 bytes. After a violation the socket is closed and nothing more
  is read from it. With a `key` (endpoint, session, user OID) the buckets live on the app, not the socket, so
  a reconnect carries the debt forward instead of getting a fresh burst.
* `GuardedSocket.heartbeat()`: an application-level `{"type": "heartbeat"}` frame every `WS_HEARTBEAT_S`, so
  idle sockets stay open through proxies and a dead client is noticed when the send fails.

Uvicorn's `--ws-max-size` bounds a message before the app sees it (infra); the app-level cap here is the
contract. Frame contents, principals and tokens are never logged.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import math
import time
import weakref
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
RECONNECT_MIN_S = 1.0  # after a guard close (1009/1013), the same key may reconnect only after this long

_LOCAL_HOSTS = {"localhost", "127.0.0.1", "[::1]"}

_log = logging.getLogger(__name__)
_tracer = trace.get_tracer("podium.ws")


def _monotonic() -> float:
    return time.monotonic()


def _settings(ws: Any) -> Settings:
    return ws.app.state.settings


def _norm_origin(value: str) -> str:
    return value.strip().rstrip("/").lower()


def origin_allowed(ws: Any, settings: Settings) -> bool:
    """`WEBSITE_HOSTNAME` (or, when that is unset, the request host), or listed in `WS_ALLOWED_ORIGINS`.

    A missing Origin is denied. On App Service (`WEBSITE_HOSTNAME` set) the request `Host` is not trusted.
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
    own = settings.website_hostname.strip() or (ws.headers.get("host") or "").strip()
    hosts = {own.lower()} if own else set()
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


RateKey = tuple[str, str, str]


def _rate_states(ws: Any) -> dict[RateKey, _RateState]:
    states = getattr(ws.app.state, "ws_rate", None)
    if states is None:
        states = {}
        ws.app.state.ws_rate = states
    return states


def _refusals(ws: Any) -> dict[RateKey, float]:
    refused = getattr(ws.app.state, "ws_refused", None)
    if refused is None:
        refused = {}
        ws.app.state.ws_refused = refused
    return refused


def mark_refused(ws: Any, key: RateKey) -> None:
    """Hold `key` off for `RECONNECT_MIN_S`, as after a guard close: for a route's own 1013 closes."""
    refused = _refusals(ws)
    now = _monotonic()
    for k in [k for k, at in refused.items() if now - at >= RECONNECT_MIN_S]:
        del refused[k]
    refused[key] = now


async def refuse(ws: WebSocket, key: RateKey) -> None:
    """Refuse a socket over a route's cap (`1013 rate_limited`) and hold its key off for `RECONNECT_MIN_S`."""
    mark_refused(ws, key)
    _log.info("websocket refused (cap)")
    await reject(ws, CLOSE_TRY_AGAIN, REASON_RATE)


async def hold_off(ws: WebSocket, key: RateKey, *, busy: bool = False) -> bool:
    """Refuse (`1013 rate_limited`, retryable) a reconnect that comes too soon after a guard close or a cap
    refusal (`refuse`) on `key`.

    `busy`: the route still sees the session as connected. If the socket holding it was closed by the guard,
    it is only tearing down, so the owner is told to retry rather than refused as busy (1008, terminal).
    Call after the owner check and before claiming the session; returns True if the socket was refused.
    """
    refused_at = _refusals(ws).get(key)
    if refused_at is not None and _monotonic() - refused_at < RECONNECT_MIN_S:
        _log.info("websocket reconnect held off")
        await reject(ws, CLOSE_TRY_AGAIN, REASON_RATE)
        return True
    state = _rate_states(ws).get(key)
    if state is None or state.closed_at is None:
        return False
    if _monotonic() - state.closed_at < RECONNECT_MIN_S or (busy and state.held):
        _log.info("websocket reconnect held off")
        await reject(ws, CLOSE_TRY_AGAIN, REASON_RATE)
        return True
    return False


async def accept(
    ws: WebSocket,
    *,
    release: Callable[[], Any],
    key: RateKey | None = None,
    max_frame_bytes: int | None = None,
    max_frames_per_s: float | None = None,
) -> GuardedSocket:
    """Accept the socket. If accept raises, run `release()` (undo the caller's claim), then re-raise.

    `key` = (endpoint, session ID, user OID): rate state shared with earlier sockets on the same key.
    `max_frame_bytes` / `max_frames_per_s`: per-endpoint caps; the effective cap is the lower of these and the
    shared `WS_*` value.
    """
    try:
        gs = GuardedSocket(
            ws, _settings(ws), key=key, max_frame_bytes=max_frame_bytes, max_frames_per_s=max_frames_per_s
        )
        await ws.accept()
    except BaseException as exc:
        release()
        _log.warning("websocket accept failed (%s)", type(exc).__name__)
        raise
    return gs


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


class _RateState:
    """Frame and byte buckets for one key, plus when the guard last closed a socket on it."""

    def __init__(self, frames: _Bucket, nbytes: _Bucket) -> None:
        self.frames, self.bytes = frames, nbytes
        self.closed_at: float | None = None
        self.held = False  # the latest socket on this key was closed by the guard
        self.sockets: weakref.WeakSet[GuardedSocket] = weakref.WeakSet()

    def idle(self, now: float) -> bool:
        """No open socket, and long enough unused that a new state would be identical (full, no hold-off)."""
        if len(self.sockets):
            return False
        refill = max(self.frames.capacity / self.frames.rate, self.bytes.capacity / self.bytes.rate)
        last = max(self.frames.at, self.bytes.at, self.closed_at or self.frames.at)
        return now - last >= max(refill, RECONNECT_MIN_S)


def _frame_bytes(msg: dict[str, Any], cap: int) -> int:
    """Size of a frame in UTF-8 bytes; text longer than the cap in characters is over it without encoding."""
    text = msg.get("text")
    if text is not None:
        if len(text) > cap or text.isascii():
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
        key: RateKey | None = None,
        max_frame_bytes: int | None = None,
        max_frames_per_s: float | None = None,
        clock: Callable[[], float] | None = None,
    ) -> None:
        for name, value in (("max_frame_bytes", max_frame_bytes), ("max_frames_per_s", max_frames_per_s)):
            if value is not None and not value > 0:
                raise ValueError(f"{name} must be > 0")
        self.ws = ws
        self.max_frame_bytes = min(
            max_frame_bytes or settings.ws_max_frame_bytes, settings.ws_max_frame_bytes
        )
        rate = min(max_frames_per_s or settings.ws_max_frames_per_s, settings.ws_max_frames_per_s)
        burst = settings.ws_frame_burst
        if rate < settings.ws_max_frames_per_s:  # keep the shared burst window (burst / rate seconds)
            burst = max(1, math.floor(burst * rate / settings.ws_max_frames_per_s))
        self.heartbeat_s = settings.ws_heartbeat_s
        self._clock = clock or _monotonic
        states = _rate_states(ws) if key is not None else None
        now = self._clock()
        if states is not None:
            for k in [k for k, st in states.items() if st.idle(now)]:
                del states[k]
        state = states.get(key) if states is not None else None
        if state is None:
            byte_capacity = max(self.max_frame_bytes, 2 * settings.ws_max_bytes_per_s)
            state = _RateState(
                _Bucket(rate, burst, self._clock),
                _Bucket(settings.ws_max_bytes_per_s, byte_capacity, self._clock),
            )
            if states is not None:
                states[key] = state
        state.held = False
        state.sockets.add(self)
        self._state = state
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
        if not self._state.frames.take(1) or not self._state.bytes.take(size):
            return await self._violation(CLOSE_TRY_AGAIN, REASON_RATE)
        return msg

    async def _violation(self, code: int, reason: str) -> dict[str, Any]:
        self.closed_code = code
        self._state.closed_at = self._clock()
        self._state.held = True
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
