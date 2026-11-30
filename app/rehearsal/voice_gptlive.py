"""gpt-live voice adapter (OQ-03): Azure OpenAI live sessions with client-side delegation.

Docs: https://learn.microsoft.com/azure/foundry/openai/gpt-live-reference. gpt-live does not call tools; it
delegates, and the client answers with quiet `thinking` and spoken `commentary` appends (<= 500 tokens, each
with a `delegation_id`, null for general context). The backend therefore infers turns from the transcripts
(`TurnDetector`), runs the tools itself, and never puts figures only in commentary: they go to the screen via
`figures.panel`. GPT-Live emits no turn-completed event
(https://learn.microsoft.com/azure/foundry/openai/how-to/gpt-live#read-transcripts), so an analyst turn ends
after `ANALYST_QUIET_MS` of output silence; the server then looks up the question in it (#161), and a turn
that is only feedback changes nothing. Built and tested against a fake server only; not deployed.
"""

from __future__ import annotations

import asyncio
import base64
import contextlib
import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from app.models import VoiceConfig
from app.rehearsal.tools import RehearsalTools
from app.rehearsal.upstream import UpstreamVoiceSession, _Reconnect, ws_base

DEBOUNCE_MS = 600
DELEGATION_CAP_MS = 3000
NO_DELEGATION_MS = 1200  # Backend's own choice, not from the docs
ASSISTANT_GUARD_MS = 300
ANALYST_QUIET_MS = 1000  # Backend's own choice: the analyst turn ends after this much output silence
MAX_CONTENT_CHARS = 1500  # well under the 500-token limit of an append
SAMPLE_RATE = 24000
TICK_S = 0.1


@dataclass
class TurnEnd:
    text: str
    delegation_id: str | None


class TurnDetector:
    """Infers the end of the executive's turn from input transcript deltas and delegations (all in ms)."""

    def __init__(self) -> None:
        self._reset()
        self._last_output: float | None = None

    def _reset(self) -> None:
        self._parts: list[str] = []
        self._last_input = 0.0
        self.delegation_id: str | None = None
        self._delegation_at = 0.0

    def on_input(self, text: str, now: float) -> None:
        self._parts.append(text)
        self._last_input = now

    def on_delegation(self, delegation_id: str, now: float) -> None:
        self.delegation_id = delegation_id
        self._delegation_at = now

    def on_output(self, now: float) -> None:
        self._last_output = now

    def has_text(self) -> bool:
        return bool("".join(self._parts).strip())

    def orphan_delegation(self, now: float) -> str | None:
        """A delegation without any transcript still needs an answer, so the model is not left hanging."""
        if self.delegation_id and not self.has_text() and now - self._delegation_at >= DELEGATION_CAP_MS:
            found = self.delegation_id
            self._reset()
            return found
        return None

    def poll(self, now: float) -> TurnEnd | None:
        text = "".join(self._parts).strip()
        if not text:
            return None
        if self._last_output is not None and now - self._last_output < ASSISTANT_GUARD_MS:
            return None
        if self.delegation_id:
            done = now - self._last_input >= DEBOUNCE_MS or now - self._delegation_at >= DELEGATION_CAP_MS
        else:
            done = now - self._last_input >= NO_DELEGATION_MS
        if not done:
            return None
        end = TurnEnd(text, self.delegation_id)
        self._reset()
        return end


def _clip(text: str) -> str:
    return text[:MAX_CONTENT_CHARS]


def _quality(verdicts: list[str]) -> str:
    if not verdicts:
        return "none of the key points"
    covered = sum(v == "covered" for v in verdicts)
    if covered == len(verdicts):
        return "all of the key points"
    if covered == 0:
        return "none of the key points"
    return "some of the key points"


class GptLiveVoiceSession(UpstreamVoiceSession):
    provider = "gpt-live"

    def __init__(
        self,
        settings: Any,
        config: VoiceConfig,
        *,
        clock: Callable[[], float] | None = None,
        auto_tick: bool = True,
        pad_silence: bool = True,
        pad_ms: int = 100,
        **kw: Any,
    ) -> None:
        super().__init__(settings, config, **kw)
        self._tools: RehearsalTools = config.tools
        self._clock = clock or (lambda: time.monotonic() * 1000)
        self._auto_tick = auto_tick
        self._pad_silence = pad_silence
        self._pad_ms = pad_ms
        self._detector = TurnDetector()
        self._out_text = ""
        self._last_out = 0.0
        self._awaiting: dict[str, str] | None = None
        self._last_audio = time.monotonic()
        self._tick_lock = asyncio.Lock()

    def _url(self) -> str:
        return f"{ws_base(self._settings)}/live/sessions"

    def _open_message(self) -> dict[str, Any]:
        return {
            "type": "session.start",
            "session": {
                "model": self._settings.gpt_live_deployment,
                "instructions": self._cfg.instructions,
                "delegation": {"type": "client"},
                "audio": {"output": {"voice": "marin"}},
            },
        }

    def _goodbye_message(self) -> dict[str, Any]:
        return {"type": "session.close"}

    def _background_tasks(self) -> list[Any]:
        tasks = []
        if self._auto_tick:
            tasks.append(self._tick_loop())
        if self._pad_silence:
            tasks.append(self._silence_loop())
        return tasks

    async def _after_open(self) -> None:
        if self._history:
            lines = [
                f"{'Analyst' if h['role'] == 'analyst' else 'Executive'}: {h['text']}" for h in self._history
            ]
            await self._append("thinking", None, "Earlier in this call (context only):\n" + "\n".join(lines))

    async def send_audio(self, pcm: bytes) -> None:
        self._last_audio = time.monotonic()
        await self._send({"type": "session.input_audio.append", "audio": base64.b64encode(pcm).decode()})

    async def send_text(self, text: str) -> None:
        # Live sessions take audio only; typed answers are treated as a finished transcript.
        now = self._clock()
        self._detector.on_input(text, now)
        self._detector.on_input(" ", now)

    async def _silence_loop(self) -> None:
        silence = base64.b64encode(bytes(SAMPLE_RATE * 2 * self._pad_ms // 1000)).decode()
        gap = self._pad_ms / 1000
        while True:
            await asyncio.sleep(gap / 2)
            if time.monotonic() - self._last_audio >= gap:
                self._last_audio = time.monotonic()
                with contextlib.suppress(Exception):
                    await self._send({"type": "session.input_audio.append", "audio": silence})

    async def _tick_loop(self) -> None:
        while True:
            await asyncio.sleep(TICK_S)
            with contextlib.suppress(Exception):
                await self.tick()

    async def _opening(self) -> None:
        if self._history:
            return
        opener = str(self._cfg.persona.get("opener") or "Thanks for taking my question.")
        first = self._cfg.bank[0]["question"] if self._cfg.bank else "your first question"
        await self._append("commentary", None, f'Start the call now. Say "{opener}" and then ask: {first}')

    async def _handle(self, ev: dict[str, Any]) -> None:
        kind = ev.get("type")
        now = self._clock()
        if kind == "session.started":
            self._emit_started()
            await self._opening()
        elif kind == "session.output_audio.delta":
            self._detector.on_output(now)
            self._last_out = now
            self._emit("audio", {"data": ev.get("delta", "")})
        elif kind == "session.output_transcript.delta":
            self._detector.on_output(now)
            self._last_out = now
            self._out_text += ev.get("delta", "")
        elif kind == "session.input_transcript.delta":
            self._detector.on_input(ev.get("delta", ""), now)
        elif kind == "session.delegation.created":
            self._detector.on_delegation(str((ev.get("delegation") or {}).get("id", "")), now)
        elif kind == "session.closed":
            reason = ev.get("reason") or "ended"
            if reason == "connection_lost":
                raise _Reconnect
            await self._finish(str(reason))
        elif kind == "error":
            err = ev.get("error") or {}
            self._emit("error", {"code": err.get("code") or "upstream_error"})

    async def _append(self, kind: str, delegation_id: str | None, content: str) -> None:
        await self._send(
            {"type": f"session.{kind}.append", "delegation_id": delegation_id, "content": _clip(content)}
        )

    async def tick(self) -> None:
        async with self._tick_lock:
            now = self._clock()
            if self._out_text.strip() and now - self._last_out >= ANALYST_QUIET_MS:
                text, self._out_text = self._out_text.strip(), ""
                await self._analyst_turn(text)
            end = self._detector.poll(now)
            if end is not None:
                await self._executive_turn(end)
                return
            orphan = self._detector.orphan_delegation(now)
            if orphan:
                await self._append(
                    "commentary", orphan, "No answer was heard; invite the executive to answer."
                )

    async def _analyst_turn(self, text: str) -> None:
        self._remember("analyst", text)
        self._emit("transcript.final", {"speaker": "analyst", "text": text})
        result = await asyncio.to_thread(self._tools.analyst_question, text)
        if result is None:
            return  # feedback without a question: the current question and panel stay
        for e in result.events:
            self._emit(e.type, e.data)
        if not result.output.get("abstained"):
            top = result.output
            self._awaiting = {"block_id": top["block_id"], "topic": str(top.get("topic") or "")}
            note = (
                f"The analyst asked about {top.get('topic')} ({top['block_id']}). Approved material is on "
                "screen for the executive. Do not state figures; wait for the executive's answer."
            )
        else:
            self._awaiting = None
            note = "The analyst's question did not match approved material. Do not answer it."
        await self._append("thinking", None, note)

    async def _executive_turn(self, end: TurnEnd) -> None:
        self._remember("executive", end.text)
        self._emit("transcript.final", {"speaker": "executive", "text": end.text})
        awaiting, self._awaiting = self._awaiting, None
        if awaiting is None:
            if end.delegation_id:
                await self._append("commentary", end.delegation_id, "No question is pending; carry on.")
            return
        result = await asyncio.to_thread(self._tools.grade_answer, awaiting["block_id"], end.text)
        for e in result.events:
            self._emit(e.type, e.data)
        if "score" not in result.output:
            if end.delegation_id:
                await self._append("commentary", end.delegation_id, "The answer could not be assessed.")
            return
        verdicts = [p["verdict"] for p in result.output["points"]]
        summary = f"The executive's answer covered {_quality(verdicts)} on {awaiting['topic']}."
        await self._append("thinking", end.delegation_id, f"Graded: {summary}")
        if end.delegation_id:
            await self._append(
                "commentary",
                end.delegation_id,
                f"{summary} Details and figures are on screen. React briefly, then ask the next question.",
            )
