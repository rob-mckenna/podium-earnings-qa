"""Application Insights via the Azure Monitor OpenTelemetry distro (keyless: Entra token, no local auth).

The connection string only names the (private) ingestion endpoint; authentication is the app's managed
identity (Monitoring Metrics Publisher). Telemetry is never allowed to stop the app from starting, and the
connection string is never logged.
"""

from __future__ import annotations

import copy
import logging
import os
from collections.abc import Callable
from typing import Any

from opentelemetry.sdk.trace import SpanProcessor

from app.config import Settings

log = logging.getLogger(__name__)

_EXCEPTION_ATTRS_KEPT = ("exception.type", "podium.error_code")


class ExceptionScrubber(SpanProcessor):
    """Drops exception messages and stack traces from every span before export.

    Instrumentation (ASGI/FastAPI, requests, httpx) records unhandled exceptions with their message, which
    for database or validation errors can echo internal text. Only the exception type survives.
    """

    def on_end(self, span: Any) -> None:
        events = getattr(span, "_events", None)
        if events:
            for ev in events:
                attrs = getattr(ev, "attributes", None)
                if attrs and "exception.message" in attrs:
                    ev._attributes = {k: v for k, v in attrs.items() if k in _EXCEPTION_ATTRS_KEPT}
        status = getattr(span, "_status", None)
        if status is not None and getattr(status, "description", None):
            span._status = type(status)(status.status_code)


def scrub_handler(handler: logging.Handler) -> None:
    """Make `handler` emit records without traceback text (it can carry internal text); keep the type."""
    original = handler.emit

    def emit(record: logging.LogRecord) -> None:
        rec = copy.copy(record)
        if rec.exc_info and rec.exc_info[0] is not None:
            rec.msg = f"{record.getMessage()} [{rec.exc_info[0].__name__}]"
            rec.args = None
        rec.exc_info, rec.exc_text, rec.stack_info = None, None, None
        original(rec)

    handler.emit = emit  # type: ignore[method-assign]


def _scrub_distro_log_handlers() -> None:
    from opentelemetry.sdk._logs import LoggingHandler

    for h in logging.getLogger().handlers:
        if isinstance(h, LoggingHandler):
            scrub_handler(h)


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
    # Never record prompt/response content on GenAI spans (it holds approved and candidate text).
    os.environ.setdefault("OTEL_INSTRUMENTATION_GENAI_CAPTURE_MESSAGE_CONTENT", "false")
    os.environ.setdefault("AZURE_TRACING_GEN_AI_CONTENT_RECORDING_ENABLED", "false")
    try:
        (configure or _distro())(
            connection_string=settings.applicationinsights_connection_string,
            credential=credential_factory(),
            span_processors=[ExceptionScrubber()],
            instrumentation_options={"psycopg2": {"enabled": False}},
        )
        _scrub_distro_log_handlers()
    except Exception as exc:  # noqa: BLE001 - observability must not take the app down
        log.warning("telemetry not configured", extra={"error_type": type(exc).__name__})
        return False
    return True
