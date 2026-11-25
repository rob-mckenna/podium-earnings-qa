"""Shared plumbing for the Azure adapters: keyless credential, OpenAI v1 client, call wrapper.

Azure SDKs are imported inside functions so mock mode and `/healthz` never import them. Nothing here logs
tokens, request bodies or collateral text; spans carry only the operation name.
"""

from __future__ import annotations

import threading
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
    from openai import DefaultHttpxClient, OpenAI

    timeout = httpx.Timeout(timeout_s, connect=CONNECT_TIMEOUT_S)
    return OpenAI(
        base_url=settings.azure_openai_endpoint,
        api_key=get_bearer_token_provider(credential(), SCOPE_COGNITIVE),
        timeout=timeout,
        max_retries=0,  # retries are owned by app.resilience
        http_client=DefaultHttpxClient(
            timeout=timeout,
            limits=httpx.Limits(
                max_connections=100, max_keepalive_connections=20, keepalive_expiry=KEEPALIVE_EXPIRY_S
            ),
        ),
    )


# Live questions are usually more than httpx's default 5 s keep-alive apart; without this every split, embed
# and pick would open a new TLS connection over the private endpoint (M6 latency diagnosis).
KEEPALIVE_EXPIRY_S = 60.0
_shared_clients: dict[str, Any] = {}
_shared_lock = threading.Lock()


def shared_openai_client(settings: Settings) -> Any:
    """One OpenAI client, so one warm connection pool, per endpoint for every chat and embedding adapter
    (httpx clients are thread-safe). Keyed by endpoint only, so its default timeout is not per adapter: every
    call passes its own per-attempt timeout through app.resilience."""
    with _shared_lock:
        client = _shared_clients.get(settings.azure_openai_endpoint)
        if client is None:
            client = _shared_clients[settings.azure_openai_endpoint] = openai_client(settings)
        return client


TRANSCRIBE_API_VERSION = "2025-04-01-preview"


def openai_audio_client(
    settings: Settings, timeout_s: float = CALL_TIMEOUT_S, http_client: Any = None
) -> Any:
    """Deployment-route client: `/openai/deployments/{name}/audio/transcriptions?api-version=...`.

    `gpt-transcribe` answers 404 DeploymentNotFound on `/openai/v1/audio/transcriptions` in this resource, so
    audio calls use the deployment route (Learn: azure/foundry/openai/whisper-quickstart and the REST
    reference for 2025-04-01-preview). Same keyless bearer token as the v1 client."""
    if not settings.azure_openai_endpoint:
        raise RuntimeError("AZURE_OPENAI_ENDPOINT is not set")
    from urllib.parse import urlsplit

    import httpx
    from azure.identity import get_bearer_token_provider
    from openai import AzureOpenAI

    parts = urlsplit(settings.azure_openai_endpoint)
    return AzureOpenAI(
        azure_endpoint=f"{parts.scheme}://{parts.netloc}",
        api_version=TRANSCRIBE_API_VERSION,
        azure_ad_token_provider=get_bearer_token_provider(credential(), SCOPE_COGNITIVE),
        timeout=httpx.Timeout(timeout_s, connect=CONNECT_TIMEOUT_S),
        max_retries=0,
        http_client=http_client,
    )


def call[T](name: str, op: Callable[[float], T], timeout_s: float = CALL_TIMEOUT_S) -> T:
    """Timeout, at most 2 jittered retries and an OpenTelemetry span (guardrail 19)."""
    return retry_call(op, name=name, timeout_s=timeout_s)
