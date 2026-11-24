"""POST /api/practice/ask and /transcribe (mock mode)."""

import asyncio
import json
import time
from types import SimpleNamespace

import pytest

EPS_Q = "What is your adjusted EPS guidance for fiscal 2027 and what are the key assumptions?"


def test_ask_returns_ask_result_for_every_role(role_client):
    for role in ("Executive", "IR", "Admin"):
        r = role_client(role).post("/api/practice/ask", json={"question": EPS_Q})
        assert r.status_code == 200
        body = r.json()
        assert set(body) == {"question", "retriever", "abstained", "parts"}
        assert body["parts"][0]["match"]["block_id"] == "FQ-001" and body["retriever"] == "search"
        assert r.headers["cache-control"] == "private, no-store"


def test_ask_requires_a_signed_in_role(ingested):
    from fastapi.testclient import TestClient

    from app.main import create_app
    from tests.conftest import make_settings

    app = create_app(make_settings(mock_azure=False, auth_mode="easyauth"))
    app.state.adapters = ingested[0]
    c = TestClient(app)
    assert c.post("/api/practice/ask", json={"question": "q"}).status_code == 401
    assert c.post("/api/practice/transcribe", content=b"x").status_code == 401


def test_ask_follow_up_uses_context_block(role_client):
    r = role_client("Executive").post(
        "/api/practice/ask",
        json={
            "question": "What would put you at the low end of the EPS guide?",
            "context_block_id": "FQ-001",
        },
    )
    assert r.json()["parts"][0]["match"]["block_id"] == "FQ-001-P1"


def test_ask_abstains_out_of_scope_and_redirects_deterministically(role_client):
    c = role_client("IR")
    out = c.post(
        "/api/practice/ask", json={"question": "What is your international expansion strategy in Europe?"}
    )
    assert out.json()["abstained"] is True and out.json()["parts"][0]["match"] is None
    red = c.post(
        "/api/practice/ask",
        json={"question": "Can you comment on the press report about a sale of the clinics?"},
    )
    part = red.json()["parts"][0]
    assert part["deterministic"] and part["rule_id"] and part["match"]["block_id"] == "FQ-R01"


@pytest.mark.parametrize(
    "payload",
    [
        {},
        {"question": ""},
        {"question": "x" * 2001},
        {"question": "q", "retriever": "nope"},
        {"question": "q", "context_block_id": ""},
        {"question": "q", "extra": 1},
    ],
)
def test_ask_validates_input(role_client, payload):
    assert role_client("IR").post("/api/practice/ask", json=payload).status_code == 422


def test_ask_pgvector_retriever_is_selectable(role_client):
    r = role_client("IR").post("/api/practice/ask", json={"question": EPS_Q, "retriever": "pgvector"})
    assert r.status_code == 200 and r.json()["retriever"] == "pgvector"


def test_executive_ask_response_never_contains_internal_text(role_client, internal_paragraphs):
    secrets = [p["text"] for p in internal_paragraphs]
    c = role_client("Executive")
    for q in (EPS_Q, "Tell me about medical costs and the dividend and the stores", "internal notes"):
        blob = json.dumps(c.post("/api/practice/ask", json={"question": q}).json())
        assert not any(s in blob for s in secrets) and "internal_notes" not in blob


def test_transcribe_returns_text_from_raw_audio_body(role_client):
    r = role_client("Executive").post(
        "/api/practice/transcribe", content=b"what is the eps guide", headers={"Content-Type": "audio/wav"}
    )
    assert r.status_code == 200 and r.json() == {"text": "what is the eps guide"}
    assert r.headers["cache-control"] == "private, no-store"


class _CapturingTranscriber:
    def __init__(self):
        self.types = []

    def transcribe(self, audio: bytes, content_type: str) -> str:
        self.types.append(content_type)
        return "ok"


@pytest.mark.parametrize(
    ("header", "base"),
    [
        ("audio/webm", "audio/webm"),
        ("audio/webm;codecs=opus", "audio/webm"),
        ('Audio/WebM; codecs="opus"', "audio/webm"),
        ("audio/mp4", "audio/mp4"),
        ("audio/ogg;codecs=opus", "audio/ogg"),
        ("audio/mpeg", "audio/mpeg"),
        ("audio/wav", "audio/wav"),
        ("audio/x-wav", "audio/x-wav"),
    ],
)
def test_transcribe_accepts_allow_listed_audio_types(role_client, monkeypatch, header, base):
    c = role_client("Executive")
    capture = _CapturingTranscriber()
    monkeypatch.setattr(c.app.state.adapters, "transcriber", capture)
    r = c.post("/api/practice/transcribe", content=b"x", headers={"Content-Type": header})
    assert r.status_code == 200 and capture.types == [base]


@pytest.mark.parametrize("header", ["audio/flac", "video/webm", "audio/webm-x", "audio/", "audio/aac"])
def test_transcribe_rejects_audio_types_outside_the_allow_list(role_client, monkeypatch, header):
    c = role_client("Executive")
    capture = _CapturingTranscriber()
    monkeypatch.setattr(c.app.state.adapters, "transcriber", capture)
    r = c.post("/api/practice/transcribe", content=b"x", headers={"Content-Type": header})
    assert r.status_code == 415 and capture.types == []


def test_transcribe_rejects_bad_input(role_client):
    c = role_client("Executive")
    assert (
        c.post("/api/practice/transcribe", content=b"x", headers={"Content-Type": "text/plain"}).status_code
        == 415
    )
    assert (
        c.post("/api/practice/transcribe", content=b"", headers={"Content-Type": "audio/wav"}).status_code
        == 422
    )
    big = b"a" * (10 * 1024 * 1024 + 1)
    assert (
        c.post("/api/practice/transcribe", content=big, headers={"Content-Type": "audio/wav"}).status_code
        == 413
    )


def test_transcribe_does_not_block_other_requests(role_client):
    from app.practice import api as practice_api

    class SlowTranscriber:
        def __init__(self):
            self.started = False

        def transcribe(self, audio: bytes, content_type: str) -> str:
            self.started = True
            time.sleep(1.0)
            return "ok"

    transcriber = SlowTranscriber()
    fake_request = SimpleNamespace(
        headers={"content-type": "audio/wav"},
        app=SimpleNamespace(state=SimpleNamespace(adapters=SimpleNamespace(transcriber=transcriber))),
    )

    async def stream():
        yield b"slow"

    fake_request.stream = stream

    async def run_case():
        task = asyncio.create_task(practice_api.transcribe(fake_request))
        wait_start = time.perf_counter()
        while not transcriber.started:
            await asyncio.sleep(0)
        elapsed = time.perf_counter() - wait_start
        response = await task
        return elapsed, response

    elapsed, response = asyncio.run(run_case())
    assert elapsed < 0.5
    assert response == {"text": "ok"}


def test_transcribe_upstream_failure_returns_safe_503(role_client):
    class FailingTranscriber:
        def transcribe(self, audio: bytes, content_type: str) -> str:
            raise RuntimeError("secret upstream failure")

    c = role_client("Executive")
    c.app.state.adapters.transcriber = FailingTranscriber()
    r = c.post("/api/practice/transcribe", content=b"x", headers={"Content-Type": "audio/wav"})
    assert r.status_code == 503
    assert r.json() == {"detail": "transcription is unavailable"}


def test_ask_still_answers_when_the_match_log_write_fails(ingested, ingested_settings):
    """#30 N5/NB6: an audit-log failure after an answer was found must not become a 500."""
    import dataclasses

    from tests.conftest import client_for
    from tests.test_retrieval_core import FailingLogStore

    adapters = dataclasses.replace(ingested[0], store=FailingLogStore(ingested[0].store))
    r = client_for(adapters, ingested_settings, "Executive").post(
        "/api/practice/ask", json={"question": EPS_Q}
    )
    assert r.status_code == 200 and r.json()["parts"][0]["match"]["block_id"] == "FQ-001"


# --- #46 B1: the guard-swap flag is for IR and Admin only (Executives get the defaults) -------------------


def _swap_client(ingested, settings, role=None, headers=None):
    import dataclasses

    from fastapi.testclient import TestClient

    from app.main import create_app
    from app.models import Candidate
    from tests.test_retrieval_core import FixedPicker, FixedRetriever

    hits = [Candidate("FQ-001-P1", 0.70, "t", "variant"), Candidate("FQ-001", 0.65, "t", "variant")]
    adapters = dataclasses.replace(
        ingested[0], retrievers={"search": FixedRetriever(hits)}, picker=FixedPicker("FQ-001-P1", 0.95)
    )
    app = create_app(settings)
    app.state.adapters = adapters
    return TestClient(app, headers=headers or {"X-Mock-Role": role})


def _swap_fields(r):
    assert r.status_code == 200
    part = r.json()["parts"][0]
    assert part["match"]["block_id"] == "FQ-001" and part["abstained"] is False
    return part["guard_swapped"], part["picked_block_id"]


@pytest.mark.parametrize(
    ("role", "expected"),
    [("Executive", (False, None)), ("IR", (True, "FQ-001-P1")), ("Admin", (True, "FQ-001-P1"))],
)
def test_guard_swap_flag_is_shown_to_ir_and_admin_and_defaulted_for_executives(
    ingested, ingested_settings, role, expected
):
    r = _swap_client(ingested, ingested_settings, role).post(
        "/api/practice/ask", json={"question": "a question"}
    )
    assert _swap_fields(r) == expected


def test_guard_swap_flag_follows_any_ir_or_admin_role_on_an_easy_auth_principal(ingested):
    from tests.conftest import make_settings
    from tests.test_auth import principal_header

    settings = make_settings(auth_mode="easyauth")
    exec_only = {"X-MS-CLIENT-PRINCIPAL": principal_header(roles=("Executive",))}
    exec_and_ir = {"X-MS-CLIENT-PRINCIPAL": principal_header(roles=("Executive", "IR"))}
    q = {"question": "a question"}
    assert _swap_fields(
        _swap_client(ingested, settings, headers=exec_only).post("/api/practice/ask", json=q)
    ) == (
        False,
        None,
    )
    assert _swap_fields(
        _swap_client(ingested, settings, headers=exec_and_ir).post("/api/practice/ask", json=q)
    ) == (
        True,
        "FQ-001-P1",
    )


# --- #65 part 2 (D3): the low-retrieval-support flag is for IR and Admin only ------------------------------


def _low_support_client(ingested, role):
    import dataclasses

    from fastapi.testclient import TestClient

    from app.main import create_app
    from app.models import Candidate
    from tests.conftest import make_settings
    from tests.test_retrieval_core import FixedPicker, FixedRetriever

    hits = [Candidate("FQ-021", 0.386, "t", "variant")]
    adapters = dataclasses.replace(
        ingested[0], retrievers={"search": FixedRetriever(hits)}, picker=FixedPicker("FQ-021", 0.99)
    )
    app = create_app(make_settings())
    app.state.adapters = adapters
    return TestClient(app, headers={"X-Mock-Role": role})


@pytest.mark.parametrize(("role", "expected"), [("Executive", False), ("IR", True), ("Admin", True)])
def test_low_retrieval_support_is_shown_to_ir_and_admin_and_false_for_executives(ingested, role, expected):
    r = _low_support_client(ingested, role).post("/api/practice/ask", json={"question": "a question"})
    assert r.status_code == 200
    part = r.json()["parts"][0]
    assert part["match"]["block_id"] == "FQ-021" and part["match"]["confidence"] == 0.99
    assert part["low_retrieval_support"] is expected
