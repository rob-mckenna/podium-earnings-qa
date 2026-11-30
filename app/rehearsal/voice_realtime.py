"""Realtime voice adapter: Azure OpenAI gpt-realtime over the v1 WebSocket (OQ-02).

Docs: https://learn.microsoft.com/azure/foundry/openai/how-to/realtime-audio-websockets. The upstream model
speaks the analyst persona and calls `grade_answer`; this adapter runs it in the backend, so approved text
stays in PostgreSQL and figures reach the screen only through `figures.panel`.

#161 (option B): the server owns the panel. On each `response.output_audio_transcript.done` (the final
transcript of the analyst's audio, also sent when a response is interrupted:
https://learn.microsoft.com/azure/foundry/reference/voice-agent-realtime-server-events) it looks the question
up itself; feedback without a question changes nothing. Panel updates, answer bookkeeping and tool calls run
one at a time in arrival order under `_tool_lock`, so a late lookup for question N never lands after N+1's
panel, and an answer is graded against the block of the question it answered (#162).
"""

from __future__ import annotations

import asyncio
import base64
import json
from typing import Any

from app.models import VoiceConfig
from app.rehearsal.tools import TOOL_SPECS, RehearsalTools, ToolResult
from app.rehearsal.upstream import UpstreamVoiceSession, encode_model, ws_base

PCM_FORMAT = {"type": "audio/pcm", "rate": 24000}


class RealtimeVoiceSession(UpstreamVoiceSession):
    provider = "realtime"
    clear_audio_on_drop = True

    def __init__(self, settings: Any, config: VoiceConfig, **kw: Any) -> None:
        super().__init__(settings, config, **kw)
        self._tools: RehearsalTools = config.tools
        self._tool_lock = asyncio.Lock()
        self._tool_tasks: set[asyncio.Task[Any]] = set()
        self._answer: list[str] = []
        self._response_active = False
        self._response_pending = False  # at most one queued response.create (requests coalesce)
        self._active_id: str | None = None
        self._spoke: set[str] = set()  # responses that produced analyst audio
        self._reply_if_silent: set[str] = set()  # active responses with a doc_search output to settle
        self._answer_block: str | None = None  # the block the executive's pending answer belongs to
        self._question_seq = 0  # analyst questions looked up so far (read and written under _tool_lock)
        self._snap_seq: int | None = None  # the question `_answer_block` was taken for; None after grading
        self._opening_pending = False
        self._opening_id: str | None = None

    def _url(self) -> str:
        return f"{ws_base(self._settings)}/realtime?model={encode_model(self._settings.voice_deployment)}"

    def _open_message(self) -> dict[str, Any]:
        return {
            "type": "session.update",
            "session": {
                "type": "realtime",
                "instructions": self._cfg.instructions,
                "output_modalities": ["audio"],
                "audio": {
                    "input": {
                        "format": PCM_FORMAT,
                        "turn_detection": {"type": "server_vad"},
                        "transcription": {"model": self._settings.realtime_transcribe_deployment},
                    },
                    "output": {"format": PCM_FORMAT, "voice": "marin"},
                },
                "tools": TOOL_SPECS,
            },
        }

    async def _after_open(self) -> None:
        self._response_active = self._response_pending = False  # a new upstream session starts idle
        self._active_id = None
        self._opening_pending = False
        self._reply_if_silent.clear()
        for h in self._history:
            analyst = h["role"] == "analyst"
            await self._send(
                {
                    "type": "conversation.item.create",
                    "item": {
                        "type": "message",
                        "role": "assistant" if analyst else "user",
                        "content": [{"type": "output_text" if analyst else "input_text", "text": h["text"]}],
                    },
                }
            )

    async def send_audio(self, pcm: bytes) -> None:
        await self._send({"type": "input_audio_buffer.append", "audio": base64.b64encode(pcm).decode()})

    async def _request_response(self) -> None:
        """Only one response can write to the conversation at a time: while one is active, queue a single
        response.create and send it on response.done, so the answer is still graded."""
        if self._response_active:
            self._response_pending = True
        else:
            await self._send({"type": "response.create"})

    def _ordered(self, step: Any) -> None:
        """Run `step()` after everything queued before it (asyncio.Lock wakes waiters in FIFO order)."""

        async def run() -> None:
            async with self._tool_lock:
                await step()

        task = asyncio.create_task(run())
        self._tool_tasks.add(task)
        task.add_done_callback(self._tool_tasks.discard)

    def _turn_started(self) -> None:
        """#162/#165 B2: the executive's turn starts when server VAD commits their speech
        (`input_audio_buffer.committed`, sent before the model responds to it) or when they type. The answer
        belongs to the question current at that point, once every earlier lookup has finished. The
        transcript can come later: input transcription "runs asynchronously with response creation, so this
        event can come before or after the response events"
        (https://learn.microsoft.com/azure/foundry-classic/openai/realtime-audio-reference-ga#server-events).
        Speech before a new question is asked (e.g. "Thanks." after a grade) is re-anchored by the next
        speech after that question."""

        async def snapshot() -> None:
            if self._snap_seq != self._question_seq:
                self._answer_block = self._tools.current_block
                self._snap_seq = self._question_seq

        self._ordered(snapshot)

    def _executive_said(self, text: str) -> None:
        if text.strip():
            self._answer.append(text)

    def _analyst_said(self, response_id: Any, text: str) -> None:
        """#161: one panel per analyst question, from the server's own lookup. The opening question was shown
        by block ID; its transcript shows that block again and never triggers a lookup (#164)."""
        if response_id and response_id == self._opening_id and self._cfg.bank:
            self._ordered(self._opening_panel)
            return

        async def lookup() -> None:
            # Every question gets its panel, in question order (FIFO), so question N's panel can never land
            # after question N+1's, and a follow-up is resolved against the question before it. Feedback
            # (judged against the block current at this point) returns None and changes nothing.
            result = await asyncio.to_thread(self._tools.analyst_question, text)
            if result is None:
                return
            self._question_seq += 1
            for e in result.events:
                self._emit(e.type, e.data)

        self._ordered(lookup)

    async def send_text(self, text: str) -> None:
        if text.strip():
            self._turn_started()
        self._executive_said(text)
        self._remember("executive", text)
        self._emit("transcript.final", {"speaker": "executive", "text": text})
        await self._send(
            {
                "type": "conversation.item.create",
                "item": {
                    "type": "message",
                    "role": "user",
                    "content": [{"type": "input_text", "text": text}],
                },
            }
        )
        await self._request_response()

    def _opening(self) -> str | None:
        """The fresh-call prompt: the persona's opener, then the first focus question."""
        if self._history:
            return None
        opener = str(self._cfg.persona.get("opener") or "Thanks for taking my question.")
        first = self._cfg.bank[0]["question"] if self._cfg.bank else None
        return (
            f'Say "{opener}" and then ask: "{first}"'
            if first
            else f'Say "{opener}" and then ask your first question.'
        )

    async def _open_call(self, directive: str) -> None:
        """Start the call without response.instructions, which would replace the session rules for that
        response: add the directive as a system item, then a plain response.create. The server also shows the
        first question's approved panel itself (as the mock persona does)."""
        await self._send(
            {
                "type": "conversation.item.create",
                "item": {
                    "type": "message",
                    "role": "system",
                    "content": [{"type": "input_text", "text": directive}],
                },
            }
        )
        self._opening_pending = True
        await self._send({"type": "response.create"})
        if self._cfg.bank:
            self._ordered(self._opening_panel)

    async def _opening_panel(self) -> None:
        """The opening question's approved panel, by the bank's block ID (no lookup)."""
        result = await asyncio.to_thread(self._tools.select, self._cfg.bank[0]["block_id"])
        self._question_seq += 1
        for e in result.events:
            self._emit(e.type, e.data)

    async def _handle(self, ev: dict[str, Any]) -> None:
        kind = ev.get("type")
        if kind == "session.updated":
            self._emit_started()
            opening = self._opening()
            if opening:
                await self._open_call(opening)
        elif kind == "response.output_audio.delta":
            self._mark_spoken(ev)
            self._emit("audio", {"data": ev.get("delta", "")})
        elif kind == "response.output_audio_transcript.delta":
            self._mark_spoken(ev)
            self._emit("transcript.delta", {"speaker": "analyst", "text": ev.get("delta", "")})
        elif kind == "response.output_audio_transcript.done":
            text = ev.get("transcript", "")
            self._remember("analyst", text)
            self._emit("transcript.final", {"speaker": "analyst", "text": text})
            if text.strip():
                self._analyst_said(ev.get("response_id"), text)
        elif kind == "input_audio_buffer.speech_started":
            self._emit("audio.clear")
        elif kind == "input_audio_buffer.committed":
            self._turn_started()
        elif kind == "conversation.item.input_audio_transcription.completed":
            text = ev.get("transcript", "")
            self._executive_said(text)
            self._remember("executive", text)
            self._emit("transcript.final", {"speaker": "executive", "text": text})
        elif kind == "response.function_call_arguments.done":
            self._ordered(lambda: self._call_tool(ev))
        elif kind == "response.created":
            self._response_active = True
            self._active_id = (ev.get("response") or {}).get("id")
            if self._opening_pending:
                self._opening_pending = False
                self._opening_id = self._active_id
        elif kind == "response.done":
            self._response_active = False
            done_id = (ev.get("response") or {}).get("id")
            if done_id in self._reply_if_silent:
                self._reply_if_silent.discard(done_id)
                if done_id not in self._spoke:
                    self._response_pending = True
            if self._response_pending:
                self._response_pending = False
                await self._send({"type": "response.create"})
        elif kind == "error":
            err = ev.get("error") or {}
            if err.get("code") == "conversation_already_has_active_response":
                self._response_pending = True  # retried on response.done; not an error for the browser
                return
            self._emit("error", {"code": err.get("code") or "upstream_error"})

    async def _call_tool(self, ev: dict[str, Any]) -> None:
        """Runs under `_tool_lock` (via `_ordered`), after every panel update queued before the call."""
        result = await asyncio.to_thread(self._run_tool, ev.get("name"), ev.get("arguments"))
        for e in result.events:
            self._emit(e.type, e.data)
        await self._send(
            {
                "type": "conversation.item.create",
                "item": {
                    "type": "function_call_output",
                    "call_id": ev.get("call_id"),
                    "output": json.dumps(result.output),
                },
            }
        )
        if ev.get("name") == "doc_search" and ev.get("response_id"):
            await self._reply_unless_spoken(ev["response_id"])  # #159 safety net for a stray call
        else:
            await self._request_response()

    def _mark_spoken(self, ev: dict[str, Any]) -> None:
        if ev.get("response_id"):
            self._spoke.add(ev["response_id"])

    async def _reply_unless_spoken(self, response_id: str) -> None:
        """#157: the model spoke the question and then called doc_search in the same response (a response
        holds a message and then a function call); asking for a reply made the analyst ask the question again.
        doc_search is no longer offered (#161), but a stray call is still answered (with an error) under this
        rule: reply only when that response said nothing, so the call never stalls; while it is still active,
        decide on its response.done."""
        if self._response_active and response_id == self._active_id:
            self._reply_if_silent.add(response_id)
        elif response_id not in self._spoke:
            await self._request_response()

    def _run_tool(self, name: Any, raw_args: Any) -> ToolResult:
        try:
            args = json.loads(raw_args or "{}")
        except (TypeError, ValueError):
            return ToolResult({"error": "invalid_arguments"})
        if not isinstance(args, dict):
            return ToolResult({"error": "invalid_arguments"})
        if name == "grade_answer":
            # #162: the model's block_id is ignored; the answer is graded against the block of the question it
            # answered. None (that question abstained) is declined by the grader guard (unknown_block).
            if not self._answer:
                return ToolResult({"error": "no_answer"})
            transcript, self._answer = " ".join(self._answer), []
            block_id, self._answer_block = self._answer_block, None
            self._snap_seq = None  # runs under _tool_lock: the next speech starts a new answer
            return self._tools.grade_answer(block_id, transcript)  # type: ignore[arg-type]
        return ToolResult({"error": "unknown_tool"})

    async def _shutdown(self) -> None:
        await super()._shutdown()
        for t in list(self._tool_tasks):
            t.cancel()
