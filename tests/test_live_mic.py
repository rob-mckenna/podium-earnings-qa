"""M6 S4: live microphone input (§3.7 "Microphone mode", §7 `/ws/live/{id}/audio`, frozen in S0 #75).

The audio socket is IR/Admin only, one per session, on the shared guard; frames are raw PCM16 (24 kHz, mono,
little endian) in binary messages. They go to the realtime transcription adapter (`turn_detection: null`, the
app commits at each pause and forces a commit after `LIVE_MIC_FORCE_COMMIT_MS`), whose finals feed the S2
pipeline. In mock mode a deterministic transcriber replays SIM-A lines, one per commit. Audio and transcript
text never reach the logs.
"""

from __future__ import annotations

import asyncio
import base64
import contextlib
import logging
import random
import struct
import time
from typing import Any

import pytest
from websockets.exceptions import ConnectionClosedOK

from app import ws_guard
from app.live.clock import VirtualClock
from app.live.mic import (
    RECONNECT_BASE_S,
    RECONNECT_FLOOR_S,
    RECONNECT_HEALTHY_S,
    RECONNECT_MAX_S,
    MockTranscriber,
    NullDiarizer,
    RealtimeTranscriber,
    ScriptDiarizer,
    SilenceCommitter,
)
from app.models import VoiceEvent
from tests.conftest import make_settings
from tests.live_fakes import assert_ir_frame
from tests.rehearsal_fakes import FakeSocket, settle
from tests.test_live_api import SCRIPT, as_role, close_code, drain_to_close, live_app, recv_until

RATE = 24000
FRAME_MS = 100
ENDPOINT = "https://res.openai.azure.com/openai/v1/"
SIM_A = next(s for s in SCRIPT["sessions"] if s["id"] == "SIM-A")["segments"]


def tone(ms: int, amp: int = 8000) -> bytes:
    n = RATE * ms // 1000
    return struct.pack(f"<{n}h", *((amp if (i // 12) % 2 else -amp) for i in range(n)))


def silence(ms: int) -> bytes:
    return bytes(2 * RATE * ms // 1000)


def frames(pcm: bytes, ms: int = FRAME_MS) -> list[bytes]:
    size = 2 * RATE * ms // 1000
    return [pcm[i : i + size] for i in range(0, len(pcm), size)]


def utterance(speech_ms: int = 500, pause_ms: int = 800) -> list[bytes]:
    return frames(tone(speech_ms)) + frames(silence(pause_ms))


def audio_url(sid: str) -> str:
    return f"/ws/live/{sid}/audio"


def mic_session(client: Any, **body: Any) -> str:
    r = client.post("/api/live/sessions", json={"source": "microphone", **body})
    assert r.status_code == 201, r.text
    return r.json()["session_id"]


def wait_for(pred: Any, timeout: float = 5.0) -> None:
    deadline = time.monotonic() + timeout
    while not pred():
        assert time.monotonic() < deadline, "condition never became true"
        time.sleep(0.01)


def of_type(frames_: list[dict[str, Any]], type_: str) -> list[dict[str, Any]]:
    return [f for f in frames_ if f["type"] == type_]


class RecordingTranscriber:
    """Stands in for the transcription adapter: records what reaches it, emits nothing."""

    def __init__(self) -> None:
        self.audio: list[bytes] = []
        self.started = False
        self.closed = False
        self._q: asyncio.Queue[Any] = asyncio.Queue()

    async def start(self) -> None:
        self.started = True

    async def send_audio(self, pcm: bytes) -> None:
        self.audio.append(pcm)

    async def close(self) -> None:
        self.closed = True
        self._q.put_nowait(None)

    async def events(self):
        while (ev := await self._q.get()) is not None:
            yield ev


class ScriptedConnector:
    """`connect(url, headers)`: each call takes the next outcome, a socket or an exception to raise."""

    def __init__(self, *outcomes: Any) -> None:
        self.outcomes = list(outcomes)
        self.calls: list[tuple[str, dict[str, str]]] = []

    async def __call__(self, url: str, headers: dict[str, str]) -> Any:
        self.calls.append((url, dict(headers)))
        outcome = self.outcomes.pop(0) if self.outcomes else OSError("no more sockets")
        if isinstance(outcome, BaseException):
            raise outcome
        return outcome


def rt_settings(**kw: Any):
    return make_settings(
        azure_openai_endpoint=ENDPOINT, realtime_transcribe_deployment="gpt-realtime-whisper", **kw
    )


def realtime(*outcomes: Any, clock: Any = None, sleeps: list[float] | None = None, **kw: Any):
    connector = ScriptedConnector(*outcomes)

    async def sleep(s: float) -> None:
        if sleeps is not None:
            sleeps.append(s)

    transcriber = RealtimeTranscriber(
        rt_settings(**kw),
        clock or VirtualClock(),
        connect=connector,
        token_provider=lambda: "TOKEN",
        sleep=sleep,
        rng=random.Random(7),
    )
    return transcriber, connector


async def take(transcriber: Any, count: int, timeout: float = 2.0) -> list[VoiceEvent]:
    out: list[VoiceEvent] = []

    async def run() -> None:
        async for ev in transcriber.events():
            out.append(ev)
            if len(out) >= count:
                return

    await asyncio.wait_for(run(), timeout)
    return out


def inputs(events: list[VoiceEvent]) -> list[str]:
    return [e.data["state"] for e in events if e.type == "input"]


# --------------------------------------------------------------------------- segmentation (no server VAD)


def feed_all(committer: SilenceCommitter, chunks: list[bytes], clock: VirtualClock) -> list[tuple[int, Any]]:
    out = []
    for i, chunk in enumerate(chunks):
        clock.advance(FRAME_MS / 1000)
        action = committer.feed(chunk, clock.monotonic())
        if action is not None:
            out.append((i, action))
    return out


def test_a_pause_of_the_commit_window_after_speech_commits_once():
    clock = VirtualClock()
    committer = SilenceCommitter(commit_silence_ms=700, force_commit_ms=3000)
    chunks = frames(tone(500)) + frames(silence(1500))
    actions = feed_all(committer, chunks, clock)
    # 5 speech frames, then the 7th silent frame completes 700 ms of silence: one commit, nothing after.
    assert [(i, a.kind) for i, a in actions] == [(11, "commit")]
    commit = actions[0][1]
    assert commit.speech_end == pytest.approx(0.5) and commit.speech_start == pytest.approx(0.1)


def test_a_shorter_pause_does_not_commit_and_long_speech_is_force_committed():
    clock = VirtualClock()
    committer = SilenceCommitter(commit_silence_ms=700, force_commit_ms=3000)
    chunks = frames(tone(1000)) + frames(silence(600)) + frames(tone(1400))
    actions = feed_all(committer, chunks, clock)
    assert [(i, a.kind) for i, a in actions] == [(29, "commit")]  # 3000 ms of audio without a commit


def test_silence_alone_is_cleared_not_committed():
    clock = VirtualClock()
    committer = SilenceCommitter(commit_silence_ms=700, force_commit_ms=3000)
    actions = feed_all(committer, frames(silence(3000)), clock)
    assert [(i, a.kind) for i, a in actions] == [(29, "clear")]


# --------------------------------------------------------------------------- realtime transcription adapter


def test_transcription_session_uses_the_v1_intent_url_a_bearer_token_and_no_turn_detection():
    async def go():
        sock = FakeSocket()
        transcriber, connector = realtime(sock)
        await transcriber.start()
        assert inputs(await take(transcriber, 1)) == ["ok"]
        url, headers = connector.calls[0]
        assert url == "wss://res.openai.azure.com/openai/v1/realtime?intent=transcription"
        assert "api-version" not in url
        assert headers == {"Authorization": "Bearer TOKEN"}
        assert sock.sent[0] == {
            "type": "session.update",
            "session": {
                "type": "transcription",
                "audio": {
                    "input": {
                        "format": {"type": "audio/pcm", "rate": 24000},
                        "transcription": {"model": "gpt-realtime-whisper"},
                        "turn_detection": None,
                    }
                },
            },
        }
        await transcriber.close()

    asyncio.run(go())


def test_audio_is_appended_then_committed_at_the_pause_and_the_transcript_becomes_partials_and_a_final():
    async def go():
        clock = VirtualClock()
        sock = FakeSocket()
        transcriber, _ = realtime(sock, clock=clock)
        await transcriber.start()
        await take(transcriber, 1)
        chunks = utterance()
        for chunk in chunks:
            clock.advance(FRAME_MS / 1000)
            await transcriber.send_audio(chunk)
        appended = [base64.b64decode(e["audio"]) for e in sock.of_type("input_audio_buffer.append")]
        assert appended == chunks
        types = [e["type"] for e in sock.sent[1:]]
        assert types.count("input_audio_buffer.commit") == 1
        assert types.index("input_audio_buffer.commit") == 12  # right after the 7th silent frame
        speech_end = 0.5
        sock.push({"type": "input_audio_buffer.committed", "item_id": "item_9", "previous_item_id": None})
        sock.push(
            {"type": "conversation.item.input_audio_transcription.delta", "item_id": "item_9", "delta": "How"}
        )
        sock.push(
            {
                "type": "conversation.item.input_audio_transcription.delta",
                "item_id": "item_9",
                "delta": " so?",
            }
        )
        await settle()
        clock.advance(0.35)
        sock.push(
            {
                "type": "conversation.item.input_audio_transcription.completed",
                "item_id": "item_9",
                "content_index": 0,
                "transcript": "How so?",
            }
        )
        events = await take(transcriber, 3)
        assert [(e.type, e.data["text"]) for e in events] == [
            ("transcript.partial", "How"),
            ("transcript.partial", "How so?"),
            ("transcript.final", "How so?"),
        ]
        final = events[-1].data
        assert final["speech_start"] == pytest.approx(0.1)
        assert final["speech_end"] == pytest.approx(speech_end)
        assert final["asr_ms"] == pytest.approx((clock.monotonic() - speech_end) * 1000)
        await transcriber.close()

    asyncio.run(go())


def test_silence_only_audio_clears_the_upstream_buffer():
    async def go():
        clock = VirtualClock()
        sock = FakeSocket()
        transcriber, _ = realtime(sock, clock=clock)
        await transcriber.start()
        await take(transcriber, 1)  # connected
        for chunk in frames(silence(3000)):
            clock.advance(FRAME_MS / 1000)
            await transcriber.send_audio(chunk)
        assert sock.of_type("input_audio_buffer.commit") == []
        assert len(sock.of_type("input_audio_buffer.clear")) == 1
        await transcriber.close()

    asyncio.run(go())


def test_a_dropped_upstream_reconnects_and_reapplies_the_session():
    async def go():
        s1, s2 = FakeSocket(), FakeSocket()
        transcriber, connector = realtime(s1, s2)
        await transcriber.start()
        s1.drop()
        assert inputs(await take(transcriber, 3)) == ["ok", "reconnecting", "ok"]
        assert len(connector.calls) == 2 and len(s2.of_type("session.update")) == 1
        await transcriber.close()

    asyncio.run(go())


def test_an_upstream_clean_close_reconnects_instead_of_ending():
    async def go():
        s1, s2 = FakeSocket(), FakeSocket()
        transcriber, _ = realtime(s1, s2)
        await transcriber.start()
        s1._in.put_nowait(ConnectionClosedOK(None, None))  # e.g. the upstream session's expiry
        assert inputs(await take(transcriber, 3)) == ["ok", "reconnecting", "ok"]
        await transcriber.close()

    asyncio.run(go())


def test_reconnect_backs_off_between_cycles_and_reports_unavailable_until_it_is_back():
    async def go():
        sleeps: list[float] = []
        clock = VirtualClock()
        s1, s2 = FakeSocket(), FakeSocket()
        failures = [OSError("down")] * 6  # two full cycles: one attempt plus two retries each
        transcriber, connector = realtime(s1, *failures, s2, clock=clock, sleeps=sleeps)
        await transcriber.start()
        await settle()
        clock.advance(RECONNECT_HEALTHY_S)  # s1 stayed up long enough: its drop starts a fresh backoff
        s1.drop()
        events = await take(transcriber, 4)
        assert inputs(events) == ["ok", "reconnecting", "unavailable", "ok"]
        assert len(connector.calls) == 1 + 6 + 1
        cycle_waits = [s for s in sleeps if s >= 1]
        assert len(cycle_waits) == 2
        assert 1 <= cycle_waits[0] < 2 and 2 <= cycle_waits[1] < 4  # d doubles, wait in [d, 2d)
        await transcriber.close()

    asyncio.run(go())


class ClosingConnector:
    """Security's B1 case (PR #97): every connect succeeds and the upstream closes straight away, optionally
    after sending one unsolicited event first (the re-review case on 4742004e)."""

    def __init__(self, first_event: dict[str, Any] | None = None) -> None:
        self.calls = 0
        self.first_event = first_event

    async def __call__(self, url: str, headers: dict[str, str]) -> FakeSocket:
        self.calls += 1
        sock = FakeSocket()
        if self.first_event is not None:
            sock.push(self.first_event)
        sock._in.put_nowait(ConnectionClosedOK(None, None))
        return sock


UNSOLICITED = {
    "delta": {"type": "conversation.item.input_audio_transcription.delta", "item_id": "item_x", "delta": "x"},
    "committed": {"type": "input_audio_buffer.committed", "item_id": "item_x", "previous_item_id": None},
    "completed": {
        "type": "conversation.item.input_audio_transcription.completed",
        "item_id": "item_x",
        "content_index": 0,
        "transcript": "x",
    },
}


@pytest.mark.parametrize("first_event", [None, *UNSOLICITED], ids=["none", *UNSOLICITED])
def test_an_upstream_that_closes_on_open_backs_off_instead_of_reconnecting_at_once(first_event):
    """Guardrail 19: the backoff resets only after a healthy connection, so the connects are bounded. An
    event that matches nothing sent on that upstream (Security's re-review of 4742004e) proves nothing: the
    connect rate must not depend on what the upstream sends."""

    async def go():
        clock = VirtualClock()
        waits: list[float] = []
        horizon = asyncio.Event()

        async def sleep(s: float) -> None:
            waits.append(s)
            clock.advance(s)
            if clock.monotonic() >= 120:
                horizon.set()
                await asyncio.Event().wait()  # park the loop at two virtual minutes

        connector = ClosingConnector(UNSOLICITED.get(first_event))
        transcriber = RealtimeTranscriber(
            rt_settings(),
            clock,
            connect=connector,
            token_provider=lambda: "TOKEN",
            sleep=sleep,
            rng=random.Random(7),
        )
        await transcriber.start()
        with contextlib.suppress(TimeoutError):
            await asyncio.wait_for(horizon.wait(), 1.0)
        calls = connector.calls
        await transcriber.close()
        assert calls <= 10, f"{calls} connects in two virtual minutes"
        assert calls == len(waits)  # one wait before every reconnect; the parked wait never connects
        for cycle, wait in enumerate(waits, start=1):
            d = min(RECONNECT_MAX_S, RECONNECT_BASE_S * 2 ** (cycle - 1))
            assert d <= wait < 2 * d

    asyncio.run(go())


async def _commit_one_utterance(transcriber: Any, clock: VirtualClock) -> None:
    for chunk in utterance():
        clock.advance(FRAME_MS / 1000)
        await transcriber.send_audio(chunk)


@pytest.mark.parametrize("proof", ["committed", "completed"])
def test_a_result_for_a_commit_sent_on_that_upstream_proves_it_and_resets_the_backoff(proof):
    async def go():
        sleeps: list[float] = []
        clock = VirtualClock()
        s1, s2, s3 = FakeSocket(), FakeSocket(), FakeSocket()
        s1._in.put_nowait(ConnectionClosedOK(None, None))  # closes on open: the next connect waits [1, 2)
        transcriber, connector = realtime(s1, s2, s3, clock=clock, sleeps=sleeps)
        await transcriber.start()
        assert inputs(await take(transcriber, 3)) == ["ok", "reconnecting", "ok"]
        await _commit_one_utterance(transcriber, clock)
        assert len(s2.of_type("input_audio_buffer.commit")) == 1
        s2.push({"type": "input_audio_buffer.committed", "item_id": "i1", "previous_item_id": None})
        if proof == "completed":
            s2.push(
                {
                    "type": "conversation.item.input_audio_transcription.completed",
                    "item_id": "i1",
                    "content_index": 0,
                    "transcript": "x",
                }
            )
        await settle()
        s2.drop()
        await take(transcriber, 2 + (proof == "completed"))  # [final,] reconnecting, ok
        assert len(connector.calls) == 3
        # s1's close waited a full cycle; s2 was healthy, so s2 → s3 waits only the short jittered floor.
        assert len(sleeps) == 2 and 1 <= sleeps[0] < 2
        assert RECONNECT_FLOOR_S <= sleeps[1] < 2 * RECONNECT_FLOOR_S < RECONNECT_BASE_S
        await transcriber.close()

    asyncio.run(go())


def test_a_reconnect_after_a_healthy_upstream_still_waits_a_jittered_floor():
    """Guardrail 19 (PR #97 B1): even a healthy upstream's close (e.g. the 60-minute expiry) never reconnects
    with no wait, so a backoff reset can never become a zero-wait loop."""

    async def go():
        sleeps: list[float] = []
        clock = VirtualClock()
        socks = [FakeSocket() for _ in range(4)]
        transcriber, connector = realtime(*socks, clock=clock, sleeps=sleeps)
        await transcriber.start()
        await take(transcriber, 1)
        for sock in socks[:3]:
            await settle()
            clock.advance(RECONNECT_HEALTHY_S)
            sock._in.put_nowait(ConnectionClosedOK(None, None))  # expiry after a healthy session
            await take(transcriber, 2)  # reconnecting, ok
        assert len(connector.calls) == 4
        assert len(sleeps) == 3
        assert all(RECONNECT_FLOOR_S <= s < 2 * RECONNECT_FLOOR_S for s in sleeps)
        assert len(set(sleeps)) == 3  # jittered, not a fixed delay
        await transcriber.close()

    asyncio.run(go())


def test_the_first_connect_failing_keeps_retrying_in_the_background():
    async def go():
        sock = FakeSocket()
        transcriber, _ = realtime(*[OSError("down")] * 3, sock, sleeps=[])
        await transcriber.start()  # never raises: the audio socket stays up while transcription is down
        assert inputs(await take(transcriber, 2)) == ["unavailable", "ok"]
        assert len(sock.of_type("session.update")) == 1
        await transcriber.close()

    asyncio.run(go())


def test_audio_is_dropped_while_the_upstream_is_down():
    async def go():
        s1 = FakeSocket()
        transcriber, _ = realtime(s1, *[OSError("down")] * 30, sleeps=[])
        await transcriber.start()
        s1.drop()
        await take(transcriber, 3)  # ok, reconnecting, unavailable
        before = len(s1.sent)
        for chunk in utterance():
            await transcriber.send_audio(chunk)
        assert len(s1.sent) == before
        await transcriber.close()

    asyncio.run(go())


def test_upstream_errors_and_failed_transcriptions_are_logged_by_code_only(caplog):
    caplog.set_level(logging.DEBUG)

    async def go():
        sock = FakeSocket()
        transcriber, _ = realtime(sock)
        await transcriber.start()
        await take(transcriber, 1)
        sock.push(
            {
                "type": "conversation.item.input_audio_transcription.failed",
                "item_id": "item_1",
                "error": {
                    "type": "transcription_error",
                    "code": "audio_unintelligible",
                    "message": "SECRET-A",
                },
            }
        )
        sock.push({"type": "error", "error": {"code": "invalid_value", "message": "SECRET-B"}})
        await settle()
        await transcriber.close()

    asyncio.run(go())
    logged = "\n".join(r.getMessage() for r in caplog.records)
    assert "audio_unintelligible" in logged and "invalid_value" in logged
    assert "SECRET" not in logged


def test_mock_transcriber_replays_script_lines_one_per_commit_with_diarizer_hints():
    async def go():
        clock = VirtualClock()
        transcriber = MockTranscriber(make_settings(), clock)
        await transcriber.start()
        for _ in range(2):
            for chunk in utterance():
                clock.advance(FRAME_MS / 1000)
                await transcriber.send_audio(chunk)
        events = await take(transcriber, 5)
        finals = [e.data for e in events if e.type == "transcript.final"]
        assert [f["text"] for f in finals] == [SIM_A[0]["text"], SIM_A[1]["text"]]
        assert inputs(events) == ["ok"]
        assert ScriptDiarizer().label(finals[0]) == (SIM_A[0]["speaker_role"], SIM_A[0]["speaker_id"])
        assert NullDiarizer().label(finals[0]) == ("unknown", None)
        await transcriber.close()

    asyncio.run(go())


# --------------------------------------------------------------------------- the audio socket (§7)


def test_audio_socket_refusals_close_with_the_contract_codes():
    with live_app() as client:
        sid = mic_session(client)
        script_sid = client.post("/api/live/sessions", json={"source": "script"}).json()["session_id"]
        refused = (1008, "session_unavailable")
        assert close_code(client, audio_url(sid), headers=as_role("Executive")) == refused
        assert close_code(client, audio_url(sid), headers={"Origin": "https://evil.example"}) == refused
        assert close_code(client, audio_url("nope")) == refused
        assert close_code(client, audio_url(script_sid)) == refused
        client.post(f"/api/live/sessions/{sid}/stop")
        assert close_code(client, audio_url(sid)) == refused


def test_one_audio_socket_per_session_and_only_the_same_users_resume_after_a_guard_close_is_1013(monkeypatch):
    now = [100.0]
    monkeypatch.setattr(ws_guard, "_monotonic", lambda: now[0])
    with live_app(live_audio_max_frame_bytes=4800) as client:
        sid = mic_session(client)
        with client.websocket_connect(audio_url(sid)) as first:
            # A second socket, from another user or the same one, is refused for good while one is open.
            assert close_code(client, audio_url(sid), headers=as_role("Admin")) == (
                1008,
                "session_unavailable",
            )
            assert close_code(client, audio_url(sid)) == (1008, "session_unavailable")
            first.send_bytes(bytes(4802))  # over LIVE_AUDIO_MAX_FRAME_BYTES: the guard closes it
            _, code, reason = drain_to_close(first)
        assert (code, reason) == (1009, "too_big")
        assert close_code(client, audio_url(sid)) == (1013, "rate_limited")
        now[0] += ws_guard.RECONNECT_MIN_S
        with client.websocket_connect(audio_url(sid)) as again:
            again.send_bytes(silence(FRAME_MS))


def test_audio_frame_rate_over_the_cap_closes_1013():
    with live_app(live_audio_max_frames_per_s=2) as client:
        sid = mic_session(client)
        with client.websocket_connect(audio_url(sid)) as ws:
            for _ in range(10):
                ws.send_bytes(silence(10))
            _, code, reason = drain_to_close(ws)
    assert (code, reason) == (1013, "rate_limited")


@pytest.mark.parametrize(
    "send",
    [
        lambda ws: ws.send_text("hello"),
        lambda ws: ws.send_json({"type": "audio"}),
        lambda ws: ws.send_bytes(b""),
        lambda ws: ws.send_bytes(b"\x01\x02\x03"),  # odd length: not PCM16
    ],
)
def test_frames_that_are_not_pcm16_binary_close_1008(send):
    with live_app() as client:
        sid = mic_session(client)
        with client.websocket_connect(audio_url(sid)) as ws:
            send(ws)
            _, code, reason = drain_to_close(ws)
    assert (code, reason) == (1008, "session_unavailable")


def test_frames_reach_the_transcriber_unchanged():
    recorder = RecordingTranscriber()
    with live_app() as client:
        client.app.state.live_transcriber_factory = lambda settings, clock: recorder
        sid = mic_session(client)
        with client.websocket_connect(audio_url(sid)) as ws:
            assert client.post(f"/api/live/sessions/{sid}/start").json() == {}
            chunks = frames(tone(300))
            for chunk in chunks:
                ws.send_bytes(chunk)
            wait_for(lambda: len(recorder.audio) == len(chunks))
            assert recorder.audio == chunks and recorder.started
        wait_for(lambda: recorder.closed)


def test_stop_closes_the_audio_socket_1000():
    with live_app() as client:
        client.app.state.live_transcriber_factory = lambda settings, clock: RecordingTranscriber()
        sid = mic_session(client)
        with client.websocket_connect(audio_url(sid)) as ws:
            client.post(f"/api/live/sessions/{sid}/start")
            client.post(f"/api/live/sessions/{sid}/stop")
            _, code, reason = drain_to_close(ws)
    assert (code, reason) == (1000, "session_ended")


def test_a_microphone_session_ends_at_its_maximum_duration_and_closes_the_audio_socket(monkeypatch):
    monkeypatch.setattr("app.live.transport.MAX_DURATION_POLL_S", 0.01)
    with live_app(live_max_session_s=60) as client:
        client.app.state.live_transcriber_factory = lambda settings, clock: RecordingTranscriber()
        sid = mic_session(client)
        with (
            client.websocket_connect(audio_url(sid)) as ws,
            client.websocket_connect(f"/ws/live/{sid}?role=ir") as ir,
        ):
            client.post(f"/api/live/sessions/{sid}/start")
            client.app.state.live_clock.advance(61)
            _, code, reason = drain_to_close(ws)
            ir_frames, _, _ = drain_to_close(ir)
    assert (code, reason) == (1000, "session_ended")
    assert any(f["type"] == "session.state" and f["data"]["status"] == "ended" for f in ir_frames)


def test_the_audio_socket_only_sends_enveloped_heartbeats():
    with live_app(ws_heartbeat_s=0.05) as client:
        client.app.state.live_transcriber_factory = lambda settings, clock: RecordingTranscriber()
        sid = mic_session(client)
        with client.websocket_connect(audio_url(sid)) as ws:
            beat = ws.receive_json()
    assert beat["type"] == "heartbeat" and beat["session_id"] == sid and beat["data"] == {}
    assert_ir_frame(beat)


# --------------------------------------------------------------------------- mock transcription end to end


def speak(ws: Any, utterances: int) -> None:
    for _ in range(utterances):
        for chunk in utterance():
            ws.send_bytes(chunk)


def run_mic(utterances: int, *, turn: str | None = None, until: Any = None, **overrides: Any):
    with live_app(**overrides) as client:
        sid = mic_session(client)
        with client.websocket_connect(f"/ws/live/{sid}?role=ir") as ir:
            with client.websocket_connect(audio_url(sid)) as audio:
                client.post(f"/api/live/sessions/{sid}/start")
                if turn:
                    assert (
                        client.post(f"/api/live/sessions/{sid}/turn", json={"speaker_role": turn}).json()
                        == {}
                    )
                speak(audio, utterances)
                if until is None:
                    frames_ = recv_until(
                        ir,
                        lambda f: (
                            f["type"] == "transcript.final" and f["data"]["segment_id"] == f"S-{utterances}"
                        ),
                    )
                else:
                    frames_ = recv_until(ir, until)
            frames_ += recv_until(
                ir, lambda f: f["type"] == "session.state" and f["data"]["input"] == "unavailable"
            )
            client.post(f"/api/live/sessions/{sid}/stop")
            rest, _, _ = drain_to_close(ir)
    return sid, frames_ + rest


def test_mock_transcripts_with_no_speaker_turn_match_nothing():
    _, frames_ = run_mic(4)
    finals = of_type(frames_, "transcript.final")
    assert [f["data"]["text"] for f in finals] == [s["text"] for s in SIM_A[:4]]
    assert [f["data"]["segment_id"] for f in finals] == ["S-1", "S-2", "S-3", "S-4"]
    assert {f["data"]["speaker_role"] for f in finals} == {"unknown"}
    assert of_type(frames_, "question.detected") == []  # fail closed: no analyst turn, no question
    for frame in frames_:
        assert_ir_frame(frame)


def test_ir_speaker_button_marks_the_analyst_and_mock_transcripts_produce_the_question():
    question = lambda f: f["type"] == "candidates.updated"  # noqa: E731
    _, frames_ = run_mic(4, turn="analyst", until=question)
    detected = of_type(frames_, "question.detected")
    assert detected and SIM_A[3]["text"] in detected[-1]["data"]["text"]
    turns = of_type(frames_, "turn.updated")
    assert [t["data"]["source"] for t in turns] == ["ir_button"]
    stages = [f["data"]["stage"] for f in of_type(frames_, "latency.sample")]
    assert "asr_final_ms" in stages and "question_end_ms" in stages
    asr = next(f for f in of_type(frames_, "latency.sample") if f["data"]["stage"] == "asr_final_ms")
    assert asr["data"]["question_id"] is None and asr["data"]["value_ms"] >= 0
    for frame in frames_:
        assert_ir_frame(frame)


def test_mock_diarization_labels_speakers_and_the_analysts_question_is_detected():
    question = lambda f: f["type"] == "candidates.updated"  # noqa: E731
    _, frames_ = run_mic(4, until=question, speech_diarization_enabled=True)
    finals = of_type(frames_, "transcript.final")
    assert [(f["data"]["speaker_role"], f["data"]["speaker_id"]) for f in finals[:4]] == [
        (s["speaker_role"], s["speaker_id"]) for s in SIM_A[:4]
    ]
    assert "diarization" in {t["data"]["source"] for t in of_type(frames_, "turn.updated")}
    detected = of_type(frames_, "question.detected")
    assert detected[0]["data"]["speaker_id"] == "AN-1"
    assert detected[0]["data"]["text"] == SIM_A[3]["text"]


def test_input_state_follows_the_transcription_upstream():
    """A microphone session starts `unavailable`, is `ok` once transcription connects, and a dropped upstream
    shows `input: reconnecting` on the IR stream, then `ok` again (§7 session.state)."""
    s1, s2 = FakeSocket(), FakeSocket()
    holder: dict[str, Any] = {}

    def factory(settings: Any, clock: Any) -> Any:
        transcriber, _ = realtime(s1, s2)
        holder["t"] = transcriber
        return transcriber

    with live_app() as client:
        client.app.state.live_transcriber_factory = factory
        sid = mic_session(client)
        with client.websocket_connect(f"/ws/live/{sid}?role=ir") as ir:
            snapshot = recv_until(ir, lambda f: f["type"] == "session.state")
            assert snapshot[-1]["data"]["input"] == "unavailable"  # no audio socket yet
            with client.websocket_connect(audio_url(sid)):
                client.post(f"/api/live/sessions/{sid}/start")
                states = recv_until(ir, lambda f: f["type"] == "session.state" and f["data"]["input"] == "ok")
                assert len(s1.of_type("session.update")) == 1
                client.portal.call(s1.drop)
                states += recv_until(
                    ir, lambda f: f["type"] == "session.state" and f["data"]["input"] == "reconnecting"
                )
                states += recv_until(
                    ir, lambda f: f["type"] == "session.state" and f["data"]["input"] == "ok"
                )
            states += recv_until(
                ir, lambda f: f["type"] == "session.state" and f["data"]["input"] == "unavailable"
            )
    for frame in states:
        assert_ir_frame(frame)


def test_no_audio_or_transcript_text_reaches_the_logs(caplog):
    caplog.set_level(logging.DEBUG)
    sid, _ = run_mic(4, turn="analyst", until=lambda f: f["type"] == "candidates.updated")
    logged = "\n".join(r.getMessage() for r in caplog.records)
    app_logged = "\n".join(r.getMessage() for r in caplog.records if r.name.startswith("app"))
    assert sid not in app_logged  # the test client logs its own request URLs
    for segment in SIM_A[:4]:
        assert segment["text"][:30] not in logged
    pcm = base64.b64encode(tone(FRAME_MS)).decode()
    assert pcm[:24] not in logged


def test_audio_settings_are_validated():
    for name in ("live_audio_max_frame_bytes", "live_audio_max_frames_per_s", "live_mic_commit_silence_ms"):
        with pytest.raises(ValueError):
            make_settings(**{name: 0})
    with pytest.raises(ValueError):
        make_settings(live_mic_commit_silence_ms=700, live_mic_force_commit_ms=500)
