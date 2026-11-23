"""M4 Phase 1: flash-card API, key-point decomposition at ingestion, stores and Azure grading adapters."""

from __future__ import annotations

import json
import re

import pytest

from app.adapters.azure_grading import AzureCoach, AzureGrader, AzureKeyPointExtractor
from app.adapters.factory import build_adapters
from app.adapters.postgres import Database, PostgresStore
from app.ingest.pipeline import ingest_collateral
from app.models import KeyPoint, PointVerdict
from app.practice.figures import extract_figures
from app.practice.grading import grade_answer
from tests.conftest import DATA_DIR, make_settings
from tests.test_azure_adapters import _FakeChat, _FakePool, az_settings

PA = {
    r["id"]: r
    for r in (
        json.loads(line) for line in (DATA_DIR / "practice_answers.jsonl").read_text("utf-8").splitlines()
    )
}
CORRECT = PA["PA-001"]["answer"]
FQ001 = "FQ-001"


@pytest.fixture
def exec_client(role_client):
    return role_client("Executive")


def grade(client, block_id, answer, mode="text"):
    return client.post(f"/api/flashcards/{block_id}/grade", json={"answer_text": answer, "input_mode": mode})


def test_scorecard_matches_the_contract_shape(exec_client):
    res = grade(exec_client, FQ001, CORRECT, "voice")
    assert res.status_code == 200
    card = res.json()
    assert set(card) == {"block_id", "score", "points", "coaching"}
    assert card["block_id"] == FQ001 and card["score"] == 1.0
    for p in card["points"]:
        assert set(p) == {
            "key_point_id",
            "text",
            "required",
            "verdict",
            "evidence_quote",
            "figure_check",
            "page",
        }
        assert set(p["figure_check"]) == {"expected", "found", "result"}
        assert isinstance(p["page"], int)
        assert p["evidence_quote"] in CORRECT


def test_score_is_covered_required_over_required_and_figure_conflict_is_incorrect(exec_client):
    wrong = grade(exec_client, "FQ-011", PA["PA-026"]["answer"]).json()
    first = wrong["points"][0]
    assert first["verdict"] == "incorrect" and first["figure_check"]["result"] == "mismatch"
    required = [p for p in wrong["points"] if p["required"]]
    covered = [p for p in required if p["verdict"] == "covered"]
    assert wrong["score"] == pytest.approx(len(covered) / len(required))
    assert any("3.2" in str(f) for f in first["figure_check"]["expected"])


def test_coaching_is_labelled_generated_and_cites_block_and_page(exec_client):
    card = grade(exec_client, "FQ-011", PA["PA-026"]["answer"]).json()
    assert card["coaching"]
    for tip in card["coaching"]:
        assert tip["generated"] is True
        assert tip["cites"][0]["block_id"] == "FQ-011" and isinstance(tip["cites"][0]["page"], int)


def test_mock_coaching_names_the_gap_by_topic_and_page_without_key_point_text_or_figures(
    exec_client, ingested
):
    card = grade(exec_client, "FQ-011", PA["PA-026"]["answer"]).json()
    topic = ingested[0].store.get_block("FQ-011")["topic"]
    key_point_text = [p["text"] for p in card["points"]]
    assert card["coaching"]
    for tip in card["coaching"]:
        text = tip["tip"]
        page_ref = f"page {tip['cites'][0]['page']}"
        assert topic in text and page_ref in text
        assert not extract_figures(text.replace(page_ref, ""))
        assert not any(kp.lower() in text.lower() for kp in key_point_text)


def test_attempt_is_stored_with_input_mode(role_client, ingested):
    import uuid

    from app.auth import _MOCK_NAMESPACE

    grade(role_client("IR"), FQ001, CORRECT, "voice")
    attempts = ingested[0].store.list_attempts(str(uuid.uuid5(_MOCK_NAMESPACE, "IR")), FQ001)
    stored = [a for a in attempts if a["input_mode"] == "voice"]
    assert stored and stored[-1]["score"] == 1.0 and stored[-1]["answer_text"] == CORRECT


def test_grade_rejects_bad_input_and_unknown_cards(exec_client):
    assert grade(exec_client, "FQ-NOPE", "x").status_code == 404
    assert grade(exec_client, "FQ-001-P1", "x").status_code in (404, 503)
    assert (
        exec_client.post(
            f"/api/flashcards/{FQ001}/grade", json={"answer_text": "x", "input_mode": "fax"}
        ).status_code
        == 422
    )
    assert exec_client.post(f"/api/flashcards/{FQ001}/grade", json={"input_mode": "text"}).status_code == 422
    assert grade(exec_client, FQ001, "   ").status_code == 422


def test_next_filters_and_never_returns_answer_or_internal_text(exec_client, ingested):
    card = exec_client.get("/api/flashcards/next", params={"section": "Enterprise"}).json()
    assert set(card) == {"block_id", "question", "section", "topic", "executive_id", "speaker", "pages"}
    assert card["section"] == "Enterprise"
    cfo = exec_client.get("/api/flashcards/next", params={"executive_id": "EX-CFO"}).json()
    assert cfo["executive_id"] == "EX-CFO"
    body = json.dumps(card)
    block = ingested[0].store.get_block(card["block_id"], include_internal=True)
    assert all(note not in body for note in block["internal_notes"])
    assert all(bullet not in body for bullet in block["answer_bullets"])
    assert exec_client.get("/api/flashcards/next", params={"section": "Nowhere"}).status_code == 404
    assert exec_client.get("/api/flashcards/next", params={"strategy": "easiest"}).status_code == 422


@pytest.fixture
def fresh(pdf_bytes):
    from tests.conftest import client_for

    settings = make_settings()
    adapters = build_adapters(settings)
    ingest_collateral(pdf_bytes, "focus_questions.pdf", adapters, settings)
    return lambda role: client_for(adapters, settings, role)


def _weakest(client, **params):
    return client.get("/api/flashcards/next", params={"strategy": "weakest", **params}).json()["block_id"]


def test_weakest_serves_lowest_latest_score_then_unattempted_then_mastered(fresh):
    client = fresh("Executive")
    only = {"section": "Enterprise", "executive_id": "EX-CFO"}
    cards = {
        c: None
        for c in (client.get("/api/flashcards/next", params=only).json()["block_id"] for _ in range(60))
    }
    ids = sorted(cards)
    assert len(ids) >= 3
    weak, mastered = ids[0], ids[1]
    grade(client, weak, "Nothing relevant to say here.")
    grade(client, mastered, PA["PA-001"]["answer"] if mastered == FQ001 else _reference_answer(mastered))
    first = _weakest(client, **only)
    assert first == weak
    grade(client, weak, "Still nothing relevant.")
    assert _weakest(client, **only) == weak
    attempted = {weak, mastered}
    unattempted = [i for i in ids if i not in attempted]
    # the weak card is served first; after it is answered fully it drops behind the unattempted ones
    grade(client, weak, _reference_answer(weak))
    assert _weakest(client, **only) in unattempted


def _reference_answer(block_id):
    fq = next(
        q
        for q in json.loads((DATA_DIR / "focus_questions.json").read_text("utf-8"))["focus_questions"]
        if q["id"] == block_id
    )
    return " ".join(kp["text"] + "." for kp in fq["key_points"])


def test_weakest_ignores_other_users_attempts(fresh):
    ir, executive = fresh("IR"), fresh("Executive")
    only = {"section": "Enterprise"}
    ids = sorted({executive.get("/api/flashcards/next", params=only).json()["block_id"] for _ in range(80)})
    assert len(ids) > 2
    grade(ir, ids[-1], "Nothing relevant to say here.")
    assert _weakest(ir, **only) == ids[-1]
    assert _weakest(executive, **only) == ids[0]


def test_unknown_role_is_rejected(ingested, ingested_settings):
    from tests.conftest import client_for

    client = client_for(ingested[0], ingested_settings, "Nobody")
    assert client.get("/api/flashcards/next").status_code in (400, 401, 403)
    assert grade(client, FQ001, "x").status_code in (400, 401, 403)


# ---------------------------------------------------------------- ingestion


def test_ingest_decomposes_key_points_and_keeps_reviewed_ones_when_unchanged(pdf_bytes):
    settings = make_settings()
    adapters = build_adapters(settings)
    ingest_collateral(pdf_bytes, "focus_questions.pdf", adapters, settings)
    kps = adapters.store.list_key_points(FQ001)
    assert [k.id for k in kps][:2] == ["FQ-001-KP1", "FQ-001-KP2"] and all(
        k.source == "reference" for k in kps
    )
    adapters.store.replace_key_points(FQ001, [KeyPoint("FQ-001-KP1", "IR edited point")])
    ingest_collateral(pdf_bytes, "focus_questions.pdf", adapters, settings, force=True)
    assert [k.text for k in adapters.store.list_key_points(FQ001)] == ["IR edited point"]


# ---------------------------------------------------------------- Azure adapters (fake client, no network)

KPS = [
    KeyPoint(
        "B-KP1",
        "EPS of $7.40 to $7.60",
        True,
        ({"text": "$7.40", "number": "7.40", "value": 7.4, "unit": "usd"},),
    )
]


def test_azure_grader_validates_schema_and_drops_unknown_ids():
    content = json.dumps(
        {
            "points": [
                {"key_point_id": "B-KP1", "verdict": "covered", "evidence_quote": "EPS of $7.40"},
                {"key_point_id": "INVENTED", "verdict": "covered", "evidence_quote": "x"},
            ]
        }
    )
    client = _FakeChat(content)
    out = AzureGrader(az_settings(), client).grade(KPS, "We guide EPS of $7.40 to $7.60.")
    assert [v.key_point_id for v in out] == ["B-KP1"]
    call = client.calls[0]
    assert call["response_format"]["json_schema"]["strict"] is True
    assert "7.40" in call["messages"][1]["content"]
    with pytest.raises(ValueError):
        AzureGrader(az_settings(), _FakeChat("not json")).grade(KPS, "a")
    with pytest.raises(ValueError):
        AzureGrader(
            az_settings(),
            _FakeChat(
                json.dumps({"points": [{"key_point_id": "B-KP1", "verdict": "great", "evidence_quote": ""}]})
            ),
        ).grade(KPS, "a")


def test_model_cannot_force_incorrect_or_covered_past_the_guards():
    answer = "We guide EPS of $7.40 to $7.60 for the year."
    lying = json.dumps(
        {"points": [{"key_point_id": "B-KP1", "verdict": "incorrect", "evidence_quote": "invented quote"}]}
    )
    graded = grade_answer(AzureGrader(az_settings(), _FakeChat(lying)), KPS, answer)
    assert graded[0].verdict == "partial" and graded[0].evidence_quote == ""


def test_azure_coach_cites_block_page_and_degrades_to_no_tips():
    verdicts = [PointVerdict("B-KP1", "missing", "")]
    good = json.dumps({"tips": [{"tip": "Revisit the EPS range.", "page": 99}]})
    tips = AzureCoach(az_settings(), _FakeChat(good)).coach("B", verdicts, KPS, [8, 9])
    assert tips[0].generated and tips[0].cites == ({"block_id": "B", "page": 8},)
    assert AzureCoach(az_settings(), _FakeChat("nope")).coach("B", verdicts, KPS, [8]) == []
    assert AzureCoach(az_settings(), _FakeChat(error=RuntimeError("x"))).coach("B", verdicts, KPS, [8]) == []


def test_azure_extractor_builds_key_points_with_figures_from_approved_bullets():
    content = json.dumps({"key_points": [{"text": "Net leverage of 3.1 times", "required": True}]})
    client = _FakeChat(content)
    out = AzureKeyPointExtractor(az_settings(), client).extract("FQ-9", ["Leverage was 3.1 times."])
    assert out[0].id == "FQ-9-KP1" and out[0].source == "model"
    assert out[0].figures and out[0].figures[0]["unit"] == "times"
    assert re.search(r"Leverage was 3.1 times", client.calls[0]["messages"][1]["content"])


# ---------------------------------------------------------------- PostgreSQL store


def test_postgres_store_writes_key_points_and_attempts():
    pool = _FakePool()
    store = PostgresStore(az_settings(), Database(az_settings(), pool))
    store.replace_key_points("FQ-1", KPS)
    store.add_attempt(
        {
            "user_oid": "u",
            "block_id": "FQ-1",
            "input_mode": "voice",
            "answer_text": "a",
            "verdicts": [],
            "score": 0.5,
        }
    )
    sql = [s for s, _ in pool.conn.statements]
    assert any(s.startswith("DELETE FROM key_point") for s in sql)
    assert any(s.startswith("INSERT INTO key_point") for s in sql)
    insert = next(p for s, p in pool.conn.statements if s.startswith("INSERT INTO practice_attempt"))
    assert insert[:4] == ["u", "FQ-1", "voice", "a"] and insert[5] == 0.5
