"""Security response headers (issue #30, NB5), applied to every HTTP response by `app.main`.

The CSP allows same-origin resources only. `connect-src` also names `wss://<request host>` because older
Safari does not treat `'self'` as covering WebSocket schemes; the host is used only when it is a plain
hostname[:port]. `img-src` allows `data:` for the `<link rel="icon" href="data:,">` placeholder favicon.
"""

from __future__ import annotations

import re

_SAFE_HOST = re.compile(r"^[A-Za-z0-9.-]{1,253}(:[0-9]{1,5})?$")

_CSP_BASE = (
    "default-src 'self'",
    "script-src 'self'",
    "style-src 'self'",
    "img-src 'self' data:",
    None,  # connect-src, filled per request
    "worker-src 'self'",
    "media-src 'self'",
    "font-src 'self'",
    "object-src 'none'",
    "base-uri 'none'",
    "frame-ancestors 'none'",
    "form-action 'self'",
)

# HSTS is sent unconditionally: App Service terminates TLS in front of the app, so the scheme seen here is
# http even on Azure, and browsers ignore Strict-Transport-Security received over plain http (RFC 6797 §8.1).
STATIC_SECURITY_HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "same-origin",
    "Permissions-Policy": "microphone=(self), camera=(), geolocation=()",
    "Cross-Origin-Opener-Policy": "same-origin",
    "Strict-Transport-Security": "max-age=31536000; includeSubDomains",
}


def content_security_policy(host: str | None) -> str:
    connect = "connect-src 'self'"
    if host and _SAFE_HOST.match(host):
        connect += f" wss://{host}"
    return "; ".join(d if d is not None else connect for d in _CSP_BASE)


def security_headers(host: str | None, report_only: bool) -> dict[str, str]:
    name = "Content-Security-Policy-Report-Only" if report_only else "Content-Security-Policy"
    return {**STATIC_SECURITY_HEADERS, name: content_security_policy(host)}
