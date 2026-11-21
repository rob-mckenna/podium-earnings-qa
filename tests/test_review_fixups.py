"""Final review fix-ups: span hygiene (H1), guardrail-19 retries/timeouts (H2/N3), rationale logging (NB2)."""

from __future__ import annotations

import copy
import logging
import random
from types import SimpleNamespace

import pytest
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

from app import resilience
from app.resilience import aretry_call, retry_call

SECRET = "internal text: Contoso pipeline slipped"


class _HttpError(Exception):
    def __init__(self, status: int) -> None:
        super().__init__(SECRET)
        self.status_code = status


@pytest.fixture
def spans(monkeypatch):
    exporter = InMemorySpanExporter()
    provider = TracerProvider()
    provider.add_span_processor(SimpleSpanProcessor(exporter))
    monkeypatch.setattr(resilience, "_tracer", provider.get_tracer("test"))
    return exporter


def _dump(exporter) -> str:
    out = []
    for s in exporter.get_finished_spans():
        out.append(repr(dict(s.attributes or {})))
        out.append(str(s.status.description))
        for e in s.events:
            out.append(e.name + repr(dict(e.attributes or {})))
    return "\n".join(out)


def _boom(_t):
    raise RuntimeError(SECRET)


def test_exception_message_never_reaches_span_sync(spans):
    with pytest.raises(RuntimeError):
        retry_call(_boom, name="db.op", retries=0)
    dump = _dump(spans)
    assert SECRET not in dump and "RuntimeError" in dump


@pytest.mark.asyncio
async def test_exception_message_never_reaches_span_async(spans):
    async def boom():
        raise RuntimeError(SECRET)

    with pytest.raises(RuntimeError):
        await aretry_call(boom, name="db.op", retries=0)
    dump = _dump(spans)
    assert SECRET not in dump and "RuntimeError" in dump


@pytest.mark.parametrize("status,calls", [(400, 1), (404, 1), (422, 1), (408, 3), (429, 3), (500, 3)])
def test_client_errors_are_not_retried_except_408_429(status, calls):
    n = []

    def op(_t):
        n.append(1)
        raise _HttpError(status)

    with pytest.raises(_HttpError):
        retry_call(op, name="x", sleep=lambda _s: None, rng=random.Random(0))
    assert len(n) == calls


@pytest.mark.asyncio
async def test_client_errors_are_not_retried_async():
    n = []

    async def op():
        n.append(1)
        raise _HttpError(404)

    async def nosleep(_s):
        return None

    with pytest.raises(_HttpError):
        await aretry_call(op, name="x", sleep=nosleep)
    assert len(n) == 1


def test_response_status_on_wrapped_error_is_honoured():
    n = []

    class E(Exception):
        response = SimpleNamespace(status_code=403)

    def op(_t):
        n.append(1)
        raise E("x")

    with pytest.raises(E):
        retry_call(op, name="x", sleep=lambda _s: None)
    assert len(n) == 1


# ---------------------------------------------------------------- rationale logging (NB2)


def test_pick_rationale_is_not_logged_at_info(caplog, ingested):
    from app.models import PickResult
    from app.retrieval.core import RetrievalCore
    from tests.conftest import make_settings
    from tests.test_retrieval_core import EPS_Q

    adapters = copy.copy(ingested[0])

    class P:
        def pick(self, question, candidates):
            return PickResult(candidates[0].block_id, 0.95, SECRET)

    adapters.picker = P()
    caplog.set_level(logging.INFO)
    RetrievalCore(adapters, make_settings()).ask(EPS_Q)
    assert SECRET not in caplog.text
    assert not [r for r in caplog.records if hasattr(r, "rationale")]
