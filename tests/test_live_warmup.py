"""M6 latency option F: one cheap warm-up per live adapter (embedding, search, chat) at live session start.

Mock mode: fake adapters record each ping. The warm-up never writes, never blocks the start beyond its short
limit, logs failures by error type only, and is one OpenTelemetry span.
"""

from __future__ import annotations

import asyncio
import logging
import threading
import time
import types

from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

from app.live import transport, warmup
from app.live.transport import LiveHandle
from app.resilience import LIVE_BUDGET, current_budget
from tests.conftest import make_settings
from tests.live_fakes import new_session

TOKEN = "eyJhbGciOiJSUzI1NiJ9.secret-bearer-token"


class Pinged:
    def __init__(self, name: str, calls: list[str], fail: Exception | None = None) -> None:
        self.name, self.calls, self.fail, self.budgets = name, calls, fail, []

    def ping(self) -> None:
        self.budgets.append(current_budget())
        self.calls.append(self.name)
        if self.fail is not None:
            raise self.fail


class NoWrites:
    def __getattr__(self, name):
        raise AssertionError(f"warm-up touched the store: {name}")


def adapters(calls: list[str], fail: dict[str, Exception] | None = None) -> types.SimpleNamespace:
    fail = fail or {}
    return types.SimpleNamespace(
        embedder=Pinged("embedding", calls, fail.get("embedding")),
        picker=Pinged("chat", calls, fail.get("chat")),
        splitter=Pinged("splitter", calls),
        retrievers={
            "search": Pinged("search", calls, fail.get("search")),
            "pgvector": Pinged("pgvector", calls),
        },
        store=NoWrites(),
    )


def test_one_ping_per_live_adapter_under_the_live_budget():
    calls: list[str] = []
    fake = adapters(calls)
    assert warmup.warm_up(fake, "search") == {"embedding": "ok", "search": "ok", "chat": "ok"}
    assert sorted(calls) == ["chat", "embedding", "search"]
    assert fake.embedder.budgets == [LIVE_BUDGET]
    calls.clear()
    assert warmup.warm_up(fake, "pgvector")["search"] == "ok"
    assert "pgvector" in calls and "search" not in calls


def test_mock_adapters_without_a_ping_are_skipped():
    fake = types.SimpleNamespace(embedder=object(), picker=object(), retrievers={}, store=NoWrites())
    assert warmup.warm_up(fake, "search") == {"embedding": "skipped", "search": "skipped", "chat": "skipped"}


def test_failures_are_logged_by_error_type_only_and_ignored(caplog):
    calls: list[str] = []
    fake = adapters(calls, {"search": PermissionError(f"Bearer {TOKEN}"), "chat": TimeoutError(TOKEN)})
    with caplog.at_level(logging.DEBUG):
        statuses = warmup.warm_up(fake, "search")
    assert statuses == {"embedding": "ok", "search": "failed", "chat": "failed"}
    assert "PermissionError" in caplog.text and "TimeoutError" in caplog.text
    assert TOKEN not in caplog.text and "secret" not in caplog.text


def test_warm_up_is_one_span_with_the_outcome_per_adapter(monkeypatch):
    exporter = InMemorySpanExporter()
    provider = TracerProvider()
    provider.add_span_processor(SimpleSpanProcessor(exporter))
    monkeypatch.setattr(warmup, "_tracer", provider.get_tracer("test"))
    calls: list[str] = []
    warmup.warm_up(adapters(calls, {"chat": RuntimeError(TOKEN)}), "search")
    (span,) = [s for s in exporter.get_finished_spans() if s.name == "live.warm_up"]
    assert span.attributes["podium.retriever"] == "search"
    assert span.attributes["podium.warm_up.embedding"] == "ok"
    assert span.attributes["podium.warm_up.chat"] == "failed"
    assert TOKEN not in str(dict(span.attributes))


def _handle(warm_up):
    session, collector, clock, _ = new_session(script_id=None)
    handle = LiveHandle(session, settings=make_settings(), clock=clock, script=None, warm_up=warm_up)
    return handle, session


def test_the_session_starts_without_waiting_past_the_warm_up_limit(monkeypatch):
    monkeypatch.setattr(transport, "WARM_UP_WAIT_S", 0.05)
    release = threading.Event()
    started = threading.Event()

    def slow():
        started.set()
        release.wait(5)

    handle, session = _handle(slow)

    async def go():
        t0 = time.perf_counter()
        await handle.start()
        took = time.perf_counter() - t0
        handle.finish()
        return took

    try:
        took = asyncio.run(go())
    finally:
        release.set()
    assert started.is_set() and session.status == "running" and took < 1.0


def test_a_failing_warm_up_never_stops_the_session_start():
    def broken():
        raise RuntimeError(TOKEN)

    handle, session = _handle(broken)

    async def go():
        await handle.start()
        handle.finish()

    asyncio.run(go())
    assert session.status == "running"


def test_the_app_warms_the_live_adapters_at_session_start(monkeypatch):
    from tests.test_live_api import create, live_app

    seen: list[tuple[object, str]] = []
    monkeypatch.setattr("app.live.api.warm_up", lambda a, r: seen.append((a, r)) or {})
    with live_app() as client:
        session_id = create(client)["session_id"]
        assert seen == []
        assert client.post(f"/api/live/sessions/{session_id}/start").status_code == 200
        assert client.post(f"/api/live/sessions/{session_id}/stop").status_code == 200
        assert seen == [(client.app.state.adapters, client.app.state.settings.retriever)]
