"""Live pipeline clocks: the wall clock for the app and a virtual clock that makes replays deterministic."""

from __future__ import annotations

import asyncio
import time
from datetime import UTC, datetime, timedelta

LIVE_EPOCH = datetime(2027, 1, 29, 13, 0, tzinfo=UTC)


class RealClock:
    def now(self) -> datetime:
        return datetime.now(UTC)

    def monotonic(self) -> float:
        return time.monotonic()

    async def sleep_until(self, deadline: float) -> None:
        delay = deadline - time.monotonic()
        if delay > 0:
            await asyncio.sleep(delay)


class VirtualClock:
    """Time moves only when told to; `sleep_until` jumps straight to its deadline. Kept in whole microseconds
    so that repeated small advances compare exactly."""

    def __init__(self, start: datetime = LIVE_EPOCH) -> None:
        self._start = start
        self._us = 0

    def now(self) -> datetime:
        return self._start + timedelta(microseconds=self._us)

    def monotonic(self) -> float:
        return self._us / 1_000_000

    def advance(self, seconds: float) -> None:
        self._us += max(0, round(seconds * 1_000_000))

    async def sleep_until(self, deadline: float) -> None:
        self._us = max(self._us, round(deadline * 1_000_000))
        await asyncio.sleep(0)


def iso_ms(value: datetime) -> str:
    """UTC RFC 3339 with milliseconds, as the live envelope's `ts`."""
    return value.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%S.") + f"{value.microsecond // 1000:03d}Z"
