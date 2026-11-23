"""Shared plumbing of the upstream voice adapters: WebSocket connect, retries, reconnect, deadline, events.

Every connect goes through `aretry_call` (timeout, at most 2 retries with jitter, span). Tokens, audio and
transcripts are never logged; the browser never sees the bearer token (it only talks to our WebSocket).
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import random
from collections.abc import AsyncIterator, Awaitable, Callable
from typing import Any
from urllib.parse import quote

from websockets.exceptions import ConnectionClosedError, ConnectionClosedOK

from app.adapters.azure_common import CONNECT_TIMEOUT_S, credential
from app.config import Settings
from app.models import VoiceConfig, VoiceEvent
from app.resilience import aretry_call

_log = logging.getLogger(__name__)
_END = object()
RECONNECT_ATTEMPTS = 2
HISTORY_TURNS = 10
HISTORY_CHARS = 500

Connector = Callable[[str, dict[str, str]], Awaitable[Any]]


async def default_connect(url: str, headers: dict[str, str]) -> Any:
    from websockets.asyncio.client import connect

    return await connect(url, additional_headers=headers, proxy=None, open_timeout=CONNECT_TIMEOUT_S)


def ws_base(settings: Settings) -> str:
    base = settings.azure_openai_endpoint.rstrip("/")
    if base.startswith("https://"):
        return "wss://" + base[len("https://") :]
    if base.startswith("http://"):
        return "ws://" + base[len("http://") :]
    return base


def encode_model(model: str) -> str:
    return quote(model, safe="")


class UpstreamVoiceSession:
    """Owns the socket, the event queue, reconnects and the maximum session duration."""

    provider = ""
    clear_audio_on_drop = False

    def __init__(
        self,
        settings: Settings,
        config: VoiceConfig,
        *,
        connect: Connector | None = None,
        token_provider: Callable[[], str] | None = None,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
        rng: random.Random | None = None,
        max_session_s: float | None = None,
    ) -> None:
        self._settings = settings
        self._cfg = config
        self._connect_fn = connect or default_connect
        self._token = token_provider or (lambda: credential().get_token(settings.voice_token_scope).token)
        self._sleep = sleep
        self._rng = rng
        self._max_s = max_session_s if max_session_s is not None else settings.rehearsal_max_session_s
        self._q: asyncio.Queue[Any] = asyncio.Queue()
        self._sock: Any = None
        self._tasks: list[asyncio.Task[Any]] = []
        self._closing = False
        self._done = False
        self._reconnecting = False
        self._started_emitted = False
        self._persona_id = ""
        self._history: list[dict[str, str]] = [
            {"role": h["role"], "text": h["text"][:HISTORY_CHARS]}
            for h in config.history
            if h.get("role") in ("analyst", "executive") and h.get("text")
        ][-HISTORY_TURNS:]

    def _url(self) -> str:
        raise NotImplementedError

    def _open_message(self) -> dict[str, Any]:
        raise NotImplementedError

    def _goodbye_message(self) -> dict[str, Any] | None:
        return None

    async def _handle(self, event: dict[str, Any]) -> None:
        raise NotImplementedError

    def _background_tasks(self) -> list[Awaitable[Any]]:
        return []

    def _emit(self, type_: str, data: dict[str, Any] | None = None) -> None:
        if not self._done:
            self._q.put_nowait(VoiceEvent(type_, data or {}))

    def _emit_started(self) -> None:
        if not self._started_emitted:
            self._started_emitted = True
            self._emit("session.started", {"persona_id": self._persona_id})

    async def _send(self, message: dict[str, Any]) -> None:
        if self._sock is None or self._closing:
            return
        try:
            await self._sock.send(json.dumps(message))
        except (ConnectionClosedOK, ConnectionClosedError):
            if self._closing:
                return
            if self._reconnecting and message.get("type") in (
                "input_audio_buffer.append",
                "session.input_audio.append",
            ):
                return
            raise

    async def _open(self, retries: int) -> None:
        async def attempt() -> Any:
            token = await asyncio.to_thread(self._token)
            return await self._connect_fn(self._url(), {"Authorization": f"Bearer {token}"})

        self._sock = await aretry_call(
            attempt,
            name=f"voice.{self.provider}.connect",
            timeout_s=CONNECT_TIMEOUT_S + 5,
            retries=retries,
            sleep=self._sleep,
            rng=self._rng,
        )
        await self._sock.send(json.dumps(self._open_message()))
        await self._after_open()

    async def _after_open(self) -> None:
        """Re-prime a new upstream session with what was said so far (text only)."""

    def _remember(self, role: str, text: str) -> None:
        if text.strip():
            self._history.append({"role": role, "text": text[:HISTORY_CHARS]})
            del self._history[:-HISTORY_TURNS]

    async def start(self, persona_id: str | None = None) -> None:
        self._persona_id = persona_id or str(self._cfg.persona.get("id", ""))
        try:
            await self._open(retries=2)
        except Exception as exc:
            _log.warning("voice %s connect failed (%s)", self.provider, type(exc).__name__)
            raise RuntimeError("voice_unavailable") from exc
        self._tasks.append(asyncio.create_task(self._read_loop()))
        self._tasks.append(asyncio.create_task(self._deadline()))
        for coro in self._background_tasks():
            self._tasks.append(asyncio.create_task(coro))  # type: ignore[arg-type]

    async def _read_loop(self) -> None:
        while not self._done:
            try:
                raw = await self._sock.recv()
            except ConnectionClosedOK:
                if not self._closing:
                    await self._finish("ended")
                return
            except ConnectionClosedError:
                if self._closing or not await self._reconnect():
                    return
                continue
            try:
                event = json.loads(raw)
            except (TypeError, ValueError):
                continue
            if isinstance(event, dict):
                try:
                    await self._handle(event)
                except _Reconnect:
                    if not await self._reconnect():
                        return
                except Exception as exc:  # noqa: BLE001 - one bad event must not end the call
                    _log.warning("voice %s event failed (%s)", self.provider, type(exc).__name__)

    async def _reconnect(self) -> bool:
        self._reconnecting = True
        if self.clear_audio_on_drop:
            self._emit("audio.clear")
        self._emit("status", {"state": "reconnecting"})
        old = self._sock
        self._sock = None
        with contextlib.suppress(Exception):
            if old is not None:
                await old.close()
        try:
            await self._open(retries=RECONNECT_ATTEMPTS)
        except Exception as exc:  # noqa: BLE001
            _log.warning("voice %s reconnect failed (%s)", self.provider, type(exc).__name__)
            self._emit("error", {"code": "connection_lost"})
            await self._finish("connection_lost")
            return False
        finally:
            self._reconnecting = False
        self._emit("status", {"state": "reconnected"})
        return True

    async def _deadline(self) -> None:
        await asyncio.sleep(self._max_s)  # real clock: the cap is wall time, not the injected backoff sleep
        await self._finish("max_duration")

    async def _finish(self, reason: str) -> None:
        if self._done:
            return
        if reason == "max_duration" and self.clear_audio_on_drop:
            self._emit("audio.clear")
        await self._shutdown()
        self._emit("session.closed", {"reason": reason})
        self._done = True
        self._q.put_nowait(_END)

    async def _shutdown(self) -> None:
        self._closing = True
        goodbye = self._goodbye_message()
        if goodbye is not None and self._sock is not None:
            with contextlib.suppress(Exception):
                await self._sock.send(json.dumps(goodbye))
        if self._sock is not None:
            with contextlib.suppress(Exception):
                await self._sock.close()
        me = asyncio.current_task()
        others = [t for t in self._tasks if t is not me]
        for t in others:
            t.cancel()
        await asyncio.gather(*others, return_exceptions=True)

    async def close(self) -> None:
        if self._done:
            return
        await self._shutdown()
        self._done = True
        self._q.put_nowait(_END)

    async def events(self) -> AsyncIterator[VoiceEvent]:
        while True:
            item = await self._q.get()
            if item is _END:
                return
            yield item


class _Reconnect(Exception):
    """Raised by a handler when the upstream asked for a new connection (e.g. `connection_lost`)."""
