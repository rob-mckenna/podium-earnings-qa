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
    assert rec.calls == [{"connection_string": CONN, "credential": cred}]


def test_failure_never_stops_the_app_and_never_logs_the_connection_string(caplog):
    rec = _Recorder(RuntimeError(f"bad {CONN}"))
    s = make_settings(mock_azure=False, auth_mode="easyauth", applicationinsights_connection_string=CONN)
    with caplog.at_level(logging.WARNING):
        assert configure_telemetry(s, configure=rec, credential_factory=object) is False
    assert "InstrumentationKey" not in caplog.text and CONN not in caplog.text
