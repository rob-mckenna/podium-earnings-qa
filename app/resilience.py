"""Shared retry/timeout/span helper for every external call (guardrail 19, SQUAD_BOOTSTRAP.md section 13).

Every adapter that talks to Azure wraps the call in `retry_call` / `aretry_call`: a per-attempt timeout,
at most 2 retries with full jitter, and an OpenTelemetry span. Arguments and results are never logged or
attached to spans (they may contain tokens, audio or internal text); only the operation name is recorded.
"""

from __future__ import annotations

import asyncio
import logging
import random
import time
from collections.abc import Awaitable, Callable, Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass

from opentelemetry import trace

MAX_RETRIES = 2
DEFAULT_TIMEOUT_S = 30.0
BASE_BACKOFF_S = 0.25
MAX_BACKOFF_S = 4.0


@dataclass(frozen=True)
class CallBudget:
    """Tighter limits for calls a person is waiting on (live mode). `timeouts_s` maps an operation-name prefix
    to a per-attempt timeout; operations it does not name keep theirs. Retries stay within MAX_RETRIES."""

    timeouts_s: tuple[tuple[str, float], ...]
    retries: int
    max_retry_after_s: float

    def timeout_for(self, name: str, timeout_s: float) -> float:
        for prefix, limit in self.timeouts_s:
            if name.startswith(prefix):
                return min(timeout_s, limit)
        return timeout_s


# M6 D2 (p95 <= 2.5 s): a live part that cannot be looked up within a few seconds abstains rather than
# stalling the call (Rob: search failure mid-call = abstain only). Measured p95s: embed 0.4 s, search 0.2 s,
# split 1.8 s, pick 2.2 s (m6-azure-eval); each limit leaves at least 2.5x headroom over its stage's p95.
LIVE_BUDGET = CallBudget(
    timeouts_s=(("openai.embeddings", 2.5), ("search.query", 2.5), ("openai.chat.", 6.0)),
    retries=1,
    max_retry_after_s=1.0,
)

_budget: ContextVar[CallBudget | None] = ContextVar("podium_call_budget", default=None)


def current_budget() -> CallBudget | None:
    return _budget.get()


@contextmanager
def call_budget(budget: CallBudget | None) -> Iterator[None]:
    """Run the block's external calls under `budget` (None = the defaults)."""
    token = _budget.set(budget)
    try:
        yield
    finally:
        _budget.reset(token)


def _limits(name: str, timeout_s: float, retries: int) -> tuple[float, int, float]:
    retries = min(max(retries, 0), MAX_RETRIES)
    budget = _budget.get()
    if budget is None:
        return timeout_s, retries, MAX_RETRY_AFTER_S
    return budget.timeout_for(name, timeout_s), min(retries, budget.retries), budget.max_retry_after_s


_log = logging.getLogger(__name__)
_tracer = trace.get_tracer("podium.external")


def _backoff(attempt: int, rng: random.Random | None) -> float:
    ceiling = min(MAX_BACKOFF_S, BASE_BACKOFF_S * (2**attempt))
    return (rng or random).uniform(0, ceiling)


def _status(exc: BaseException) -> int | None:
    code = getattr(exc, "status_code", None)
    if code is None:
        code = getattr(getattr(exc, "response", None), "status_code", None)
    return code if isinstance(code, int) else None


def _retryable(exc: BaseException) -> bool:
    """4xx means the request itself is wrong; only 408 and 429 are worth repeating."""
    code = _status(exc)
    return code is None or not (400 <= code < 500) or code in (408, 429)


MAX_RETRY_AFTER_S = 10.0


def _retry_after(exc: BaseException, cap_s: float = MAX_RETRY_AFTER_S) -> float:
    """Seconds a 429/503 asks us to wait, capped so a request never stalls; 0 when absent or not numeric."""
    headers = getattr(getattr(exc, "response", None), "headers", None)
    try:
        return min(max(float(headers.get("retry-after")), 0.0), cap_s) if headers else 0.0
    except (TypeError, ValueError):
        return 0.0


def _record_failure(span: trace.Span, exc: BaseException) -> None:
    """Exception messages can echo internal text (e.g. SQL DETAIL lines): record only type and a safe code."""
    code = _status(exc)
    safe = f"http_{code}" if code else "error"
    span.add_event("exception", {"exception.type": type(exc).__name__, "podium.error_code": safe})
    span.set_status(trace.Status(trace.StatusCode.ERROR))


def retry_call[T](
    op: Callable[[float], T],
    *,
    name: str,
    timeout_s: float = DEFAULT_TIMEOUT_S,
    retries: int = MAX_RETRIES,
    retry_on: tuple[type[BaseException], ...] = (Exception,),
    sleep: Callable[[float], None] = time.sleep,
    rng: random.Random | None = None,
) -> T:
    """Run `op(timeout_s)`; `op` must pass the timeout to the underlying client."""
    timeout_s, retries, retry_after_cap = _limits(name, timeout_s, retries)
    with _tracer.start_as_current_span(name, record_exception=False, set_status_on_exception=False) as span:
        for attempt in range(retries + 1):
            try:
                return op(timeout_s)
            except retry_on as exc:
                span.set_attribute("podium.attempts", attempt + 1)
                if attempt >= retries or not _retryable(exc):
                    _record_failure(span, exc)
                    raise
                _log.warning("%s failed (%s); retry %d/%d", name, type(exc).__name__, attempt + 1, retries)
                sleep(max(_backoff(attempt, rng), _retry_after(exc, retry_after_cap)))
    raise AssertionError("unreachable")


async def aretry_call[T](
    op: Callable[[], Awaitable[T]],
    *,
    name: str,
    timeout_s: float = DEFAULT_TIMEOUT_S,
    retries: int = MAX_RETRIES,
    retry_on: tuple[type[BaseException], ...] = (Exception,),
    sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
    rng: random.Random | None = None,
) -> T:
    """Async variant: each attempt is bounded by `asyncio.timeout(timeout_s)`."""
    timeout_s, retries, retry_after_cap = _limits(name, timeout_s, retries)
    with _tracer.start_as_current_span(name, record_exception=False, set_status_on_exception=False) as span:
        for attempt in range(retries + 1):
            try:
                async with asyncio.timeout(timeout_s):
                    return await op()
            except retry_on as exc:
                span.set_attribute("podium.attempts", attempt + 1)
                if attempt >= retries or not _retryable(exc):
                    _record_failure(span, exc)
                    raise
                _log.warning("%s failed (%s); retry %d/%d", name, type(exc).__name__, attempt + 1, retries)
                await sleep(max(_backoff(attempt, rng), _retry_after(exc, retry_after_cap)))
    raise AssertionError("unreachable")
