"""M5: rehearsal REST + WebSocket API in mock mode (text-driven fake persona and coach)."""

from __future__ import annotations

import base64
import json
import random

import pytest
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter
from starlette.websockets import WebSocketDisconnect

from tests.conftest import client_for, make_settings
from tests.test_flashcards import PA

ANSWERS = {r["focus_question_id"]: r["answer"] for r in PA.values() if r["category"] == "paraphrase_correct"}


@pytest.fixture
def make_client(ingested):
    adapters, _ = ingested

    def build(role="Executive", **settings_kw):
        settings = make_settings(**settings_kw)
        client = client_for(adapters, settings, role)
        client.app.state.rehearsal_rng = random.Random(0)
        return client, adapters

    return build


def create(client, **body):
    body.setdefault("persona_id", "AN-1")
    body.setdefault("sections", ["Enterprise"])
    return client.post("/api/rehearsal/sessions", json=body)


def frames_until(ws, type_, limit=20):
    seen = []
    for _ in range(limit):
        msg = ws.receive_json()
        seen.append(msg)
        if msg["type"] == type_:
            return seen
    raise AssertionError(f"no {type_} frame in {[m['type'] for m in seen]}")


# ----------------------------------------------------------------------------- REST


def test_create_session_returns_persona_provider_and_ws_url(make_client):
    client, _ = make_client()
    res = create(client)
    assert res.status_code == 201
    body = res.json()
    assert body["persona"]["id"] == "AN-1" and body["persona"]["name"] == "Avery Chen"
    assert body["provider"] == "realtime" and body["sections"] == ["Enterprise"]
    assert body["ws_url"] == f"/ws/rehearsal/{body['session_id']}"
    assert body["max_minutes"] == 30 and body["ai_generated"] is True


def test_sections_default_to_the_persona_focus_sections(make_client):
    client, _ = make_client()
    assert create(client, sections=[]).json()["sections"] == ["Enterprise", "Health Benefits"]


def test_rejects_unknown_persona_section_and_blank_body(make_client):
    client, _ = make_client()
    assert create(client, persona_id="AN-99").status_code == 404
    assert create(client, sections=["Nope"]).status_code == 422
    assert client.post("/api/rehearsal/sessions", json={}).status_code == 422


@pytest.mark.parametrize("provider", ["gpt-live", "bogus"])
def test_undeployed_or_unknown_provider_is_409_with_a_clear_error(make_client, provider):
    client, _ = make_client()
    res = create(client, provider=provider)
    assert res.status_code == 409 and provider in res.json()["detail"]


def test_gpt_live_is_accepted_when_a_deployment_is_configured(make_client):
    client, _ = make_client(gpt_live_deployment="gpt-live-1")
    res = create(client, provider="gpt-live")
    assert res.status_code == 201 and res.json()["provider"] == "gpt-live"


def test_provider_availability_follows_the_configured_deployments():
    from app.rehearsal.session import provider_error

    az = {
        "mock_azure": False,
        "auth_mode": "easyauth",
        "azure_openai_endpoint": "https://x.example/openai/v1/",
    }
    assert provider_error(make_settings(), "realtime") is None
    assert "GPT_LIVE_DEPLOYMENT" in provider_error(make_settings(), "gpt-live")
    assert "VOICE_DEPLOYMENT" in provider_error(make_settings(**az), "realtime")
    assert "REALTIME_TRANSCRIBE_DEPLOYMENT" in provider_error(
        make_settings(**az, voice_deployment="v"), "realtime"
    )
    assert (
        provider_error(
            make_settings(**az, voice_deployment="v", realtime_transcribe_deployment="t"), "realtime"
        )
        is None
    )
    assert provider_error(make_settings(**az, gpt_live_deployment="g"), "gpt-live") is None
    assert "unknown" in provider_error(make_settings(), "bogus")


def test_default_provider_follows_voice_provider_setting(make_client):
    client, _ = make_client(voice_provider="gpt-live", gpt_live_deployment="gpt-live-1")
    assert create(client).json()["provider"] == "gpt-live"


# ----------------------------------------------------------------------------- WebSocket


def assert_rejected(client, path):
    """Accepted then closed with 1008, so the browser sees the code rather than a failed handshake."""
    with client.websocket_connect(path) as ws, pytest.raises(WebSocketDisconnect) as exc:
        ws.receive_json()
    assert exc.value.code == 1008
    assert exc.value.reason == "session_unavailable"


def test_only_the_owner_can_connect(make_client):
    client, adapters = make_client("Executive")
    sid = create(client).json()["session_id"]
    for role in ("IR", "Admin"):
        other = client_for(adapters, client.app.state.settings, role)
        other.app.state.rehearsals = client.app.state.rehearsals
        assert_rejected(other, f"/ws/rehearsal/{sid}")
    assert_rejected(client, "/ws/rehearsal/nope")


def test_a_session_has_one_connection_at_a_time(make_client):
    client, _ = make_client()
    sid = create(client).json()["session_id"]
    with client.websocket_connect(f"/ws/rehearsal/{sid}") as ws:
        frames_until(ws, "figures.panel")
        assert_rejected(client, f"/ws/rehearsal/{sid}")


def test_text_driven_rehearsal_asks_shows_the_panel_grades_and_coaches(make_client):
    client, adapters = make_client()
    sid = create(client).json()["session_id"]
    with client.websocket_connect(f"/ws/rehearsal/{sid}") as ws:
        first = frames_until(ws, "figures.panel")
        question = next(f for f in first if f["type"] == "transcript" and f["speaker"] == "analyst")
        assert question["final"] is True and question["label"].startswith("AI")
        panel = first[-1]
        block = adapters.store.get_block(panel["block_id"])
        assert panel["bullets"] == block["answer_bullets"] and panel["figures"]
        ws.send_json({"type": "text", "text": ANSWERS[panel["block_id"]]})
        got = frames_until(ws, "scorecard")
        assert got[0] == {
            "type": "transcript",
            "speaker": "executive",
            "text": ANSWERS[panel["block_id"]],
            "final": True,
        }
        card = got[-1]
        assert card["block_id"] == panel["block_id"] and card["score"] == 1.0
        coach = frames_until(ws, "transcript")[-1]
        assert coach["speaker"] == "coach" and coach["label"].startswith("AI")
        nxt = frames_until(ws, "figures.panel")[-1]
        assert nxt["block_id"]
        ws.send_json({"type": "end"})
        assert frames_until(ws, "session.closed")[-1]["reason"] == "ended"


def test_turns_and_session_are_stored(make_client):
    client, adapters = make_client()
    created = create(client).json()
    sid = created["session_id"]
    with client.websocket_connect(f"/ws/rehearsal/{sid}") as ws:
        panel = frames_until(ws, "figures.panel")[-1]
        ws.send_json({"type": "text", "text": ANSWERS[panel["block_id"]]})
        frames_until(ws, "scorecard")
        ws.send_json({"type": "end"})
        frames_until(ws, "session.closed")
    session = adapters.store.get_rehearsal_session(sid)
    assert session["persona_id"] == "AN-1" and session["provider"] == "realtime"
    assert session["user_oid"] == client.get("/api/me").json()["oid"] and session["ended_at"]
    turns = adapters.store.list_rehearsal_turns(sid)
    assert [t["idx"] for t in turns] == list(range(len(turns)))
    assert turns[0]["role"] == "analyst" and turns[0]["block_id"] == panel["block_id"]
    executive = next(t for t in turns if t["role"] == "executive")
    assert executive["block_id"] == panel["block_id"] and executive["scorecard"]["score"] == 1.0
    assert any(t["role"] == "coach" for t in turns)


def test_audio_frames_are_validated(make_client):
    client, _ = make_client()
    sid = create(client).json()["session_id"]
    with client.websocket_connect(f"/ws/rehearsal/{sid}") as ws:
        frames_until(ws, "figures.panel")
        ws.send_json({"type": "audio", "data": base64.b64encode(b"\x00\x00" * 480).decode()})
        ws.send_json({"type": "audio", "data": "***"})
        assert ws.receive_json() == {"type": "error", "code": "bad_audio"}
        ws.send_json({"type": "audio", "data": base64.b64encode(b"\x00" * 200_000).decode()})
        assert ws.receive_json() == {"type": "error", "code": "audio_too_large"}
        ws.send_text("not json")
        assert ws.receive_json() == {"type": "error", "code": "bad_frame"}
        ws.send_json({"type": "mystery"})
        assert ws.receive_json() == {"type": "error", "code": "bad_frame"}


def test_session_ends_at_the_maximum_duration(make_client):
    client, _ = make_client(rehearsal_max_session_s=0.3)
    sid = create(client).json()["session_id"]
    with client.websocket_connect(f"/ws/rehearsal/{sid}") as ws:
        assert frames_until(ws, "session.closed", limit=40)[-1]["reason"] == "max_duration"


def test_no_frame_to_the_browser_contains_internal_text_or_a_token(make_client):
    client, adapters = make_client()
    internal = []
    for b in adapters.store.list_blocks():
        internal += adapters.store.get_block(b["id"], include_internal=True).get("internal_notes", [])
    sid = create(client).json()["session_id"]
    seen = []
    with client.websocket_connect(f"/ws/rehearsal/{sid}") as ws:
        for _ in range(3):
            seen += frames_until(ws, "figures.panel")
            ws.send_json({"type": "text", "text": "Our guidance is unchanged."})
            seen += frames_until(ws, "scorecard")
        ws.send_json({"type": "end"})
        seen += frames_until(ws, "session.closed")
    dump = json.dumps(seen)
    assert internal and not any(t in dump for t in internal)
    assert "Bearer" not in dump


def test_list_personas_returns_public_fields_only(make_client):
    client, _ = make_client()
    res = client.get("/api/rehearsal/personas")
    assert res.status_code == 200
    personas = res.json()["personas"]
    assert [p["id"] for p in personas][0] == "AN-1"
    assert {"id", "name", "firm", "focus_sections"} <= set(personas[0])
    assert "opener" not in personas[0] and "follow_up_probability" not in personas[0]
    assert res.json()["default_provider"] == "realtime"


# ----------------------------------------------------------------------------- AI labels (Rai F3)


def test_create_response_and_scorecard_carry_the_ai_labels(make_client):
    client, _ = make_client()
    created = create(client).json()
    assert created["labels"] == {"analyst": "AI analyst (simulated)", "coach": "AI coaching"}
    with client.websocket_connect(created["ws_url"]) as ws:
        panel = frames_until(ws, "figures.panel")[-1]
        ws.send_json({"type": "text", "text": ANSWERS[panel["block_id"]]})
        got = frames_until(ws, "scorecard")
        assert got[-1]["label"] == "AI coaching"
        assert frames_until(ws, "transcript")[-1]["label"] == "AI coaching"


# ----------------------------------------------------------------------------- incremental persistence


def test_turns_are_written_as_they_happen_not_at_the_end(make_client):
    client, adapters = make_client()
    sid = create(client).json()["session_id"]
    with client.websocket_connect(f"/ws/rehearsal/{sid}") as ws:
        panel = frames_until(ws, "figures.panel")[-1]
        assert [t["role"] for t in adapters.store.list_rehearsal_turns(sid)] == ["analyst"]
        ws.send_json({"type": "text", "text": ANSWERS[panel["block_id"]]})
        frames_until(ws, "scorecard")
        roles = [t["role"] for t in adapters.store.list_rehearsal_turns(sid)]
        assert roles[:3] == ["analyst", "executive", "coach"]
        assert adapters.store.get_rehearsal_session(sid)["ended_at"] is None


def test_persist_errors_are_logged_and_spanned_without_ending_the_session(make_client, monkeypatch, caplog):
    from app.rehearsal import api as rehearsal_api

    client, adapters = make_client()
    exporter = InMemorySpanExporter()
    provider = TracerProvider()
    provider.add_span_processor(SimpleSpanProcessor(exporter))
    monkeypatch.setattr(rehearsal_api, "_tracer", provider.get_tracer("test"))

    def boom(payload):
        raise RuntimeError("secret database detail")

    monkeypatch.setattr(adapters.store, "add_rehearsal_turn", boom)
    sid = create(client).json()["session_id"]
    caplog.set_level("WARNING")
    with client.websocket_connect(f"/ws/rehearsal/{sid}") as ws:
        frames_until(ws, "figures.panel")
        ws.send_json({"type": "end"})
        assert frames_until(ws, "session.closed")[-1]["reason"] == "ended"
    assert "RuntimeError" in caplog.text
    assert "secret database detail" not in caplog.text
    spans = [s for s in exporter.get_finished_spans() if s.name == "rehearsal.persist"]
    assert spans and any(
        event.attributes.get("exception.type") == "RuntimeError" for span in spans for event in span.events
    )


# ----------------------------------------------------------------------------- resume after a dropped socket


def test_a_dropped_socket_can_be_resumed_by_its_owner_within_the_grace_period(make_client):
    client, adapters = make_client()
    created = create(client).json()
    assert created["resume_grace_s"] == 60
    sid = created["session_id"]
    with client.websocket_connect(created["ws_url"]) as ws:
        first_panel = frames_until(ws, "figures.panel")[-1]
    assert adapters.store.get_rehearsal_session(sid)["ended_at"] is None
    with client.websocket_connect(created["ws_url"]) as ws:
        resumed = ws.receive_json()
        assert resumed["type"] == "session.resumed"
        assert [t["role"] for t in resumed["turns"]] == ["analyst"]
        assert resumed["turns"][0]["block_id"] == first_panel["block_id"]
        again = frames_until(ws, "figures.panel")
        assert again[-1]["block_id"] == first_panel["block_id"]
        ws.send_json({"type": "end"})
        assert frames_until(ws, "session.closed")[-1]["reason"] == "ended"
    turns = adapters.store.list_rehearsal_turns(sid)
    assert [t["idx"] for t in turns] == list(range(len(turns)))
    assert adapters.store.get_rehearsal_session(sid)["ended_at"]


def test_resume_is_owner_only_and_expires_after_the_grace_period(make_client):
    client, adapters = make_client(rehearsal_resume_grace_s=0)
    sid = create(client).json()["session_id"]
    with client.websocket_connect(f"/ws/rehearsal/{sid}") as ws:
        frames_until(ws, "figures.panel")
    assert_rejected(client, f"/ws/rehearsal/{sid}")
    assert adapters.store.get_rehearsal_session(sid)["ended_at"]


def test_a_finished_session_cannot_be_resumed(make_client):
    client, _ = make_client()
    sid = create(client).json()["session_id"]
    with client.websocket_connect(f"/ws/rehearsal/{sid}") as ws:
        frames_until(ws, "figures.panel")
        ws.send_json({"type": "end"})
        frames_until(ws, "session.closed")
    assert_rejected(client, f"/ws/rehearsal/{sid}")
