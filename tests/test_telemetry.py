"""Application Insights wiring: the distro must be configured at startup, with Entra auth (keyless)."""

import logging

from app.telemetry import configure_telemetry
from tests.conftest import make_settings

CONN = "InstrumentationKey=00000000-0000-0000-0000-000000000000;IngestionEndpoint=https://example.invalid/"


class _Recorder:
    def __init__(self, error: Exception | None = None) -> None:
        self.calls: list[dict] = []
        self.error = error

    def __call__(self, **kwargs) -> None:
        self.calls.append(kwargs)
        if self.error:
            raise self.error


def test_noop_in_mock_mode_even_with_a_connection_string():
    rec = _Recorder()
    s = make_settings(mock_azure=True, applicationinsights_connection_string=CONN)
    assert configure_telemetry(s, configure=rec, credential_factory=object) is False
    assert rec.calls == []


def test_noop_without_a_connection_string():
    rec = _Recorder()
    s = make_settings(mock_azure=False, auth_mode="easyauth", applicationinsights_connection_string="")
    assert configure_telemetry(s, configure=rec, credential_factory=object) is False
    assert rec.calls == []


def test_configures_distro_with_connection_string_and_token_credential():
    rec, cred = _Recorder(), object()
    s = make_settings(mock_azure=False, auth_mode="easyauth", applicationinsights_connection_string=CONN)
    assert configure_telemetry(s, configure=rec, credential_factory=lambda: cred) is True
    call = rec.calls[0]
    assert call["connection_string"] == CONN and call["credential"] is cred


def test_failure_never_stops_the_app_and_never_logs_the_connection_string(caplog):
    rec = _Recorder(RuntimeError(f"bad {CONN}"))
    s = make_settings(mock_azure=False, auth_mode="easyauth", applicationinsights_connection_string=CONN)
    with caplog.at_level(logging.WARNING):
        assert configure_telemetry(s, configure=rec, credential_factory=object) is False
    assert "InstrumentationKey" not in caplog.text and CONN not in caplog.text


# ---------------------------------------------------------------- exception text must never leave the process

SECRET = "DETAIL: Key (text)=(internal pipeline note) already exists"


def test_distro_gets_scrubbing_span_processor_and_no_psycopg_instrumentation():
    from app.telemetry import ExceptionScrubber

    rec = _Recorder()
    s = make_settings(mock_azure=False, auth_mode="easyauth", applicationinsights_connection_string=CONN)
    configure_telemetry(s, configure=rec, credential_factory=object)
    call = rec.calls[0]
    assert any(isinstance(p, ExceptionScrubber) for p in call["span_processors"])
    assert call["instrumentation_options"]["psycopg2"] == {"enabled": False}


def test_genai_content_capture_is_disabled_by_default(monkeypatch):
    for k in (
        "OTEL_INSTRUMENTATION_GENAI_CAPTURE_MESSAGE_CONTENT",
        "AZURE_TRACING_GEN_AI_CONTENT_RECORDING_ENABLED",
    ):
        monkeypatch.delenv(k, raising=False)
    s = make_settings(mock_azure=False, auth_mode="easyauth", applicationinsights_connection_string=CONN)
    configure_telemetry(s, configure=_Recorder(), credential_factory=object)
    import os

    assert os.environ["OTEL_INSTRUMENTATION_GENAI_CAPTURE_MESSAGE_CONTENT"] == "false"
    assert os.environ["AZURE_TRACING_GEN_AI_CONTENT_RECORDING_ENABLED"] == "false"


def test_scrubber_drops_exception_message_and_stacktrace_from_exported_spans():
    from opentelemetry.sdk.trace import TracerProvider
    from opentelemetry.sdk.trace.export import SimpleSpanProcessor
    from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

    from app.telemetry import ExceptionScrubber

    exporter = InMemorySpanExporter()
    provider = TracerProvider()
    provider.add_span_processor(ExceptionScrubber())
    provider.add_span_processor(SimpleSpanProcessor(exporter))
    with provider.get_tracer("t").start_as_current_span("GET /api") as span:
        try:
            raise ValueError(SECRET)
        except ValueError as exc:
            span.record_exception(exc)  # what the ASGI/FastAPI instrumentation does on a 500
        span.set_status(
            __import__("opentelemetry.trace", fromlist=["Status"]).Status(
                __import__("opentelemetry.trace", fromlist=["StatusCode"]).StatusCode.ERROR, SECRET
            )
        )
    (done,) = exporter.get_finished_spans()
    dumped = repr([(e.name, dict(e.attributes)) for e in done.events]) + str(done.status.description)
    assert SECRET not in dumped and "internal pipeline note" not in dumped
    assert any(e.attributes.get("exception.type") == "ValueError" for e in done.events)


def test_log_handler_scrub_removes_traceback_text_but_keeps_exception_type():
    from app.telemetry import scrub_handler

    seen: list[logging.LogRecord] = []

    class H(logging.Handler):
        def emit(self, record):
            seen.append(record)

    h = H()
    scrub_handler(h)
    log = logging.getLogger("scrub-test")
    log.propagate = False
    log.addHandler(h)
    try:
        raise ValueError(SECRET)
    except ValueError:
        log.exception("request failed")
    (rec,) = seen
    assert rec.exc_info is None and not rec.exc_text
    assert SECRET not in rec.getMessage() and "ValueError" in rec.getMessage()
