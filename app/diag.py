"""Readiness probes and network diagnostics (SQUAD_BOOTSTRAP.md section 7).

`/readyz` reports per-dependency status and latency; failures expose only the exception class, never messages
(which could echo endpoints, tokens or collateral). `/api/diag/network` resolves each dependency host and
flags any address that is not private, which verifies the private-endpoint posture from inside the app.
"""

from __future__ import annotations

import ipaddress
import socket
import time
from collections.abc import Callable
from typing import Any
from urllib.parse import urlparse

from app.adapters.factory import Adapters
from app.config import Settings

Resolver = Callable[[str], list[str]]
CACHE_TTL_S = 30.0


def _host(value: str) -> str:
    return (urlparse(value).hostname or "") if "://" in value else value


def dependency_hosts(settings: Settings) -> dict[str, str]:
    candidates = {
        "foundry": settings.foundry_account_endpoint,
        "foundry_openai": settings.azure_openai_endpoint,
        "foundry_project": settings.foundry_project_endpoint,
        "search": settings.search_endpoint,
        "postgres": settings.pghost,
    }
    return {name: _host(v) for name, v in candidates.items() if v}


def system_resolver(host: str) -> list[str]:
    infos = socket.getaddrinfo(host, None, proto=socket.IPPROTO_TCP)
    return sorted({str(info[4][0]) for info in infos})


def network_report(settings: Settings, resolver: Resolver = system_resolver) -> dict[str, Any]:
    out = []
    for name, host in dependency_hosts(settings).items():
        entry: dict[str, Any] = {"name": name, "host": host}
        try:
            addresses = resolver(host)
            entry["addresses"] = addresses
            entry["private"] = bool(addresses) and all(ipaddress.ip_address(a).is_private for a in addresses)
        except Exception as exc:  # noqa: BLE001 - diagnostics report the failure class only
            entry.update(addresses=[], private=False, error=type(exc).__name__)
        out.append(entry)
    return {"dependencies": out, "all_private": bool(out) and all(e["private"] for e in out)}


def _probes(adapters: Adapters, settings: Settings) -> dict[str, Callable[[], None] | str]:
    """A callable runs a live check; a string is a static status (nothing cheap to call)."""
    store_db = getattr(adapters.store, "db", None)
    probes: dict[str, Callable[[], None] | str] = {
        "postgres": store_db.ping if store_db is not None else "mock",
        "search": getattr(adapters.index_writer, "ping", None) or "mock",
        "foundry_chat": getattr(adapters.picker, "ping", None) or "mock",
        "foundry_embeddings": getattr(adapters.embedder, "ping", None) or "mock",
        "document_intelligence": getattr(adapters.di, "ping", None) or "mock",
    }
    for name, deployment in (
        ("voice_deployment", settings.voice_deployment),
        ("transcribe_deployment", settings.transcribe_deployment),
        ("gpt_live_deployment", settings.gpt_live_deployment),
    ):
        probes[name] = "configured" if deployment else "not_configured"
    return probes


def readiness(adapters: Adapters, settings: Settings) -> dict[str, Any]:
    deps: dict[str, dict[str, Any]] = {}
    for name, probe in _probes(adapters, settings).items():
        if isinstance(probe, str):
            deps[name] = {"status": probe, "latency_ms": 0}
            continue
        started = time.perf_counter()
        try:
            probe()
            status = "ok"
        except Exception as exc:  # noqa: BLE001 - failure class only
            status = f"fail:{type(exc).__name__}"
        deps[name] = {"status": status, "latency_ms": round((time.perf_counter() - started) * 1000)}
    ready = all(not d["status"].startswith("fail") for d in deps.values())
    return {"status": "ready" if ready else "degraded", "dependencies": deps}


class ReadinessCache:
    """Probes call paid model deployments; cache the result briefly so polling cannot run up cost."""

    def __init__(self, ttl_s: float = CACHE_TTL_S, clock: Callable[[], float] = time.monotonic) -> None:
        self._ttl, self._clock = ttl_s, clock
        self._at: float | None = None
        self._value: dict[str, Any] | None = None

    def get(self, adapters: Adapters, settings: Settings) -> dict[str, Any]:
        now = self._clock()
        if self._value is None or self._at is None or now - self._at >= self._ttl:
            self._value, self._at = readiness(adapters, settings), now
        return self._value
