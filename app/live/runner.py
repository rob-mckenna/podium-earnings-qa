"""Plays a scripted session into a live session on a clock (M6 S2). The microphone path is S4."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from typing import Any

from app.live.script import script_inputs
from app.live.session import LiveSession

Call = Callable[..., Awaitable[Any]]


async def _direct(fn: Callable[..., Any], *args: Any) -> Any:
    return fn(*args)


async def _close_due(session: LiveSession, clock: Any, until: float | None, call: Call) -> None:
    """Close every pending question whose silence window ends by `until` (all of them when None)."""
    while True:
        deadline = await call(session.next_deadline)
        if deadline is None or (until is not None and deadline > until):
            return
        await clock.sleep_until(deadline)
        if not await call(session.answer_due) and await call(session.next_deadline) == deadline:
            return


async def run_script(
    session: LiveSession, script: dict[str, Any], clock: Any, call: Call | None = None
) -> None:
    """`call(fn, *args)` runs one session call; the transport passes one that runs it on the session's own
    executor, so neither the lock nor retrieval ever blocks the event loop (Security, #85 S3)."""
    call = call or _direct
    base = clock.monotonic()
    for item in script_inputs(script, session.speed):
        target = base + item.at
        await _close_due(session, clock, target, call)
        await clock.sleep_until(target)
        if await call(session.check_max_duration) or session.status != "running":
            return
        if item.kind == "partial":
            await call(
                session.transcript_partial,
                item.segment_id,
                item.speaker_role,
                item.speaker_id,
                item.text,
                item.t_start,
            )
        else:
            await call(
                session.transcript_final,
                item.segment_id,
                item.speaker_role,
                item.speaker_id,
                item.text,
                item.t_start,
                item.t_end,
                item.markers,
            )
    await _close_due(session, clock, None, call)
    await call(session.input_finished)
