"""IR key-point review endpoints (approved by Rob for M4; SQUAD_BOOTSTRAP.md section 7)."""

from __future__ import annotations

import pytest

from app.adapters.factory import build_adapters
from app.ingest.pipeline import ingest_collateral
from tests.conftest import client_for, make_settings

FQ = "FQ-001"
BASE = f"/api/flashcards/{FQ}/key-points"
ANSWER = "Nothing relevant to say here."


@pytest.fixture
def env(pdf_bytes):
    settings = make_settings()
    adapters = build_adapters(settings)
    ingest_collateral(pdf_bytes, "focus_questions.pdf", adapters, settings)
    return lambda role: client_for(adapters, settings, role)


def test_ir_and_admin_can_list_key_points(env):
    for role in ("IR", "Admin"):
        resp = env(role).get(BASE)
        assert resp.status_code == 200
        points = resp.json()["key_points"]
        assert points and all(p["id"].startswith(f"{FQ}-KP") for p in points)
        assert {"id", "text", "required", "figures", "source", "reviewed_by", "reviewed_at"} <= set(points[0])
        assert all(p["reviewed_by"] is None for p in points)


def test_executive_is_forbidden(env):
    client = env("Executive")
    assert client.get(BASE).status_code == 403
    assert client.patch(f"{BASE}/{FQ}-KP1", json={}).status_code == 403


def test_unknown_ids_return_404(env):
    client = env("IR")
    assert client.get("/api/flashcards/FQ-999/key-points").status_code == 404
    assert client.patch(f"{BASE}/{FQ}-KP99", json={"required": False}).status_code == 404
    assert client.patch(f"/api/flashcards/FQ-999/key-points/{FQ}-KP1", json={}).status_code == 404
    assert client.get("/api/flashcards/FQ-001-P1/key-points").status_code == 404


def test_update_persists_and_records_reviewer(env):
    client = env("IR")
    kp = client.get(BASE).json()["key_points"][0]
    resp = client.patch(f"{BASE}/{kp['id']}", json={"text": "Revenue grew 12.5% year over year."})
    assert resp.status_code == 200
    body = resp.json()
    assert body["text"] == "Revenue grew 12.5% year over year."
    assert body["reviewed_by"] and body["reviewed_at"]
    assert any(f["value"] == 12.5 for f in body["figures"])
    again = next(p for p in client.get(BASE).json()["key_points"] if p["id"] == kp["id"])
    assert again == body


def test_empty_patch_approves_as_is(env):
    client = env("Admin")
    kp = client.get(BASE).json()["key_points"][0]
    body = client.patch(f"{BASE}/{kp['id']}", json={}).json()
    assert body["text"] == kp["text"] and body["required"] == kp["required"]
    assert body["reviewed_by"]


def test_invalid_bodies_are_rejected(env):
    client = env("IR")
    kp_id = f"{BASE}/{FQ}-KP1"
    assert client.patch(kp_id, json={"text": "   "}).status_code == 422
    assert client.patch(kp_id, json={"text": "x" * 2000}).status_code == 422
    assert client.patch(kp_id, json={"source": "reference"}).status_code == 422


def test_grader_uses_reviewed_key_points(env):
    ir, executive = env("IR"), env("Executive")
    grade = f"/api/flashcards/{FQ}/grade"
    before = executive.post(grade, json={"answer_text": ANSWER, "input_mode": "text"}).json()
    ids = [p["key_point_id"] for p in before["points"] if p["required"]]
    assert len(ids) > 1 and before["score"] == 0.0
    for kp_id in ids[1:]:
        assert ir.patch(f"{BASE}/{kp_id}", json={"required": False}).status_code == 200
    after = executive.post(grade, json={"answer_text": ANSWER, "input_mode": "text"}).json()
    assert [p["required"] for p in after["points"]].count(True) == 1
    edited = ir.patch(f"{BASE}/{ids[0]}", json={"text": "Nothing relevant to say here."}).json()
    reply = executive.post(grade, json={"answer_text": ANSWER, "input_mode": "text"}).json()
    assert reply["score"] == 1.0 and edited["reviewed_by"]
    shown = next(p for p in reply["points"] if p["key_point_id"] == ids[0])
    assert shown["text"] == "Nothing relevant to say here."
