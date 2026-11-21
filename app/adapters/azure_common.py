"""Shared plumbing for the Azure adapters: keyless credential, OpenAI v1 client, call wrapper.

Azure SDKs are imported inside functions so mock mode and `/healthz` never import them. Nothing here logs
tokens, request bodies or collateral text; spans carry only the operation name.
"""

from __future__ import annotations

from collections.abc import Callable
from functools import lru_cache
from typing import Any

from app.config import Settings
from app.resilience import retry_call

SCOPE_COGNITIVE = "https://cognitiveservices.azure.com/.default"
SCOPE_POSTGRES = "https://ossrdbms-aad.database.windows.net/.default"
SCOPE_SEARCH = "https://search.azure.com/.default"

CALL_TIMEOUT_S = 30.0
DI_TIMEOUT_S = 180.0
CONNECT_TIMEOUT_S = 10.0
DI_REQUEST_READ_TIMEOUT_S = 60.0


def sdk_client_kwargs(read_timeout_s: float = CALL_TIMEOUT_S) -> dict[str, Any]:
    """azure-core client options: no SDK-level retries (app.resilience owns them) and explicit timeouts."""
    return {
        "retry_total": 0,
        "connection_timeout": CONNECT_TIMEOUT_S,
        "read_timeout": read_timeout_s,
    }


@lru_cache
def credential() -> Any:
    """`DefaultAzureCredential`: the App Service system-assigned identity (no client ID, no keys)."""
    from azure.identity import DefaultAzureCredential

    return DefaultAzureCredential(exclude_interactive_browser_credential=True)


def openai_client(settings: Settings, timeout_s: float = CALL_TIMEOUT_S) -> Any:
    """OpenAI v1 client on the Foundry resource; the provider fetches a bearer token per request."""
    if not settings.azure_openai_endpoint:
        raise RuntimeError("AZURE_OPENAI_ENDPOINT is not set")
    import httpx
    from azure.identity import get_bearer_token_provider
    from openai import OpenAI

    return OpenAI(
        base_url=settings.azure_openai_endpoint,
        api_key=get_bearer_token_provider(credential(), SCOPE_COGNITIVE),
        timeout=httpx.Timeout(timeout_s, connect=CONNECT_TIMEOUT_S),
        max_retries=0,  # retries are owned by app.resilience
    )


def call[T](name: str, op: Callable[[float], T], timeout_s: float = CALL_TIMEOUT_S) -> T:
    """Timeout, at most 2 jittered retries and an OpenTelemetry span (guardrail 19)."""
    return retry_call(op, name=name, timeout_s=timeout_s)
