"""Live session warm-up (M6 latency option F): one cheap call per adapter a live question uses (embedding,
the session's retriever, chat), so the first question does not pay for a cold connection and token.

The calls are the adapters' existing pings on the shared keep-alive clients (#106): no answer text, no
database writes. They run in parallel under the live call budget; a failure is logged by adapter and error
type only (never the message, which may carry a token) and otherwise ignored. One span, `live.warm_up`.
"""

from __future__ import annotations

import contextvars
import logging
from concurrent.futures import ThreadPoolExecutor
from typing import Any

from opentelemetry import trace

from app.resilience import LIVE_BUDGET, call_budget

log = logging.getLogger("app.live")
_tracer = trace.get_tracer("podium.live")


def _ping(name: str, adapter: Any) -> str:
    ping = getattr(adapter, "ping", None)
    if ping is None:
        return "skipped"  # mock adapters: nothing to warm
    try:
        ping()
    except Exception as exc:  # noqa: BLE001 - a failed warm-up only means the first question is cold
        log.warning("live warm-up failed: adapter=%s error=%s", name, type(exc).__name__)
        return "failed"
    return "ok"


def warm_up(adapters: Any, retriever: str) -> dict[str, str]:
    """Ping the embedding, `retriever` and chat adapters once each; returns `ok|failed|skipped` per adapter.
    Never raises."""
    targets = {
        "embedding": getattr(adapters, "embedder", None),
        "search": (getattr(adapters, "retrievers", None) or {}).get(retriever),
        "chat": getattr(adapters, "picker", None),
    }
    with (
        _tracer.start_as_current_span(
            "live.warm_up", record_exception=False, set_status_on_exception=False
        ) as span,
        call_budget(LIVE_BUDGET),
    ):
        span.set_attribute("podium.retriever", retriever)
        with ThreadPoolExecutor(len(targets), thread_name_prefix="live-warm-up") as pool:
            # Each ping keeps this span as its parent and the live budget (both are context variables).
            futures = {
                name: pool.submit(contextvars.copy_context().run, _ping, name, adapter)
                for name, adapter in targets.items()
            }
            statuses = {name: future.result() for name, future in futures.items()}
        for name, status in statuses.items():
            span.set_attribute(f"podium.warm_up.{name}", status)
    return statuses
