"""Authentication and authorization.

* `AUTH_MODE=easyauth` (default): App Service Easy Auth injects `X-MS-CLIENT-PRINCIPAL` (base64 JSON). App
  Service strips client-supplied copies of this header, so it is trusted only when the app is reached through
  Easy Auth. Mock headers/cookies are ignored in this mode.
* `AUTH_MODE=mock` (only with `MOCK_AZURE=true`, enforced in `Settings`): the role is `MOCK_ROLE`, overridable
  per browser by the `podium_mock_role` cookie or the `X-Mock-Role` header.

Authorization is enforced server side with `require_roles(...)`, usable on HTTP routes and WebSockets.
"""

from __future__ import annotations

import base64
import binascii
import json
import uuid
from collections.abc import Callable
from dataclasses import dataclass

from fastapi import Depends, HTTPException, WebSocketException
from starlette.requests import HTTPConnection

from app.config import ROLES, Settings

PRINCIPAL_HEADER = "x-ms-client-principal"
PRINCIPAL_NAME_HEADER = "x-ms-client-principal-name"
PRINCIPAL_ID_HEADER = "x-ms-client-principal-id"
MOCK_ROLE_HEADER = "x-mock-role"
MOCK_ROLE_COOKIE = "podium_mock_role"
MAX_PRINCIPAL_HEADER_LENGTH = 16 * 1024

_ROLE_CLAIM_TYPES = {"roles", "role", "http://schemas.microsoft.com/ws/2008/06/identity/claims/role"}
_NAME_CLAIM_TYPES = {"name", "preferred_username"}
_OID_CLAIM_TYPES = {"oid", "http://schemas.microsoft.com/identity/claims/objectidentifier"}
_MOCK_NAMESPACE = uuid.UUID("5b0d5d0e-3a53-4d3e-9a63-6f0f0a1c2d11")


@dataclass(frozen=True)
class Principal:
    name: str
    oid: str
    roles: tuple[str, ...]


def _b64decode(value: str) -> bytes:
    padded = value + "=" * (-len(value) % 4)
    try:
        return base64.b64decode(padded, validate=True)
    except binascii.Error:
        return base64.urlsafe_b64decode(padded)


def parse_client_principal(header_value: str, fallback_name: str = "", fallback_oid: str = "") -> Principal:
    """Parse an Easy Auth `X-MS-CLIENT-PRINCIPAL` value. Raises ValueError when it is not valid."""
    if len(header_value) > MAX_PRINCIPAL_HEADER_LENGTH:
        raise ValueError("invalid client principal")
    try:
        data = json.loads(_b64decode(header_value.strip()))
        if not isinstance(data, dict):
            raise ValueError("unexpected principal shape")
        claims = data.get("claims", [])
        if not isinstance(claims, list):
            raise ValueError("unexpected principal shape")
    except (
        binascii.Error,
        UnicodeDecodeError,
        json.JSONDecodeError,
        AttributeError,
        TypeError,
        ValueError,
        RecursionError,
    ) as exc:
        raise ValueError("invalid client principal") from exc

    role_typ = data.get("role_typ")
    name_typ = data.get("name_typ")
    role_types = _ROLE_CLAIM_TYPES | ({role_typ} if isinstance(role_typ, str) and role_typ else set())
    name_types = _NAME_CLAIM_TYPES | ({name_typ} if isinstance(name_typ, str) and name_typ else set())
    roles: list[str] = []
    name = ""
    oid = ""
    for claim in claims:
        if not isinstance(claim, dict):
            continue
        typ, val = claim.get("typ"), claim.get("val")
        if not isinstance(typ, str) or not isinstance(val, str):
            continue
        if typ in role_types and val in ROLES and val not in roles:
            roles.append(val)
        elif typ in name_types and not name:
            name = val
        elif typ in _OID_CLAIM_TYPES and not oid:
            oid = val
    return Principal(name=name or fallback_name, oid=oid or fallback_oid, roles=tuple(roles))


def mock_principal(role: str) -> Principal:
    return Principal(
        name=f"Mock {role}",
        oid=str(uuid.uuid5(_MOCK_NAMESPACE, role)),
        roles=(role,),
    )


def _deny(conn: HTTPConnection, status: int, detail: str) -> Exception:
    if conn.scope["type"] == "websocket":
        return WebSocketException(code=1008, reason=detail)
    return HTTPException(status_code=status, detail=detail)


def get_settings_dep(conn: HTTPConnection) -> Settings:
    return conn.app.state.settings


def get_principal(conn: HTTPConnection, settings: Settings = Depends(get_settings_dep)) -> Principal:
    if settings.mock_auth_active:
        role = conn.headers.get(MOCK_ROLE_HEADER) or conn.cookies.get(MOCK_ROLE_COOKIE) or settings.mock_role
        if role not in ROLES:
            raise _deny(conn, 400, "unknown mock role")
        return mock_principal(role)

    header = conn.headers.get(PRINCIPAL_HEADER)
    if not header:
        raise _deny(conn, 401, "authentication required")
    try:
        principal = parse_client_principal(
            header,
            fallback_name=conn.headers.get(PRINCIPAL_NAME_HEADER, ""),
            fallback_oid=conn.headers.get(PRINCIPAL_ID_HEADER, ""),
        )
        if not principal.oid:
            raise _deny(conn, 401, "authentication required")
        return principal
    except ValueError:
        raise _deny(conn, 401, "invalid client principal") from None


def require_roles(*allowed: str) -> Callable[..., Principal]:
    """Dependency factory: 403 (HTTP) or close 1008 (WebSocket) unless the caller holds an allowed role."""
    unknown = set(allowed) - set(ROLES)
    if unknown or not allowed:
        raise ValueError(f"invalid roles: {sorted(unknown) or 'none given'}")

    def dependency(conn: HTTPConnection, principal: Principal = Depends(get_principal)) -> Principal:
        if not set(principal.roles) & set(allowed):
            raise _deny(conn, 403, "insufficient role")
        return principal

    return dependency
