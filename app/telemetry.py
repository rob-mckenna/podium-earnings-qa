"""Application Insights via the Azure Monitor OpenTelemetry distro (keyless: Entra token, no local auth).

The connection string only names the (private) ingestion endpoint; authentication is the app's managed
identity (Monitoring Metrics Publisher). Telemetry is never allowed to stop the app from starting, and the
connection string is never logged.
"""

from __future__ import annotations

import logging
import os
from collections.abc import Callable
from typing import Any

from opentelemetry.sdk._logs import LogRecordProcessor
from opentelemetry.sdk.trace import SpanProcessor

from app.config import Settings

log = logging.getLogger(__name__)

_EXCEPTION_ATTRS_KEPT = ("exception.type", "podium.error_code")
_LOG_EXCEPTION_ATTRS_DROPPED = ("exception.message", "exception.stacktrace")


class ExceptionScrubber(SpanProcessor):
    """Drops exception messages and stack traces from every span before export.

    Instrumentation (ASGI/FastAPI, requests, httpx) records unhandled exceptions with their message, which
    for database or validation errors can echo internal text. Only the exception type survives.

    This rewrites private SDK attributes (`Span._events`, `Event._attributes`, `Span._status`), as the SDK has
    no public hook to edit a finished span. `scrubber_works()` proves it on the installed SDK before telemetry
    is enabled, and tests/test_telemetry.py fails loudly if the attributes are renamed.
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


def scrubber_works() -> bool:
    """Self-test on the installed OTel SDK: a recorded exception message must not survive the scrubber."""
    probe = "podium-scrubber-probe"
    try:
        from opentelemetry.sdk.trace import TracerProvider
        from opentelemetry.trace import Status, StatusCode

        span = TracerProvider().get_tracer(__name__).start_span("scrubber-self-test")
        span.record_exception(ValueError(probe))
        span.set_status(Status(StatusCode.ERROR, probe))
        span.end()
        ExceptionScrubber().on_end(span)
        attrs = [dict(e.attributes or {}) for e in span.events]
        leaked = probe in repr(attrs) or probe in str(span.status.description)
        return not leaked and any(a.get("exception.type") == "ValueError" for a in attrs)
    except Exception:  # noqa: BLE001 - any surprise means the scrubber cannot be trusted
        return False


class ExceptionLogRecordScrubber(LogRecordProcessor):
    """Drops exception message and stack trace fields from exported log records."""

    def on_emit(self, log_record: Any) -> None:
        attrs = getattr(getattr(log_record, "log_record", None), "attributes", None)
        if attrs:
            for key in _LOG_EXCEPTION_ATTRS_DROPPED:
                attrs.pop(key, None)

    def shutdown(self) -> None:
        return None

    def force_flush(self, timeout_millis: int = 30000) -> bool:  # noqa: ARG002
        return True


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
    if not scrubber_works():
        # Export nothing rather than risk exporting exception messages that may echo internal text.
        log.warning("telemetry not configured: exception scrubber self-test failed (check the OTel SDK)")
        return False
    # Never record prompt/response content on GenAI spans (it holds approved and candidate text).
    os.environ.setdefault("OTEL_INSTRUMENTATION_GENAI_CAPTURE_MESSAGE_CONTENT", "false")
    os.environ.setdefault("AZURE_TRACING_GEN_AI_CONTENT_RECORDING_ENABLED", "false")
    try:
        # SQL instrumentation stays off: the distro only instruments psycopg2 and the app uses psycopg 3.
        (configure or _distro())(
            connection_string=settings.applicationinsights_connection_string,
            credential=credential_factory(),
            span_processors=[ExceptionScrubber()],
            log_record_processors=[ExceptionLogRecordScrubber()],
        )
    except Exception as exc:  # noqa: BLE001 - observability must not take the app down
        log.warning("telemetry not configured", extra={"error_type": type(exc).__name__})
        return False
    return True
