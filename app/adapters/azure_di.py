"""Document Intelligence `prebuilt-layout` adapter (SQUAD_BOOTSTRAP.md section 3.2, OQ-01).

Keyless (`DefaultAzureCredential`), PDF bytes in the request body, `styleFont` add-on so styles carry
`backgroundColor`. Offsets use unicode code points so they index Python strings directly.
"""

from __future__ import annotations

import io
from typing import Any

from app.adapters.azure_common import (
    CONNECT_TIMEOUT_S,
    DI_REQUEST_READ_TIMEOUT_S,
    DI_TIMEOUT_S,
    call,
    credential,
    sdk_client_kwargs,
)
from app.config import Settings

MODEL_ID = "prebuilt-layout"


class AzureDocumentIntelligence:
    def __init__(self, settings: Settings, client: Any | None = None) -> None:
        self._settings = settings
        self._client = client

    def _get_client(self) -> Any:
        if self._client is None:
            if not self._settings.foundry_account_endpoint:
                raise RuntimeError("FOUNDRY_ACCOUNT_ENDPOINT is not set")
            from azure.ai.documentintelligence import DocumentIntelligenceClient

            self._client = DocumentIntelligenceClient(
                endpoint=self._settings.foundry_account_endpoint,
                credential=credential(),
                **sdk_client_kwargs(),
            )
        return self._client

    def analyze_layout(self, pdf_bytes: bytes) -> dict[str, Any]:
        client = self._get_client()

        def op(timeout_s: float) -> dict[str, Any]:
            poller = client.begin_analyze_document(
                MODEL_ID,
                io.BytesIO(pdf_bytes),
                features=["styleFont"],
                string_index_type="unicodeCodePoint",
                content_type="application/octet-stream",
                connection_timeout=CONNECT_TIMEOUT_S,
                read_timeout=DI_REQUEST_READ_TIMEOUT_S,
            )
            result = poller.result(timeout=timeout_s)
            return result.as_dict()  # wire-format (camelCase) keys, the shape the chunker reads

        return call("di.analyze_layout", op, timeout_s=DI_TIMEOUT_S)

    def ping(self) -> None:
        """Readiness: a read-only control-plane call that proves endpoint, DNS and role assignment."""
        from azure.ai.documentintelligence import DocumentIntelligenceAdministrationClient

        client = DocumentIntelligenceAdministrationClient(
            endpoint=self._settings.foundry_account_endpoint,
            credential=credential(),
            **sdk_client_kwargs(),
        )
        call("di.ping", lambda t: client.get_resource_details(timeout=t))
