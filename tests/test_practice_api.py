"""POST /api/practice/ask and /transcribe (mock mode)."""

import json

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
