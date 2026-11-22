"""Fake upstream WebSocket for the voice adapters: no network, scripted server events."""

from __future__ import annotations

import asyncio
import json
from typing import Any

from websockets.exceptions import ConnectionClosedError, ConnectionClosedOK


class FakeSocket:
    def __init__(self) -> None:
        self.sent: list[dict[str, Any]] = []
        self.closed = False
        self._in: asyncio.Queue[Any] = asyncio.Queue()

    async def send(self, data: str) -> None:
        if self.closed:
            raise ConnectionClosedError(None, None)
        self.sent.append(json.loads(data))

    async def recv(self) -> str:
        item = await self._in.get()
        if isinstance(item, BaseException):
            raise item
        return item

    async def close(self) -> None:
        if not self.closed:
            self.closed = True
            self._in.put_nowait(ConnectionClosedOK(None, None))

    def push(self, event: dict[str, Any]) -> None:
        self._in.put_nowait(json.dumps(event))

    def drop(self) -> None:
        self._in.put_nowait(ConnectionClosedError(None, None))

    def of_type(self, type_: str) -> list[dict[str, Any]]:
        return [e for e in self.sent if e.get("type") == type_]


class FakeConnector:
    """`connect(url, headers)` that hands out the given sockets in order; `fail_first` connects raise OSError."""

    def __init__(self, *sockets: FakeSocket, fail_first: int = 0) -> None:
        self.sockets = list(sockets)
        self.calls: list[tuple[str, dict[str, str]]] = []
        self.fail_first = fail_first

    async def __call__(self, url: str, headers: dict[str, str]) -> FakeSocket:
        self.calls.append((url, dict(headers)))
        if self.fail_first > 0:
            self.fail_first -= 1
            raise OSError("connect failed")
        if not self.sockets:
            raise OSError("no more sockets")
        return self.sockets.pop(0)


async def settle(seconds: float = 0.05) -> None:
    await asyncio.sleep(seconds)


async def drain(session, count: int, timeout: float = 2.0) -> list:
    """Collect `count` events from a voice session."""
    out: list = []

    async def run() -> None:
        async for ev in session.events():
            out.append(ev)
            if len(out) >= count:
                return

    await asyncio.wait_for(run(), timeout)
    return out


async def no_sleep(_: float) -> None:
    return None
