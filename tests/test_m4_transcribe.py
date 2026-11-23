"""M4 transcription route and grader telemetry (Learn: whisper-quickstart)."""

from __future__ import annotations

import functools
from types import SimpleNamespace

import httpx
import openai
import pytest
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

from app import resilience
from app.adapters import azure_common
from app.adapters.azure_grading import AzureKeyPointExtractor
from app.adapters.azure_openai import AzureTranscriber
from tests.test_azure_adapters import az_settings

SECRET = "Contoso internal transcript text"


@pytest.fixture
def spans(monkeypatch):
    exporter = InMemorySpanExporter()
    provider = TracerProvider()
    provider.add_span_processor(SimpleSpanProcessor(exporter))
    monkeypatch.setattr(resilience, "_tracer", provider.get_tracer("test"))
    return exporter


@pytest.fixture
def fake_credential(monkeypatch):
    cred = SimpleNamespace(get_token=lambda *a, **k: SimpleNamespace(token="tok", expires_on=9999999999))
    monkeypatch.setattr(azure_common, "credential", lambda: cred)


def _patch_sleep(monkeypatch, sleep):
    monkeypatch.setattr(azure_common, "retry_call", functools.partial(resilience.retry_call, sleep=sleep))


def _transcriber(handler, **kw):
    settings = az_settings(transcribe_deployment="gpt-transcribe", **kw)
    client = azure_common.openai_audio_client(
        settings, http_client=httpx.Client(transport=httpx.MockTransport(handler))
    )
    return AzureTranscriber(settings, client)


def test_transcribe_uses_the_deployment_route_with_a_pinned_api_version(fake_credential):
    seen = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json={"text": " hello "})

    assert _transcriber(handler).transcribe(b"RIFFxxxx", "audio/wav") == "hello"
    url = seen[0].url
    assert url.path == "/openai/deployments/gpt-transcribe/audio/transcriptions"
    assert url.params["api-version"] == "2025-04-01-preview"
    assert seen[0].headers["authorization"] == "Bearer tok"
    assert b'filename="clip.wav"' in seen[0].content


def test_transcribe_retries_429_honouring_retry_after_and_then_succeeds(fake_credential, monkeypatch):
    sleeps = []
    _patch_sleep(monkeypatch, sleeps.append)
    answers = [
        httpx.Response(429, headers={"retry-after": "3"}, json={}),
        httpx.Response(200, json={"text": "ok"}),
    ]
    assert _transcriber(lambda r: answers.pop(0)).transcribe(b"x", "audio/webm") == "ok"
    assert sleeps and sleeps[0] >= 3


def test_transcribe_does_not_retry_a_404(fake_credential, monkeypatch):
    calls = []
    _patch_sleep(monkeypatch, lambda s: None)

    def handler(request):
        calls.append(1)
        return httpx.Response(404, json={"error": {"code": "DeploymentNotFound"}})

    with pytest.raises(openai.NotFoundError):
        _transcriber(handler).transcribe(b"x", "audio/webm")
    assert len(calls) == 1


def test_grader_calls_record_finish_reason_and_token_counts_only(spans):
    usage = SimpleNamespace(
        completion_tokens=900, completion_tokens_details=SimpleNamespace(reasoning_tokens=850)
    )
    message = SimpleNamespace(content='{"key_points": [{"text": "' + SECRET + '", "required": true}]}')
    resp = SimpleNamespace(choices=[SimpleNamespace(message=message, finish_reason="stop")], usage=usage)
    chat = SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=lambda **kw: resp)))
    AzureKeyPointExtractor(az_settings(), chat).extract("FQ-9", ["x"])
    span = next(s for s in spans.get_finished_spans() if s.name == "openai.chat.keypoints")
    assert span.attributes["podium.finish_reason"] == "stop"
    assert span.attributes["podium.reasoning_tokens"] == 850
    assert span.attributes["podium.completion_tokens"] == 900
    assert SECRET not in repr(dict(span.attributes))


def test_truncation_is_visible_on_the_span(spans):
    message = SimpleNamespace(content="{")
    resp = SimpleNamespace(choices=[SimpleNamespace(message=message, finish_reason="length")], usage=None)
    chat = SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=lambda **kw: resp)))
    with pytest.raises(ValueError):
        AzureKeyPointExtractor(az_settings(), chat).extract("FQ-9", ["x"])
    spans_ = [s for s in spans.get_finished_spans() if s.name == "openai.chat.keypoints"]
    assert spans_[0].attributes["podium.finish_reason"] == "length"


class _Flaky(Exception):
    """A retryable transport failure (no 4xx status)."""


def _counting_chat(script):
    """Chat client whose create() replays `script` cyclically: an exception instance raises, a str returns."""
    calls = []

    def create(**kw):
        calls.append(kw)
        step = script[(len(calls) - 1) % len(script)]
        if isinstance(step, BaseException):
            raise step
        message = SimpleNamespace(content=step)
        return SimpleNamespace(choices=[SimpleNamespace(message=message, finish_reason="stop")], usage=None)

    return SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=create))), calls


GOOD_KEYPOINTS = '{"key_points": [{"text": "Adjusted EPS guidance", "required": true}]}'


def test_keypoint_extraction_makes_at_most_three_model_calls_in_total(spans, monkeypatch):
    """Transport retries and schema-validation retries share one budget: 1 call + at most 2 retries."""
    _patch_sleep(monkeypatch, lambda s: None)
    chat, calls = _counting_chat([_Flaky("reset"), _Flaky("reset"), "not json"])
    with pytest.raises((ValueError, _Flaky)):
        AzureKeyPointExtractor(az_settings(), chat).extract("FQ-9", ["x"])
    assert len(calls) == 3
    assert all(kw["timeout"] == azure_common.CALL_TIMEOUT_S for kw in calls)
    named = [s for s in spans.get_finished_spans() if s.name == "openai.chat.keypoints"]
    assert len(named) == 1 and named[0].attributes["podium.attempts"] == 3


def test_keypoint_extraction_recovers_from_invalid_output_within_the_budget(spans, monkeypatch):
    _patch_sleep(monkeypatch, lambda s: None)
    chat, calls = _counting_chat(["{", _Flaky("reset"), GOOD_KEYPOINTS])
    kps = AzureKeyPointExtractor(az_settings(), chat).extract("FQ-9", ["x"])
    assert [k.id for k in kps] == ["FQ-9-KP1"] and len(calls) == 3


def test_keypoint_extraction_does_not_retry_a_4xx(monkeypatch):
    _patch_sleep(monkeypatch, lambda s: None)
    bad = _Flaky("bad request")
    bad.status_code = 400
    chat, calls = _counting_chat([bad])
    with pytest.raises(_Flaky):
        AzureKeyPointExtractor(az_settings(), chat).extract("FQ-9", ["x"])
    assert len(calls) == 1


@pytest.mark.parametrize(
    ("content_type", "filename", "sent_type"),
    [
        ("audio/webm", "clip.webm", "audio/webm"),
        ("audio/webm;codecs=opus", "clip.webm", "audio/webm"),
        ("audio/mp4", "clip.mp4", "audio/mp4"),
        ("audio/ogg", "clip.ogg", "audio/ogg"),
        ("audio/mpeg", "clip.mp3", "audio/mpeg"),
        ("audio/wav", "clip.wav", "audio/wav"),
        ("Audio/X-WAV", "clip.wav", "audio/x-wav"),
    ],
)
def test_transcribe_names_the_file_after_the_audio_type(fake_credential, content_type, filename, sent_type):
    seen = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json={"text": "ok"})

    assert _transcriber(handler).transcribe(b"x", content_type) == "ok"
    body = seen[0].content
    assert f'filename="{filename}"'.encode() in body
    assert f"Content-Type: {sent_type}".encode() in body


@pytest.mark.parametrize("content_type", ["audio/flac", "video/webm", "", "text/plain"])
def test_transcribe_refuses_unsupported_audio_types_without_calling_the_model(fake_credential, content_type):
    calls = []
    with pytest.raises(ValueError):
        _transcriber(lambda r: calls.append(r) or httpx.Response(200, json={"text": "x"})).transcribe(
            b"x", content_type
        )
    assert calls == []
