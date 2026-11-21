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


def test_real_distro_path_scrubs_exception_text_from_exported_log_records(monkeypatch):
    from azure.core.credentials import AccessToken
    from azure.core.pipeline.transport._requests_basic import RequestsTransport
    from opentelemetry._logs import get_logger_provider
    from opentelemetry.sdk._logs import LogRecordProcessor
    import requests

    class _CaptureProcessor(LogRecordProcessor):
        def __init__(self) -> None:
            self.records: list[dict[str, object]] = []

        def on_emit(self, log_record) -> None:
            attrs = dict(log_record.log_record.attributes or {})
            self.records.append({"body": str(log_record.log_record.body), "attributes": attrs})

        def shutdown(self) -> None:
            return None

        def force_flush(self, timeout_millis: int = 30000) -> bool:  # noqa: ARG002
            return True

    class _Credential:
        def get_token(self, *_scopes, **_kwargs):
            return AccessToken("token", 2_147_483_647)

    def _no_network(*_args, **_kwargs):
        raise AssertionError("unexpected network call")

    class _TrackResponse:
        errors: list[object] = []
        items_received = 1
        items_accepted = 1

    monkeypatch.setenv("APPLICATIONINSIGHTS_STATSBEAT_DISABLED_ALL", "true")
    monkeypatch.setenv("APPLICATIONINSIGHTS_SDKSTATS_DISABLED", "true")
    from azure.monitor.opentelemetry import configure_azure_monitor
    from azure.monitor.opentelemetry import _configure as distro_config
    from azure.monitor.opentelemetry.exporter._generated.exporter._operations import _operations as generated_ops
    from azure.monitor.opentelemetry.exporter.export.logs import _processor as log_processor_module

    def _offline_configure(**kwargs):
        configure_azure_monitor(disable_offline_storage=True, **kwargs)

    class _NoExportProcessor(LogRecordProcessor):
        def __init__(self, *_args, **_kwargs) -> None:
            pass

        def on_emit(self, _log_record) -> None:
            return None

        def shutdown(self) -> None:
            return None

        def force_flush(self, timeout_millis: int = 30000) -> bool:  # noqa: ARG002
            return True

    def _track_no_network(self, body, **kwargs):  # noqa: ARG001
        cls = kwargs.get("cls")
        if cls:
            return cls(None, _TrackResponse(), {})
        return _TrackResponse()

    monkeypatch.setattr(distro_config, "_setup_tracing", lambda _configs: None)
    monkeypatch.setattr(distro_config, "_setup_metrics", lambda _configs: None)
    monkeypatch.setattr(distro_config, "_setup_live_metrics", lambda _configs: None)
    monkeypatch.setattr(log_processor_module, "_AzureBatchLogRecordProcessor", _NoExportProcessor)
    monkeypatch.setattr(generated_ops._AzureMonitorClientOperationsMixin, "track", _track_no_network)
    monkeypatch.setattr(requests.sessions.Session, "send", _no_network)
    monkeypatch.setattr(RequestsTransport, "send", _no_network)
    settings = make_settings(mock_azure=False, auth_mode="easyauth", applicationinsights_connection_string=CONN)
    root = logging.getLogger()
    original_handlers = list(root.handlers)
    capture = _CaptureProcessor()
    assert configure_telemetry(settings, configure=_offline_configure, credential_factory=_Credential) is True
    provider = get_logger_provider()
    provider.add_log_record_processor(capture)
    try:
        try:
            raise ValueError(SECRET)
        except ValueError:
            logging.getLogger("real-distro-scrub").exception("request failed")
        provider.force_flush()
    finally:
        provider.shutdown()
        for handler in list(root.handlers):
            if handler not in original_handlers:
                root.removeHandler(handler)

    dumped = repr(capture.records)
    assert SECRET not in dumped
    assert "exception.message" not in dumped
    assert "exception.stacktrace" not in dumped
    assert "Traceback (most recent call last)" not in dumped
    assert "exception.type" in dumped and "ValueError" in dumped
