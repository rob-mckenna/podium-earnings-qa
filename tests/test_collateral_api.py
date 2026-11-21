"""Collateral API (SQUAD_BOOTSTRAP.md section 7): role-based variants; Executive never sees internal text."""

import hashlib
import io
import json

import pytest
from PIL import Image

from app.adapters.factory import build_adapters
from tests.conftest import client_for, make_settings
from tests.imagecheck import assert_only_masks_differ, assert_region_redacted

ROLES = ("Executive", "IR", "Admin")


def _doc_id(client):
    return client.get("/api/documents").json()[0]["id"]


def _flat(response) -> str:
    return response.text


# ---- documents ---------------------------------------------------------------------------------------------


@pytest.mark.parametrize("role", ROLES)
def test_documents_list_has_page_dimensions_for_the_viewer(role_client, role, pdf_bytes):
    r = role_client(role).get("/api/documents")
    assert r.status_code == 200
    (doc,) = r.json()
    assert doc["filename"] == "focus_questions.pdf" and doc["page_count"] == 43 and doc["version"] == 1
    assert doc["sha256"] == hashlib.sha256(pdf_bytes).hexdigest()
    assert len(doc["pages"]) == 43
    assert doc["pages"][0] == {"page": 1, "width_in": 11.0, "height_in": 8.5, "dpi": 110}
    assert "pdf_bytes" not in doc and "png" not in json.dumps(doc)


def test_documents_requires_a_signed_in_role(ingested, ingested_settings):
    adapters, _ = ingested
    from fastapi.testclient import TestClient

    from app.main import create_app

    app = create_app(make_settings(mock_azure=False, auth_mode="easyauth"))
    app.state.adapters = adapters
    c = TestClient(app)
    assert c.get("/api/documents").status_code == 401
    assert c.get("/api/blocks").status_code == 401
    assert c.post("/api/admin/ingest").status_code == 401


# ---- pages -------------------------------------------------------------------------------------------------


def test_executive_page_image_is_redacted_inside_every_internal_polygon(
    role_client, ingested, internal_paragraphs
):
    """Image test: pixels inside the internal polygons of the Executive's PNG are the mask, not the text."""
    adapters, report = ingested
    ex = role_client("Executive")
    doc_id = _doc_id(ex)
    pages = {}
    for p in internal_paragraphs:
        pages.setdefault(p["page"], []).append(p["polygon"])
    for n, polygons in pages.items():
        r = ex.get(f"/api/documents/{doc_id}/pages/{n}.png")
        assert r.status_code == 200 and r.headers["content-type"] == "image/png"
        assert r.headers["x-page-variant"] == "redacted"
        assert "no-store" in r.headers["cache-control"]
        assert_region_redacted(r.content, polygons, 110)
        full = adapters.store.get_page_image(report.document_id, n, "full")["png"]
        assert r.content != full
        assert_only_masks_differ(full, r.content, polygons, 110)
        assert Image.open(io.BytesIO(r.content)).size == (1210, 935)


@pytest.mark.parametrize("role", ["IR", "Admin"])
def test_ir_and_admin_get_full_pages_by_default_and_may_ask_for_redacted(role_client, ingested, role):
    adapters, report = ingested
    c = role_client(role)
    doc_id = _doc_id(c)
    full = c.get(f"/api/documents/{doc_id}/pages/20.png")
    assert full.status_code == 200 and full.headers["x-page-variant"] == "full"
    assert full.content == adapters.store.get_page_image(report.document_id, 20, "full")["png"]
    explicit = c.get(f"/api/documents/{doc_id}/pages/20.png?variant=full")
    assert explicit.content == full.content
    red = c.get(f"/api/documents/{doc_id}/pages/20.png?variant=redacted")
    assert red.status_code == 200 and red.headers["x-page-variant"] == "redacted"
    assert red.content == adapters.store.get_page_image(report.document_id, 20, "redacted")["png"]


def test_executive_can_never_obtain_the_full_variant(role_client, ingested):
    adapters, report = ingested
    ex = role_client("Executive")
    doc_id = _doc_id(ex)
    full_png = adapters.store.get_page_image(report.document_id, 20, "full")["png"]
    for url in (
        f"/api/documents/{doc_id}/pages/20.png?variant=full",
        f"/api/documents/{doc_id}/pages/20.png?variant=FULL",
    ):
        r = ex.get(url)
        assert r.status_code in (403, 422), url
        assert r.content != full_png, url
    ok = ex.get(f"/api/documents/{doc_id}/pages/20.png?variant=redacted")
    assert ok.status_code == 200 and ok.content != full_png


def test_role_is_taken_from_the_server_side_principal_not_a_query_parameter(role_client, ingested):
    adapters, report = ingested
    ex = role_client("Executive")
    doc_id = _doc_id(ex)
    full_png = adapters.store.get_page_image(report.document_id, 20, "full")["png"]
    r = ex.get(f"/api/documents/{doc_id}/pages/20.png?role=IR&as=Admin&include_internal=true")
    assert r.status_code == 200 and r.content != full_png


def test_page_endpoint_errors(role_client):
    ir = role_client("IR")
    doc_id = _doc_id(ir)
    assert ir.get(f"/api/documents/{doc_id}/pages/0.png").status_code == 404
    assert ir.get(f"/api/documents/{doc_id}/pages/44.png").status_code == 404
    assert ir.get("/api/documents/9999/pages/1.png").status_code == 404
    assert ir.get(f"/api/documents/{doc_id}/pages/1.png?variant=bogus").status_code == 422


# ---- pdf ---------------------------------------------------------------------------------------------------


def test_original_pdf_is_ir_and_admin_only(role_client, pdf_bytes):
    ex = role_client("Executive")
    doc_id = _doc_id(ex)
    r = ex.get(f"/api/documents/{doc_id}/pdf")
    assert r.status_code == 403 and pdf_bytes[:1000] not in r.content
    for role in ("IR", "Admin"):
        ok = role_client(role).get(f"/api/documents/{doc_id}/pdf")
        assert ok.status_code == 200 and ok.headers["content-type"] == "application/pdf"
        assert ok.content == pdf_bytes
    assert role_client("IR").get("/api/documents/9999/pdf").status_code == 404


# ---- blocks ------------------------------------------------------------------------------------------------


def test_executive_block_api_never_returns_internal_text(role_client, ingested, internal_paragraphs):
    ex = role_client("Executive")
    responses = [ex.get("/api/blocks"), ex.get("/api/documents")]
    ids = [b["id"] for b in responses[0].json()]
    responses += [ex.get(f"/api/blocks/{i}") for i in ids]
    responses += [ex.get(f"/api/blocks?section=Enterprise&kind={k}") for k in ("focus_question", "redirect")]
    assert len(responses) > 60
    for r in responses:
        assert r.status_code == 200
        body = _flat(r)
        for p in internal_paragraphs:
            assert p["text"] not in body, p["text"]
        assert "[Internal]" not in body
        assert "internal_notes" not in body
    # Not a trivial pass: the same text is there for IR.
    ir_body = _flat(role_client("IR").get("/api/blocks/FQ-003"))
    assert "Actuarial range for Q1 MBR" in ir_body


@pytest.mark.parametrize("role", ["IR", "Admin"])
def test_ir_and_admin_get_internal_notes_matching_the_reference(role_client, reference, role):
    c = role_client(role)
    for fq in reference["focus_questions"]:
        body = c.get(f"/api/blocks/{fq['id']}").json()
        assert body["internal_notes"] == fq["internal_notes"], fq["id"]


def test_block_response_matches_the_reference_and_has_viewer_fields(role_client, reference, ingested):
    _, report = ingested
    fq = next(f for f in reference["focus_questions"] if f["id"] == "FQ-003")
    b = role_client("Executive").get("/api/blocks/FQ-003").json()
    assert b["id"] == "FQ-003" and b["kind"] == "focus_question" and b["document_id"] == report.document_id
    assert b["topic"] == fq["topic"] and b["section"] == fq["section"] and b["speaker"] == fq["speaker"]
    assert b["question"] == fq["canonical_question"] and b["answer_bullets"] == fq["approved_answer"]
    assert b["pages"] == [19, 20] and b["placemat_ref"] == "PM-HB"
    assert [c["block_id"] for c in b["if_pressed"]] == [c["id"] for c in fq["if_pressed"]]
    assert [c["trigger"] for c in b["if_pressed"]] == [c["trigger"] for c in fq["if_pressed"]]
    assert {r["page"] for r in b["regions"]} == {19, 20}
    for r in b["regions"]:
        assert len(r["polygon"]) == 8 and all(0 <= v <= 11.0 for v in r["polygon"])
    assert b["content_hash"]


def test_child_and_placemat_blocks(role_client, reference):
    ex = role_client("Executive")
    child = ex.get("/api/blocks/FQ-003-P1").json()
    assert child["kind"] == "if_pressed" and child["parent_id"] == "FQ-003" and child["pages"] == [20]
    assert child["trigger"] and child["answer_bullets"] and child["regions"]
    pm = ex.get("/api/blocks/PM-HB").json()
    pm_ref = next(p for p in reference["placemats"] if p["id"] == "PM-HB")
    assert pm["kind"] == "placemat" and pm["pages"] == [5] and pm["topic"] == pm_ref["title"]
    assert [link["focus_question_id"] for link in pm["links"]] == pm_ref["focus_question_ids"]
    assert all(set(link) == {"focus_question_id", "page"} for link in pm["links"])


def test_block_list_filters(role_client, reference):
    ex = role_client("Executive")
    everything = ex.get("/api/blocks").json()
    assert len(everything) == 67
    kinds = {
        k: len(ex.get(f"/api/blocks?kind={k}").json())
        for k in ("focus_question", "redirect", "if_pressed", "placemat")
    }
    assert kinds == {"focus_question": 26, "redirect": 6, "if_pressed": 30, "placemat": 5}
    hb = ex.get("/api/blocks?section=Health Benefits&kind=focus_question").json()
    assert {b["id"] for b in hb} == {
        f["id"] for f in reference["focus_questions"] if f["section"] == "Health Benefits"
    }
    cfo = ex.get("/api/blocks?executive_id=EX-CFO&kind=focus_question").json()
    assert cfo and all(b["executive_id"] == "EX-CFO" for b in cfo)
    assert ex.get("/api/blocks?kind=nonsense").status_code == 422
    assert ex.get("/api/blocks/FQ-999").status_code == 404


# ---- ingest ------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("role", ["Executive", "IR"])
def test_ingest_is_admin_only(role_client, role):
    assert role_client(role).post("/api/admin/ingest").status_code == 403


def test_admin_ingest_reports_counts_spans_and_detection_without_internal_text(internal_paragraphs):
    settings = make_settings()
    adapters = build_adapters(settings)
    admin = client_for(adapters, settings, "Admin")
    ex = client_for(adapters, settings, "Executive")
    assert ex.get("/api/blocks").json() == [] and ex.get("/api/documents").json() == []

    r = admin.post("/api/admin/ingest")
    assert r.status_code == 200
    body = r.json()
    assert body["status"] == "ingested" and body["page_count"] == 43
    assert body["blocks"] == {
        "focus_question": 26,
        "redirect": 6,
        "if_pressed": 30,
        "placemat": 5,
        "total": 67,
    }
    assert body["internal_spans"] == 12 and body["internal_notes"] == 11
    assert body["internal_detection"] == "style"
    for p in internal_paragraphs:
        assert p["text"] not in r.text

    again = admin.post("/api/admin/ingest").json()
    assert again["status"] == "unchanged" and again["document_id"] == body["document_id"]
    assert len(ex.get("/api/documents").json()) == 1
    assert len(ex.get("/api/blocks").json()) == 67


def test_ingest_on_startup_populates_the_mock_store():
    from fastapi.testclient import TestClient

    from app.main import create_app

    c = TestClient(create_app(make_settings(ingest_on_startup=True)), headers={"X-Mock-Role": "Executive"})
    assert len(c.get("/api/blocks").json()) == 67
