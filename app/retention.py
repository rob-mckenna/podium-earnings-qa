"""Retention for practice, rehearsal, match-log and live data (#34 L3, #53, #59, SQUAD_BOOTSTRAP.md §6).

`practice_attempt` rows (by `ts`) and `rehearsal_session` rows (by `started_at`, open or ended) older than
`ATTEMPT_RETENTION_DAYS` (default 30) are deleted, with their `rehearsal_turn` rows. `match_log` rows
(by `ts`) are deleted after the same window whatever their mode (`ask`, `flashcard`, `rehearsal`, `live`),
except `eval` rows: the evaluation suite asks only synthetic questions from `data/`, and M7 reads those rows.
`live_session` rows (by `created_at`, open or ended) go after the same window, with their `live_event` and
`selection_audit` rows. The app purges once at startup and then every `PURGE_INTERVAL_S` from a background
task; it runs as a single instance, so there is no scheduler or lock. A failed purge logs a warning and waits
for the next run. Logs and spans carry counts only.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime, timedelta
from typing import Any

from opentelemetry import trace

PURGE_INTERVAL_S = 86_400.0
TABLES = (
    "practice_attempt",
    "rehearsal_session",
    "rehearsal_turn",
    "match_log",
    "live_session",
    "live_event",
    "selection_audit",
)

_log = logging.getLogger(__name__)
_tracer = trace.get_tracer("podium.retention")


def purge_expired(store: Any, days: int, now: datetime | None = None) -> dict[str, int]:
    """Delete rows strictly older than `now - days`; a row exactly at the cutoff is kept."""
    cutoff = (now or datetime.now(UTC)) - timedelta(days=days)
    with _tracer.start_as_current_span(
        "retention.purge", record_exception=False, set_status_on_exception=False
    ) as span:
        span.set_attribute("podium.retention_days", days)
        try:
            counts = store.purge_before(cutoff)
        except Exception as exc:
            span.add_event("exception", {"exception.type": type(exc).__name__})
            span.set_status(trace.Status(trace.StatusCode.ERROR))
            raise
        for table in TABLES:
            span.set_attribute(f"podium.purged.{table}", int(counts.get(table, 0)))
    _log.info(
        "retention purge (%d days): practice_attempt=%d rehearsal_session=%d rehearsal_turn=%d match_log=%d "
        "live_session=%d live_event=%d selection_audit=%d",
        days,
        *(int(counts.get(t, 0)) for t in TABLES),
    )
    return counts


def purge_safely(store: Any, days: int, now: datetime | None = None) -> dict[str, int] | None:
    """`purge_expired` that never raises: errors are logged by type only (messages can echo row data)."""
    return _purge_current(lambda: store, days, now)


def _purge_current(
    store_fn: Callable[[], Any], days: int, now: datetime | None = None
) -> dict[str, int] | None:
    try:
        return purge_expired(store_fn(), days, now)
    except Exception as exc:  # noqa: BLE001 - a failed purge must not stop the app; the next run retries
        _log.warning("retention purge failed (%s); retrying at the next scheduled run", type(exc).__name__)
        return None


async def run_retention(
    store_fn: Callable[[], Any],
    days: int,
    interval_s: float = PURGE_INTERVAL_S,
    sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
) -> None:
    """Purge now, then every `interval_s`, until cancelled. The purge (and the store lookup) runs in a worker
    thread inside the error guard, so no failure ends the loop. Shutdown can wait up to about 3 x 60 s
    (PostgreSQL attempts x PURGE_TIMEOUT_S, plus backoff) for a purge that is already running."""
    while True:
        await asyncio.to_thread(_purge_current, store_fn, days)
        await sleep(interval_s)
