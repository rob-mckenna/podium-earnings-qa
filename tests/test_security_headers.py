"""Issue #30: `/readyz` is Admin/IR only (NB1) and every HTTP response carries the security headers (NB5)."""

import pytest
from fastapi.testclient import TestClient

from app.main import create_app
from app.security_headers import content_security_policy
from tests.conftest import make_settings
from tests.test_auth import principal_header

# ---------------------------------------------------------------- NB1: /readyz role check


@pytest.mark.parametrize("role", ["Admin", "IR"])
def test_readyz_allows_admin_and_ir(client, role):
    r = client.get("/readyz", headers={"X-Mock-Role": role})
    assert r.status_code == 200 and r.json()["status"] == "ready"


def test_readyz_forbids_executive(client):
    r = client.get("/readyz", headers={"X-Mock-Role": "Executive"})
    assert r.status_code == 403
    assert "dependencies" not in r.text


def test_readyz_requires_authentication_and_healthz_stays_open():
    c = TestClient(create_app(make_settings(mock_azure=False, auth_mode="easyauth")))
    assert c.get("/readyz").status_code == 401
    exec_header = {"X-MS-CLIENT-PRINCIPAL": principal_header(roles=("Executive",))}
    assert c.get("/readyz", headers=exec_header).status_code == 403
    assert c.get("/healthz").status_code == 200


# ---------------------------------------------------------------- NB5: security headers

STATIC_HEADERS = {
    "x-content-type-options": "nosniff",
    "referrer-policy": "same-origin",
    "permissions-policy": "microphone=(self), camera=(), geolocation=()",
    "cross-origin-opener-policy": "same-origin",
    "strict-transport-security": "max-age=31536000",
}

EXPECTED_DIRECTIVES = {
    "default-src": "'self'",
    "script-src": "'self'",
    "style-src": "'self'",
    "img-src": "'self'",
    "worker-src": "'self'",
    "media-src": "'self'",
    "font-src": "'self'",
    "object-src": "'none'",
    "base-uri": "'none'",
    "frame-ancestors": "'none'",
    "form-action": "'self'",
}


def _directives(csp: str) -> dict[str, str]:
    parts = [p.strip() for p in csp.split(";") if p.strip()]
    return {p.split(" ", 1)[0]: p.split(" ", 1)[1] for p in parts}


@pytest.mark.parametrize(
    "path",
    [
        "/",
        "/static/ask.html",
        "/static/live-ir.html",
        "/static/live-exec.html",
        "/static/js/main.js",
        "/static/css/app.css",
        "/static/favicon.svg",
        "/api/me",
        "/healthz",
        "/nope",
    ],
)
def test_security_headers_on_html_api_static_and_errors(client, path):
    r = client.get(path)
    for name, value in STATIC_HEADERS.items():
        assert r.headers.get(name) == value, (path, name)
    assert "content-security-policy-report-only" not in r.headers
    directives = _directives(r.headers["content-security-policy"])
    for name, value in EXPECTED_DIRECTIVES.items():
        assert directives[name] == value, (path, name)
    assert "unsafe-inline" not in r.headers["content-security-policy"]
    assert "unsafe-eval" not in r.headers["content-security-policy"]


def test_csp_connect_src_allows_websocket_origin_of_request_host():
    c = TestClient(create_app(make_settings()), base_url="https://podium-demo.azurewebsites.net")
    csp = _directives(c.get("/").headers["content-security-policy"])
    assert csp["connect-src"] == "'self' wss://podium-demo.azurewebsites.net"


def test_csp_connect_src_prefers_website_hostname_over_request_host():
    app = create_app(make_settings(website_hostname="podium-demo.azurewebsites.net"))
    c = TestClient(app, base_url="https://forged.example")
    csp = _directives(c.get("/").headers["content-security-policy"])
    assert csp["connect-src"] == "'self' wss://podium-demo.azurewebsites.net"


def test_csp_falls_back_to_request_host_when_website_hostname_is_unsafe():
    app = create_app(make_settings(website_hostname="bad host\n"))
    c = TestClient(app, base_url="https://podium-demo.azurewebsites.net")
    csp = _directives(c.get("/").headers["content-security-policy"])
    assert csp["connect-src"] == "'self' wss://podium-demo.azurewebsites.net"


def test_csp_trailing_newline_host_is_rejected():
    assert "wss://" not in content_security_policy("podium.example\n")
    assert "wss://" not in content_security_policy(None, "podium.example\n")


@pytest.mark.parametrize("host", ["evil.example; script-src *", "a b", "x'y", "", "podium.example\n"])
def test_csp_ignores_unsafe_host_header(client, host):
    csp = client.get("/healthz", headers={"Host": host}).headers["content-security-policy"]
    assert _directives(csp)["connect-src"] == "'self'"
    assert "script-src *" not in csp and _directives(csp)["script-src"] == "'self'"


def test_csp_report_only_switch():
    c = TestClient(create_app(make_settings(csp_report_only=True)))
    r = c.get("/")
    assert "content-security-policy" not in r.headers
    assert _directives(r.headers["content-security-policy-report-only"])["default-src"] == "'self'"
    assert r.headers["x-content-type-options"] == "nosniff"


def test_api_cache_control_is_kept_alongside_security_headers(client):
    r = client.get("/api/me")
    assert r.headers["cache-control"] == "private, no-store"
    assert r.headers["x-content-type-options"] == "nosniff"


def test_unhandled_500_carries_security_headers():
    app = create_app(make_settings())

    @app.get("/boom")
    def boom() -> None:
        raise RuntimeError("boom")

    r = TestClient(app, raise_server_exceptions=False).get("/boom")
    assert r.status_code == 500 and r.text == "Internal Server Error"
    for name, value in STATIC_HEADERS.items():
        assert r.headers.get(name) == value, name
    assert _directives(r.headers["content-security-policy"])["default-src"] == "'self'"
