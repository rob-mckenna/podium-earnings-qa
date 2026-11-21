"""Application Insights via the Azure Monitor OpenTelemetry distro (keyless: Entra token, no local auth).

The connection string only names the (private) ingestion endpoint; authentication is the app's managed
identity (Monitoring Metrics Publisher). Telemetry is never allowed to stop the app from starting, and the
connection string is never logged.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from typing import Any

from app.config import Settings

log = logging.getLogger(__name__)


def _distro() -> Callable[..., None]:
    from azure.monitor.opentelemetry import configure_azure_monitor

    return configure_azure_monitor


def _credential() -> Any:
    from app.adapters.azure_common import credential

    return credential()


def configure_telemetry(
    settings: Settings,
    configure: Callable[..., None] | None = None,
    credential_factory: Callable[[], Any] = _credential,
) -> bool:
    """Start exporting traces, metrics and logs. Returns whether the distro was configured."""
    if settings.mock_azure or not settings.applicationinsights_connection_string:
        return False
    try:
        (configure or _distro())(
            connection_string=settings.applicationinsights_connection_string,
            credential=credential_factory(),
        )
    except Exception as exc:  # noqa: BLE001 - observability must not take the app down
        log.warning("telemetry not configured", extra={"error_type": type(exc).__name__})
        return False
    return True
