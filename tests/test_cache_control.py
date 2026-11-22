"""Issue #24: one consistent `Cache-Control: private, no-store` policy on collateral responses, and the
empty-`variant` decision (kept as 422 for every role)."""

import pytest

ROLES = ("Executive", "IR", "Admin")


def _doc_id(client):
    return client.get("/api/documents").json()[0]["id"]


@pytest.mark.parametrize("role", ROLES)
def test_every_collateral_json_response_is_no_store(role_client, role):
    c = role_client(role)
    doc_id = _doc_id(c)
    paths = [
        "/api/documents",
        "/api/blocks",
        "/api/blocks?kind=focus_question",
        "/api/blocks/FQ-003",
        "/api/blocks/FQ-003-P1",
        "/api/blocks/PM-CFO",
        f"/api/documents/{doc_id}/pages/20.png",
    ]
    for path in paths:
        r = c.get(path)
        assert r.status_code == 200, path
        assert r.headers["cache-control"] == "private, no-store", path


def test_block_with_internal_notes_is_no_store_for_ir_and_admin(role_client):
    for role in ("IR", "Admin"):
        r = role_client(role).get("/api/blocks/FQ-003")
        assert r.json()["internal_notes"]
        assert r.headers["cache-control"] == "private, no-store"


def test_error_responses_are_not_cached_either(role_client):
    r = role_client("IR").get("/api/blocks/NOPE")
    assert r.status_code == 404 and "no-store" in r.headers.get("cache-control", "")


def test_admin_ingest_and_pdf_are_no_store(role_client):
    admin = role_client("Admin")
    assert admin.post("/api/admin/ingest").headers["cache-control"] == "private, no-store"
    pdf = admin.get(f"/api/documents/{_doc_id(admin)}/pdf")
    assert pdf.headers["cache-control"] == "private, no-store"


@pytest.mark.parametrize("role", ROLES)
def test_empty_variant_is_rejected_with_422_for_every_role(role_client, role):
    c = role_client(role)
    r = c.get(f"/api/documents/{_doc_id(c)}/pages/20.png?variant=")
    assert r.status_code == 422


def test_executive_still_cannot_obtain_full_with_any_variant_spelling(role_client):
    ex = role_client("Executive")
    doc_id = _doc_id(ex)
    for q in ("variant=full", "variant=FULL", "variant=", "variant=full&variant=redacted"):
        r = ex.get(f"/api/documents/{doc_id}/pages/20.png?{q}")
        assert r.status_code in (403, 422) or r.headers["x-page-variant"] == "redacted", q
