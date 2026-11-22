from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.main import create_app
from tests.conftest import make_settings


def test_healthz_needs_no_auth_or_dependencies():
    # Non-mock config with Azure stubs: healthz must still answer, with no principal header.
    c = TestClient(create_app(make_settings(mock_azure=False, auth_mode="easyauth")))
    r = c.get("/healthz")
    assert r.status_code == 200 and r.json() == {"status": "ok"}


@pytest.mark.parametrize("role", ["Executive", "IR", "Admin"])
def test_me_uses_mock_role_default(role):
    c = TestClient(create_app(make_settings(mock_role=role)))
    body = c.get("/api/me").json()
    assert body["roles"] == [role]
    assert body["name"] == f"Mock {role}" and body["oid"]


def test_mock_role_switch_via_cookie_and_header(client):
    assert client.get("/api/me").json()["roles"] == ["Executive"]
    assert client.post("/api/mock/role", json={"role": "IR"}).json() == {"role": "IR"}
    assert client.get("/api/me").json()["roles"] == ["IR"]
    assert client.get("/api/me", headers={"X-Mock-Role": "Admin"}).json()["roles"] == ["Admin"]
    assert client.get("/api/mock/role").json()["available"] == ["Executive", "IR", "Admin"]


def test_mock_role_rejects_unknown_role(client):
    assert client.post("/api/mock/role", json={"role": "Root"}).status_code == 422
    assert client.get("/api/me", headers={"X-Mock-Role": "Root"}).status_code == 400


def test_admin_route_forbidden_for_other_roles(client):
    assert client.get("/api/admin/ping").status_code == 403
    assert client.get("/api/admin/ping", headers={"X-Mock-Role": "IR"}).status_code == 403
    assert client.get("/api/admin/ping", headers={"X-Mock-Role": "Admin"}).status_code == 200


def test_mock_endpoints_absent_when_not_mock_auth():
    c = TestClient(create_app(make_settings(mock_azure=False, auth_mode="easyauth")))
    assert c.get("/api/mock/role").status_code == 404


def test_static_shell_served(client):
    html = client.get("/").text
    assert "/static/js/main.js" in html
    assert client.get("/static/css/app.css").status_code == 200
    assert client.get("/static/js/main.js").status_code == 200


def test_viewer_static_files_served(client):
    html = client.get("/static/viewer.html").text
    assert "/static/js/viewer.js" in html and "/static/css/viewer.css" in html
    assert client.get("/static/js/viewer.js").status_code == 200
    assert client.get("/static/css/viewer.css").status_code == 200


def test_viewer_css_keeps_hidden_elements_hidden(client):
    # `.toggle { display: inline-flex }` would otherwise show the IR-only toggle to Executives.
    assert "[hidden] { display: none !important; }" in client.get("/static/css/viewer.css").text


def test_ask_static_files_served(client):
    html = client.get("/static/ask.html").text
    assert "/static/js/ask.js" in html and "/static/css/ask.css" in html
    assert 'aria-live="polite"' in html and 'for="question"' in html
    assert client.get("/static/js/ask.js").status_code == 200
    css = client.get("/static/css/ask.css").text
    assert "[hidden] { display: none !important; }" in css
    assert "/static/ask.html" in client.get("/").text


def test_ask_page_never_requests_full_variant_for_executives():
    js = (Path(__file__).resolve().parent.parent / "app/static/js/ask.js").read_text(encoding="utf-8")
    assert js.count("variant=") == 1
    assert "if (!state.canSeeInternal) return base;" in js.split("variant=")[0]


def test_ask_page_renders_answers_as_text_only():
    js = (Path(__file__).resolve().parent.parent / "app/static/js/ask.js").read_text(encoding="utf-8")
    assert "/api/practice/ask" in js
    assert "innerHTML" not in js and "insertAdjacentHTML" not in js


def test_viewer_never_requests_full_variant_for_executives():
    js = (Path(__file__).resolve().parent.parent / "app/static/js/viewer.js").read_text(encoding="utf-8")
    # The only place a variant is added is behind the canSeeInternal (IR/Admin) guard.
    assert js.count("variant=") == 1
    assert "if (!state.canSeeInternal) return base;" in js.split("variant=")[0]


def test_practice_static_files_served_and_linked(client):
    html = client.get("/static/practice.html").text
    assert "/static/js/practice.js" in html and "/static/css/practice.css" in html
    assert 'aria-live="polite"' in html and 'for="answer"' in html
    assert 'id="review" class="review" aria-labelledby="rv-h" hidden' in html
    assert client.get("/static/js/practice.js").status_code == 200
    assert "[hidden] { display: none !important; }" in client.get("/static/css/ask.css").text
    assert client.get("/static/css/practice.css").status_code == 200
    assert "/static/practice.html" in client.get("/").text
    assert "/static/practice.html" in client.get("/static/ask.html").text


def test_practice_page_is_text_only_and_labels_ai_coaching():
    root = Path(__file__).resolve().parent.parent / "app/static/js"
    js = (root / "practice.js").read_text(encoding="utf-8")
    assert "innerHTML" not in js and "insertAdjacentHTML" not in js and "console." not in js
    assert "AI coaching" in js
    assert "/api/flashcards/" in js and "/api/practice/transcribe" in js
