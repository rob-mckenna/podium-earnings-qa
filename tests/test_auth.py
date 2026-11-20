import base64
import json

import pytest
from fastapi import Depends, WebSocket
from starlette.websockets import WebSocketDisconnect

from app.auth import Principal, parse_client_principal, require_roles
from app.main import create_app
from tests.conftest import make_settings

OID_CLAIM = "http://schemas.microsoft.com/identity/claims/objectidentifier"
ROLE_CLAIM = "http://schemas.microsoft.com/ws/2008/06/identity/claims/role"


def principal_header(roles=("IR",), name="Sam Whitaker", oid="1111-2222", extra=()):
    claims = [{"typ": "name", "val": name}, {"typ": OID_CLAIM, "val": oid}]
    claims += [{"typ": "roles", "val": r} for r in roles]
    claims += list(extra)
    payload = {"auth_typ": "aad", "name_typ": "name", "role_typ": "roles", "claims": claims}
    return base64.b64encode(json.dumps(payload).encode()).decode()


def encoded_header(payload):
    if isinstance(payload, (dict, list)):
        payload = json.dumps(payload).encode()
    elif isinstance(payload, str):
        payload = payload.encode()
    return base64.b64encode(payload).decode()


NESTED_PAYLOAD = "[" * 3000 + "]" * 3000
OVERSIZED_PAYLOAD = {
    "claims": [
        {"typ": "name", "val": "x" * (16 * 1024)},
        {"typ": OID_CLAIM, "val": "1111-2222"},
        {"typ": "roles", "val": "IR"},
    ]
}


def easyauth_client(**kw):
    from fastapi.testclient import TestClient

    app = create_app(make_settings(auth_mode="easyauth", **kw))

    @app.websocket("/ws/test-ir")
    async def ws_ir(ws: WebSocket, _: Principal = Depends(require_roles("IR", "Admin"))):
        await ws.accept()
        await ws.send_json({"ok": True})

    return TestClient(app)


def test_parse_principal_extracts_name_oid_roles():
    p = parse_client_principal(principal_header(roles=("IR", "Admin")))
    assert (p.name, p.oid, p.roles) == ("Sam Whitaker", "1111-2222", ("IR", "Admin"))


def test_parse_principal_accepts_long_role_claim_and_drops_unknown_roles():
    header = principal_header(
        roles=("Bogus",),
        extra=[{"typ": ROLE_CLAIM, "val": "Executive"}, {"typ": ROLE_CLAIM, "val": "Admin "}],
    )
    assert parse_client_principal(header).roles == ("Executive",)


def test_parse_principal_rejects_garbage():
    for bad in ("not base64 !!", base64.b64encode(b"[1,2]").decode(), base64.b64encode(b"nope").decode()):
        with pytest.raises(ValueError):
            parse_client_principal(bad)


def test_easyauth_me_reads_header():
    c = easyauth_client()
    r = c.get("/api/me", headers={"X-MS-CLIENT-PRINCIPAL": principal_header()})
    assert r.json() == {"name": "Sam Whitaker", "oid": "1111-2222", "roles": ["IR"]}


def test_easyauth_missing_or_invalid_header_is_401():
    c = easyauth_client()
    assert c.get("/api/me").status_code == 401
    assert c.get("/api/me", headers={"X-MS-CLIENT-PRINCIPAL": "%%%"}).status_code == 401


@pytest.mark.parametrize(
    "header",
    [
        "not base64 !!",
        encoded_header([1, 2, 3]),
        encoded_header({"claims": {}}),
        encoded_header({"role_typ": ["roles"], "claims": []}),
        encoded_header({"claims": [{"typ": ["roles"], "val": "IR"}]}),
        encoded_header({"claims": [{"typ": "roles", "val": ["IR"]}]}),
        encoded_header({"claims": [{"typ": {"bad": "type"}, "val": "IR"}]}),
        encoded_header({"claims": [{"typ": "roles", "val": {"bad": "value"}}]}),
        encoded_header(NESTED_PAYLOAD),
        encoded_header(OVERSIZED_PAYLOAD),
    ],
)
def test_easyauth_malformed_principal_is_401(header):
    c = easyauth_client()
    assert c.get("/api/me", headers={"X-MS-CLIENT-PRINCIPAL": header}).status_code == 401


@pytest.mark.parametrize(
    "payload",
    [
        {},
        {"claims": []},
        {"claims": [{"typ": "name", "val": "Sam Whitaker"}]},
        {"claims": [{"typ": OID_CLAIM, "val": ""}]},
    ],
)
def test_easyauth_principal_without_identity_is_401(payload):
    c = easyauth_client()
    h = {"X-MS-CLIENT-PRINCIPAL": encoded_header(payload)}
    assert c.get("/api/me", headers=h).status_code == 401


def test_easyauth_ignores_mock_role_overrides():
    c = easyauth_client()
    h = {"X-MS-CLIENT-PRINCIPAL": principal_header(roles=("Executive",)), "X-Mock-Role": "Admin"}
    c.cookies.set("podium_mock_role", "Admin")
    assert c.get("/api/admin/ping", headers=h).status_code == 403
    assert c.post("/api/mock/role", json={"role": "Admin"}).status_code in (404, 405)


def test_user_without_known_role_is_forbidden_but_can_identify_self():
    c = easyauth_client()
    h = {"X-MS-CLIENT-PRINCIPAL": principal_header(roles=())}
    assert c.get("/api/me", headers=h).json()["roles"] == []
    assert c.get("/api/admin/ping", headers=h).status_code == 403


def test_websocket_role_enforced():
    c = easyauth_client()
    ok = {"X-MS-CLIENT-PRINCIPAL": principal_header(roles=("IR",))}
    with c.websocket_connect("/ws/test-ir", headers=ok) as ws:
        assert ws.receive_json() == {"ok": True}
    wrong = {"X-MS-CLIENT-PRINCIPAL": principal_header(roles=("Executive",))}
    with pytest.raises(WebSocketDisconnect) as exc, c.websocket_connect("/ws/test-ir", headers=wrong):
        pass
    assert exc.value.code == 1008


@pytest.mark.parametrize(
    "payload",
    [
        {"role_typ": ["roles"], "claims": []},
        {"claims": [{"typ": ["roles"], "val": "IR"}]},
        {"claims": [{"typ": "roles", "val": ["IR"]}]},
        {},
        {"claims": [{"typ": "name", "val": "Sam Whitaker"}]},
        NESTED_PAYLOAD,
        OVERSIZED_PAYLOAD,
    ],
)
def test_websocket_invalid_or_identityless_principal_closes_1008(payload):
    c = easyauth_client()
    h = {"X-MS-CLIENT-PRINCIPAL": encoded_header(payload)}
    with pytest.raises(WebSocketDisconnect) as exc, c.websocket_connect("/ws/test-ir", headers=h):
        pass
    assert exc.value.code == 1008


def test_require_roles_rejects_unknown_role_names():
    with pytest.raises(ValueError):
        require_roles("Owner")
