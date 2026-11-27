"""Live microphone input (M6 S4; SQUAD_BOOTSTRAP.md §3.7 "Microphone mode", §7 `/ws/live/{id}/audio`).

Frames from the IR console are raw PCM16 (24 kHz, mono, little endian). They are forwarded to transcription
and dropped: never stored, never logged.

* `SilenceCommitter`: gpt-realtime-whisper has no server VAD (`turn_detection: null`), so the app finds the
  pauses itself, on the audio it forwards. It commits at each pause of at least `LIVE_MIC_COMMIT_SILENCE_MS`
  after speech, and when `LIVE_MIC_FORCE_COMMIT_MS` of audio pass without a commit. Silence alone is cleared,
  not committed.
* `RealtimeTranscriber`: the Azure OpenAI realtime transcription session on the v1 WebSocket
  (`/openai/v1/realtime?intent=transcription`, no `api-version`). It shares the rehearsal upstream plumbing
  (`app.rehearsal.upstream`): keyless bearer token, `aretry_call` connect (timeout, at most 2 retries with
  jitter, span). A dropped or closed upstream is reopened cycle after cycle, with backoff between cycles
  (1 s doubling to 30 s, each wait in [d, 2d)). The backoff resets only after a healthy upstream (one that
  answered a commit sent on it, or stayed open `RECONNECT_HEALTHY_S`), so an upstream that accepts and closes
  at once, with or without unsolicited events, is retried with growing waits, not in a tight loop. Even after
  a healthy upstream (e.g. the 60-minute expiry) a reconnect waits a jittered floor (`RECONNECT_FLOOR_S`).
  The input state goes `reconnecting`, then `unavailable`, then `ok`, and audio is dropped while the upstream
  is down.
  Planned renewal (#79): the service ends a session after at most 60 minutes (`expires_at`), so a new one is
  opened `RENEW_MARGIN_S` ahead while audio still flows to the old one (make before break). Audio moves to it
  at the start of the next commit window; the old one is closed once its outstanding results arrive, and the
  new one's finals are held until then, so no audio is lost or repeated and finals stay in commit order. The
  input stays `ok`. If renewal keeps failing the transcriber is `degraded` (logged) and the expiry takes the
  reconnect path above.
* `MockTranscriber` (`MOCK_AZURE=true`): deterministic. Each commit returns the next SIM-A line, as one
  partial then a final.
* Diarization is an interface plus a mock only (D6). `NullDiarizer` labels every segment `unknown`, so IR's
  speaker buttons decide who is speaking. `ScriptDiarizer` (mock mode with `SPEECH_DIARIZATION_ENABLED`)
  takes the speaker of the mock's script line.
* `pump`: transcriber events go into the S2 pipeline on the session's input executor. Each final becomes
  `transcript.final` plus an `asr_final_ms` sample (speech end to final transcript).

Logs carry event types, error codes and counts only: never audio, transcript text, tokens or session IDs.
"""

from __future__ import annotations

import asyncio
import base64
import contextlib
import json
import logging
import math
import random
import re
import sys
from array import array
from collections import OrderedDict, deque
from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from typing import Any, Protocol

from websockets.exceptions import ConnectionClosedError, ConnectionClosedOK

from app.adapters.azure_common import CONNECT_TIMEOUT_S
from app.live.script import load_script
from app.models import VoiceConfig, VoiceEvent
from app.rehearsal.upstream import RECONNECT_ATTEMPTS, UpstreamVoiceSession, ws_base
from app.rehearsal.voice_realtime import PCM_FORMAT
from app.resilience import aretry_call

log = logging.getLogger("app.live")

SAMPLE_RATE = PCM_FORMAT["rate"]
SAMPLE_BYTES = 2
# Mean-square level (int16) at or above which a frame counts as speech: RMS 500, about -36 dBFS. Above room
# noise on a close microphone, below normal speech.
SPEECH_MS_LEVEL = 500.0**2
RECONNECT_BASE_S = 1.0
RECONNECT_MAX_S = 30.0
RECONNECT_HEALTHY_S = 10.0
# Every reconnect waits at least this, jittered in [f, 2f), even after a healthy upstream (PR #97 B1).
RECONNECT_FLOOR_S = 0.25
# Planned renewal (#79). A realtime session lasts at most 60 minutes (`session.created` `expires_at`); a new
# one opens `RENEW_MARGIN_S` before that, and audio moves to it at the next commit window. A failed attempt
# (the shared `aretry_call`: timeout, 2 jittered retries, span) is tried again every `RENEW_RETRY_S`,
# `RENEW_ATTEMPTS` times in all, which fits in the margin; after that the transcriber is `degraded` and the
# expiry takes the reconnect path. `RENEW_MIN_AGE_S` stops a bogus `expires_at` from renewing in a loop.
SESSION_LIMIT_S = 3600.0
RENEW_MARGIN_S = 300.0
RENEW_RETRY_S = 30.0
RENEW_ATTEMPTS = 3
RENEW_MIN_AGE_S = 60.0
RENEW_POLL_S = 1.0
# How long a replaced session may take to return the results of commits sent on it before it is closed.
DRAIN_TIMEOUT_S = 15.0
TRACKED_ITEMS = 32  # commits awaiting their transcript; older ones are forgotten (their timing only)
MOCK_SCRIPT = "SIM-A"
_EPSILON_MS = 1e-6
_CODE = re.compile(r"[a-z0-9_.]{1,64}")
_END = object()


def _code(value: Any) -> str:
    """An upstream error code safe to log: a short identifier, never free text."""
    return value if isinstance(value, str) and _CODE.fullmatch(value) else "unknown"


def mean_square(pcm: bytes) -> float:
    samples = array("h")
    samples.frombytes(pcm)
    if sys.byteorder == "big":
        samples.byteswap()
    if not samples:
        return 0.0
    return math.sumprod(samples, samples) / len(samples)


@dataclass(frozen=True)
class Commit:
    kind: str  # "commit" | "clear"
    speech_start: float | None  # monotonic arrival of the first and last speech frames since the last commit
    speech_end: float | None


class SilenceCommitter:
    """Decides, frame by frame, when to commit the upstream audio buffer. Durations are audio time (from the
    sample count), so the decision does not depend on network jitter; `now` only timestamps speech."""

    def __init__(self, commit_silence_ms: float, force_commit_ms: float) -> None:
        self._commit_ms = commit_silence_ms
        self._force_ms = force_commit_ms
        self.reset()

    def reset(self) -> None:
        self._buffered_ms = 0.0
        self._silence_ms = 0.0
        self._speech_start: float | None = None
        self._speech_end: float | None = None

    @property
    def empty(self) -> bool:
        """No audio since the last commit or clear: the start of a commit window."""
        return self._buffered_ms == 0.0

    def feed(self, pcm: bytes, now: float) -> Commit | None:
        ms = (len(pcm) // SAMPLE_BYTES) * 1000 / SAMPLE_RATE
        self._buffered_ms += ms
        if mean_square(pcm) >= SPEECH_MS_LEVEL:
            if self._speech_start is None:
                self._speech_start = now
            self._speech_end = now
            self._silence_ms = 0.0
        else:
            self._silence_ms += ms
        speech = self._speech_end is not None
        paused = speech and self._silence_ms + _EPSILON_MS >= self._commit_ms
        if not paused and self._buffered_ms + _EPSILON_MS < self._force_ms:
            return None
        commit = Commit("commit" if speech else "clear", self._speech_start, self._speech_end)
        self.reset()
        return commit


class LiveTranscriber(Protocol):
    """Events: `input` {state}, `transcript.partial` {item, text, speech_start}, `transcript.final` {item,
    text, speech_start, speech_end, asr_ms}; a mock may add `script_speaker_role` / `script_speaker_id`
    hints."""

    async def start(self) -> None: ...

    async def send_audio(self, pcm: bytes) -> None: ...

    async def close(self) -> None: ...

    def events(self) -> AsyncIterator[VoiceEvent]: ...


class Diarizer(Protocol):
    def label(self, data: dict[str, Any]) -> tuple[str, str | None]:
        """(speaker_role, speaker_id) for one transcript event; `unknown` defers to IR's speaker buttons."""
        ...


class NullDiarizer:
    def label(self, data: dict[str, Any]) -> tuple[str, str | None]:
        return "unknown", None


class ScriptDiarizer:
    """Mock diarization: the speaker of the mock transcriber's script line."""

    def label(self, data: dict[str, Any]) -> tuple[str, str | None]:
        role = data.get("script_speaker_role")
        if role not in {"analyst", "executive", "operator"}:
            return "unknown", None
        return role, data.get("script_speaker_id")


def _committer(settings: Any) -> SilenceCommitter:
    return SilenceCommitter(settings.live_mic_commit_silence_ms, settings.live_mic_force_commit_ms)


@dataclass(eq=False)
class _Upstream:
    """One upstream transcription session: its socket, its reader, and the commits sent on it."""

    sock: Any
    opened_at: float
    renew_at: float
    reader: asyncio.Task[Any] | None = None
    commits: deque[Commit] = field(default_factory=lambda: deque(maxlen=TRACKED_ITEMS))
    pending: set[str] = field(default_factory=set)  # committed items awaiting their result
    answered: deque[str] = field(default_factory=lambda: deque(maxlen=TRACKED_ITEMS))
    proven: bool = False
    renew_failures: int = 0
    idle: asyncio.Event = field(default_factory=asyncio.Event)

    @property
    def outstanding(self) -> int:
        return len(self.commits) + len(self.pending)

    def settle(self) -> None:
        if not self.outstanding:
            self.idle.set()


class RealtimeTranscriber(UpstreamVoiceSession):
    provider = "live-transcribe"

    def __init__(self, settings: Any, clock: Any, **kw: Any) -> None:
        config = VoiceConfig(persona={}, instructions="", tools=None, provider=self.provider)
        super().__init__(settings, config, max_session_s=float(settings.live_max_session_s), **kw)
        self._clock = clock
        self._committer = _committer(settings)
        self._items: OrderedDict[str, Commit] = OrderedDict()
        self._partials: OrderedDict[str, str] = OrderedDict()
        self._input: str | None = None
        self._cycle = 0
        self._up: _Upstream | None = None  # the session audio goes to
        self._next: _Upstream | None = None  # a renewed session, waiting for the next commit window
        self._draining: _Upstream | None = None  # a replaced session returning its last results
        self._held: list[tuple[str, dict[str, Any]]] = []  # newer sessions' transcripts while it drains
        self._others: set[_Upstream] = set()
        self.degraded = False  # renewal gave up: the session's expiry will reconnect, with a gap

    def _url(self) -> str:
        return f"{ws_base(self._settings)}/realtime?intent=transcription"

    def _open_message(self) -> dict[str, Any]:
        return {
            "type": "session.update",
            "session": {
                "type": "transcription",
                "audio": {
                    "input": {
                        "format": dict(PCM_FORMAT),
                        "transcription": {"model": self._settings.realtime_transcribe_deployment},
                        "turn_detection": None,
                    }
                },
            },
        }

    async def _open_upstream(self, *, retries: int, purpose: str) -> _Upstream:
        """Connect (`aretry_call`: timeout, at most 2 retries with jitter, span) and configure a session."""

        async def attempt() -> Any:
            token = await asyncio.to_thread(self._token)
            return await self._connect_fn(self._url(), {"Authorization": f"Bearer {token}"})

        sock = await aretry_call(
            attempt,
            name=f"voice.{self.provider}.{purpose}",
            timeout_s=CONNECT_TIMEOUT_S + 5,
            retries=retries,
            sleep=self._sleep,
            rng=self._rng,
        )
        try:
            await sock.send(json.dumps(self._open_message()))
        except Exception:
            with contextlib.suppress(Exception):
                await sock.close()
            raise
        now = self._clock.monotonic()
        up = _Upstream(sock=sock, opened_at=now, renew_at=now + SESSION_LIMIT_S - RENEW_MARGIN_S)
        up.idle.set()
        up.reader = asyncio.create_task(self._read(up))
        self._track(up.reader)
        return up

    def _track(self, task: asyncio.Task[Any]) -> None:
        self._tasks = [t for t in self._tasks if not t.done()]
        self._tasks.append(task)

    def _set_input(self, state: str) -> None:
        if state != self._input:
            self._input = state
            self._emit("input", {"state": state})

    def _emit_transcript(self, up: _Upstream, type_: str, data: dict[str, Any]) -> None:
        """Results of a newer session wait while a replaced one still returns its last results, so the finals
        stay in commit order across a renewal."""
        if self._draining is not None and up is not self._draining:
            self._held.append((type_, data))
        else:
            self._emit(type_, data)

    def _backoff(self, cycle: int) -> float:
        """The wait before a reconnect: [d, 2d) with d = 1 s doubling to 30 s per unhealthy cycle, and the
        jittered floor [f, 2f) after a healthy upstream, so no reconnect ever happens without a wait."""
        if cycle <= 0:
            d = RECONNECT_FLOOR_S
        else:
            d = min(RECONNECT_MAX_S, RECONNECT_BASE_S * 2 ** (min(cycle, 16) - 1))
        return (self._rng or random).uniform(d, 2 * d)

    def _healthy(self) -> bool:
        """Whether the upstream that just closed earned a fresh backoff: it answered a commit sent on that
        upstream (`proven`, see `_handle`), or it stayed open `RECONNECT_HEALTHY_S`. Session events and
        unsolicited transcription events do not count: an upstream could send them and close at once
        (PR #97 B1), so the connect rate must not depend on what the upstream sends."""
        up = self._up
        if up is None:
            return False
        return up.proven or self._clock.monotonic() - up.opened_at >= RECONNECT_HEALTHY_S

    async def start(self, persona_id: str | None = None) -> None:
        """Never raises: the first connect runs in the background like a reconnect, so the audio socket stays
        up (input `unavailable`) while transcription is down."""
        # No `_deadline` task: the live session's own maximum duration ends the call. Each upstream session is
        # renewed before it expires (`_renew`); one that closes anyway is reopened by `_connect`.
        self._tasks.append(asyncio.create_task(self._run()))

    async def _connect(self, *, first: bool) -> bool:
        """`self._cycle` counts failed or unhealthy cycles since the last healthy upstream; each one waits
        [d, 2d) before the next connect (d = 1 s doubling to 30 s). Only a healthy upstream resets it, and
        even then the reconnect waits the jittered floor. Only the very first connect goes without a wait."""
        self._reconnecting = True
        if not first:
            self._cycle = 0 if self._healthy() else self._cycle + 1
            self._set_input("reconnecting")
        old, self._up, self._sock = self._up, None, None
        if old is not None:
            await self._discard(old)
        wait = not first
        try:
            while not self._closing:
                if wait:
                    await self._sleep(self._backoff(self._cycle))
                    if self._closing:
                        return False
                wait = True
                try:
                    up = await self._open_upstream(retries=RECONNECT_ATTEMPTS, purpose="connect")
                except Exception as exc:  # noqa: BLE001
                    log.warning("live transcription connect failed (%s)", type(exc).__name__)
                    self._set_input("unavailable")
                    self._cycle += 1
                    continue
                # A new upstream session has an empty buffer: what was buffered before the drop is lost.
                self._committer.reset()
                self._up, self._sock = up, up.sock
                self.degraded = False
                self._set_input("ok")
                return True
            return False
        finally:
            self._reconnecting = False

    async def _discard(self, up: _Upstream) -> None:
        """Forget a session that dropped: its uncommitted audio and unanswered commits are lost."""
        for item in up.pending:
            self._items.pop(item, None)
            self._partials.pop(item, None)
        up.commits.clear()
        up.pending.clear()
        up.settle()
        with contextlib.suppress(Exception):
            await up.sock.close()

    async def _run(self) -> None:
        """Supervises the current upstream: reconnects when it drops, and renews it before it expires."""
        if not await self._connect(first=True):
            return
        while not self._closing:
            up = self._up
            nxt = self._next
            if nxt is not None and nxt.reader is not None and nxt.reader.done():
                self._next = None  # the renewed session dropped before taking over: renew again
                await self._discard(nxt)
                up.renew_failures += 1
                self._renewal_failed(up)
            if up.reader is not None and up.reader.done():
                if self._next is not None:
                    await self._discard(up)
                    self._switch()  # the old session ended (expiry) with a new one ready: no gap
                    continue
                if not await self._connect(first=False):
                    return
                continue
            if self._next is None and not self.degraded and self._clock.monotonic() >= up.renew_at:
                await self._renew(up)
                continue
            await asyncio.wait({up.reader}, timeout=RENEW_POLL_S)

    async def _renew(self, up: _Upstream) -> None:
        """Make before break: open the next session while audio still flows to the current one."""
        try:
            nxt = await self._open_upstream(retries=RECONNECT_ATTEMPTS, purpose="renew")
        except Exception as exc:  # noqa: BLE001
            log.warning("live transcription renewal failed (%s)", type(exc).__name__)
            up.renew_failures += 1
            self._renewal_failed(up)
            return
        if self._closing or up is not self._up:
            await self._discard(nxt)
            return
        self._next = nxt
        self._others.add(nxt)

    def _renewal_failed(self, up: _Upstream) -> None:
        if up.renew_failures >= RENEW_ATTEMPTS:
            self.degraded = True
            log.warning("live transcription renewal gave up after %d attempts", up.renew_failures)
        else:
            up.renew_at = self._clock.monotonic() + RENEW_RETRY_S

    def _switch(self) -> None:
        """At a commit-window boundary: audio goes to the renewed session; the old one drains, then closes."""
        old, nxt = self._up, self._next
        self._next = None
        self._others.discard(nxt)
        self._up, self._sock = nxt, nxt.sock
        self._committer.reset()
        if old is not None:
            self._others.add(old)
            self._draining = old
            self._track(asyncio.create_task(self._drain(old)))
        log.info("live transcription session renewed")

    async def _drain(self, old: _Upstream) -> None:
        try:
            if old.outstanding and old.reader is not None and not old.reader.done():
                with contextlib.suppress(TimeoutError):
                    await asyncio.wait_for(old.idle.wait(), DRAIN_TIMEOUT_S)
            if old.outstanding:
                log.warning("live transcription renewal: %d results not received", old.outstanding)
            with contextlib.suppress(Exception):
                await old.sock.close()
        finally:
            self._others.discard(old)
            if self._draining is old:
                self._draining = None
                held, self._held = self._held, []
                for type_, data in held:
                    self._emit(type_, data)

    async def _read(self, up: _Upstream) -> None:
        try:
            while not self._done:
                try:
                    raw = await up.sock.recv()
                except (ConnectionClosedOK, ConnectionClosedError):
                    # A live call outlasts any one upstream session: `_run` reconnects or hands over.
                    return
                try:
                    event = json.loads(raw)
                except (TypeError, ValueError):
                    continue
                if isinstance(event, dict):
                    try:
                        await self._handle(event, up)
                    except Exception as exc:  # noqa: BLE001 - one bad event must not end the input
                        log.warning("live transcription event failed (%s)", type(exc).__name__)
        finally:
            up.idle.set()

    async def _shutdown(self) -> None:
        self._closing = True
        for up in list(self._others):
            with contextlib.suppress(Exception):
                await up.sock.close()
        await super()._shutdown()

    async def send_audio(self, pcm: bytes) -> None:
        if self._done or self._closing or self._reconnecting or self._up is None:
            return
        if self._next is not None and self._committer.empty:
            self._switch()
        up = self._up
        commit = self._committer.feed(pcm, self._clock.monotonic())
        try:
            await self._send({"type": "input_audio_buffer.append", "audio": base64.b64encode(pcm).decode()})
            if commit is None:
                return
            if commit.kind == "commit":
                up.commits.append(commit)
                up.idle.clear()
                await self._send({"type": "input_audio_buffer.commit"})
            else:
                await self._send({"type": "input_audio_buffer.clear"})
        except (ConnectionClosedOK, ConnectionClosedError):
            return  # the supervisor sees the drop and reconnects; this audio is lost

    @staticmethod
    def _bounded(store: OrderedDict[str, Any], key: str, value: Any) -> None:
        store[key] = value
        store.move_to_end(key)
        while len(store) > TRACKED_ITEMS:
            store.popitem(last=False)

    def _expires(self, up: _Upstream, session: Any) -> None:
        """`session.expires_at` (Unix seconds) moves the renewal earlier, never later than the 60-minute limit
        and never sooner than `RENEW_MIN_AGE_S` after the open."""
        expires_at = session.get("expires_at") if isinstance(session, dict) else None
        if isinstance(expires_at, bool) or not isinstance(expires_at, (int, float)):
            return
        now = self._clock.monotonic()
        remaining = float(expires_at) - self._clock.now().timestamp()
        renew_at = min(now + remaining, up.opened_at + SESSION_LIMIT_S) - RENEW_MARGIN_S
        up.renew_at = max(renew_at, up.opened_at + RENEW_MIN_AGE_S)

    async def _handle(self, ev: dict[str, Any], up: _Upstream | None = None) -> None:
        up = up or self._up
        kind = ev.get("type")
        item = ev.get("item_id")
        if kind in {"session.created", "session.updated"}:
            self._expires(up, ev.get("session"))
        elif kind == "input_audio_buffer.committed":
            if up.commits and isinstance(item, str):
                # Answers a commit sent on this upstream (each upstream has its own commits): it works.
                commit = up.commits.popleft()
                if item not in up.answered:
                    self._bounded(self._items, item, commit)
                    up.pending.add(item)
                up.proven = True
                up.settle()
        elif kind == "conversation.item.input_audio_transcription.delta":
            if not isinstance(item, str):
                return
            text = self._partials.get(item, "") + str(ev.get("delta") or "")
            self._bounded(self._partials, item, text)
            commit = self._items.get(item)
            start = commit.speech_start if commit else self._clock.monotonic()
            self._emit_transcript(
                up, "transcript.partial", {"item": item, "text": text, "speech_start": start}
            )
        elif kind == "conversation.item.input_audio_transcription.completed":
            if not isinstance(item, str):
                return
            self._partials.pop(item, None)
            commit = self._items.pop(item, None)
            self._answer(up, item)
            if commit is not None:
                up.proven = True
            text = str(ev.get("transcript") or "")
            if not text.strip():
                return
            now = self._clock.monotonic()
            end = commit.speech_end if commit and commit.speech_end is not None else now
            start = commit.speech_start if commit and commit.speech_start is not None else end
            self._emit_transcript(
                up,
                "transcript.final",
                {
                    "item": item,
                    "text": text,
                    "speech_start": start,
                    "speech_end": end,
                    "asr_ms": max(0.0, (now - end) * 1000),
                },
            )
        elif kind == "conversation.item.input_audio_transcription.failed":
            if isinstance(item, str):
                self._partials.pop(item, None)
                self._items.pop(item, None)
                self._answer(up, item)
            log.warning("live transcription failed (%s)", _code((ev.get("error") or {}).get("code")))
        elif kind == "error":
            log.warning("live transcription upstream error (%s)", _code((ev.get("error") or {}).get("code")))

    @staticmethod
    def _answer(up: _Upstream, item: str) -> None:
        """A result (or failure) for an item; one that beats its `committed` is remembered in `answered`."""
        if item in up.pending:
            up.pending.discard(item)
        else:
            up.answered.append(item)
        up.settle()


class MockTranscriber:
    """`MOCK_AZURE=true`: the same commits as Azure, and each commit transcribes as the next SIM-A line."""

    def __init__(self, settings: Any, clock: Any, script_id: str = MOCK_SCRIPT) -> None:
        self._clock = clock
        self._committer = _committer(settings)
        self._lines = load_script(settings.data_path, script_id)["segments"]
        self._next = 0
        self._q: asyncio.Queue[Any] = asyncio.Queue()
        self._done = False

    def _emit(self, type_: str, data: dict[str, Any]) -> None:
        if not self._done:
            self._q.put_nowait(VoiceEvent(type_, data))

    async def start(self) -> None:
        self._emit("input", {"state": "ok"})

    async def send_audio(self, pcm: bytes) -> None:
        if self._done:
            return
        now = self._clock.monotonic()
        commit = self._committer.feed(pcm, now)
        if commit is None or commit.kind != "commit" or self._next >= len(self._lines):
            return
        line = self._lines[self._next]
        self._next += 1
        item = f"mock_{self._next}"
        words = line["text"].split()
        self._emit(
            "transcript.partial",
            {
                "item": item,
                "text": " ".join(words[: max(1, len(words) // 2)]),
                "speech_start": commit.speech_start,
            },
        )
        self._emit(
            "transcript.final",
            {
                "item": item,
                "text": line["text"],
                "speech_start": commit.speech_start,
                "speech_end": commit.speech_end,
                "asr_ms": max(0.0, (now - commit.speech_end) * 1000),
                "script_speaker_role": line["speaker_role"],
                "script_speaker_id": line["speaker_id"],
            },
        )

    async def close(self) -> None:
        if not self._done:
            self._done = True
            self._q.put_nowait(_END)

    async def events(self) -> AsyncIterator[VoiceEvent]:
        while True:
            item = await self._q.get()
            if item is _END:
                return
            yield item


def make_transcriber(app: Any, settings: Any, clock: Any) -> LiveTranscriber:
    factory = getattr(app.state, "live_transcriber_factory", None)
    if factory is not None:
        return factory(settings, clock)
    if settings.mock_azure:
        return MockTranscriber(settings, clock)
    return RealtimeTranscriber(settings, clock)


def make_diarizer(settings: Any) -> Diarizer:
    """D6: no live diarization service yet; the mock labels speakers only in mock mode when enabled."""
    if settings.mock_azure and settings.speech_diarization_enabled:
        return ScriptDiarizer()
    return NullDiarizer()


# ---------------------------------------------------------------------- into the pipeline


def _partial(session: Any, segment_id: str, role: str, speaker: str | None, data: dict[str, Any]) -> None:
    session.transcript_partial(
        segment_id, role, speaker, data["text"], session.offset_s(data["speech_start"])
    )


def _final(session: Any, segment_id: str, role: str, speaker: str | None, data: dict[str, Any]) -> None:
    t_start = session.offset_s(data["speech_start"])
    t_end = max(t_start, session.offset_s(data["speech_end"]))
    session.transcript_final(segment_id, role, speaker, data["text"], t_start, t_end, [])
    session.asr_latency(data["asr_ms"])


async def pump(handle: Any, transcriber: LiveTranscriber, diarizer: Diarizer) -> None:
    """Transcriber events into the session, on its input executor (never on the event loop)."""
    session = handle.session
    segments: OrderedDict[str, str] = OrderedDict()
    async for ev in transcriber.events():
        if ev.type == "input":
            await handle.call_input(session.set_input, ev.data["state"])  # in order with `input_lost`
            continue
        if ev.type not in {"transcript.partial", "transcript.final"}:
            continue
        item = ev.data["item"]
        segment_id = segments.get(item)
        if segment_id is None:
            segment_id = handle.next_segment_id()
            RealtimeTranscriber._bounded(segments, item, segment_id)
        role, speaker = diarizer.label(ev.data)
        if ev.type == "transcript.partial":
            await handle.call_input(_partial, session, segment_id, role, speaker, ev.data)
        else:
            segments.pop(item, None)
            await handle.call_input(_final, session, segment_id, role, speaker, ev.data)
            handle.wake()
