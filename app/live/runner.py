"""Plays a scripted session into a live session on a clock (M6 S2). The microphone path is S4."""

from __future__ import annotations

from typing import Any

from app.live.script import script_inputs
from app.live.session import LiveSession


async def _close_due(session: LiveSession, clock: Any, until: float | None) -> None:
    """Close every pending question whose silence window ends by `until` (all of them when None)."""
    while True:
        deadline = session.next_deadline()
        if deadline is None or (until is not None and deadline > until):
            return
        await clock.sleep_until(deadline)
        if not session.answer_due() and session.next_deadline() == deadline:
            return


async def run_script(session: LiveSession, script: dict[str, Any], clock: Any) -> None:
    base = clock.monotonic()
    for item in script_inputs(script, session.speed):
        target = base + item.at
        await _close_due(session, clock, target)
        await clock.sleep_until(target)
        if session.check_max_duration() or session.status != "running":
            return
        if item.kind == "partial":
            session.transcript_partial(
                item.segment_id, item.speaker_role, item.speaker_id, item.text, item.t_start
            )
        else:
            session.transcript_final(
                item.segment_id,
                item.speaker_role,
                item.speaker_id,
                item.text,
                item.t_start,
                item.t_end,
                item.markers,
            )
    await _close_due(session, clock, None)
    session.input_finished()
