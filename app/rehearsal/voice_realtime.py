"""Realtime voice adapter: Azure OpenAI gpt-realtime over the v1 WebSocket (OQ-02).

Docs: https://learn.microsoft.com/azure/foundry/openai/how-to/realtime-audio-websockets. The upstream model
speaks the analyst persona and calls `doc_search` / `grade_answer`; this adapter runs those tools in the
backend, so approved text stays in PostgreSQL and figures reach the screen only through `figures.panel`.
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

    async def send_text(self, text: str) -> None:
        self._answer.append(text)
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
        await self._send({"type": "response.create"})
        if self._cfg.bank:
            result = await asyncio.to_thread(self._tools.select, self._cfg.bank[0]["block_id"])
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
            self._remember("analyst", ev.get("transcript", ""))
            self._emit("transcript.final", {"speaker": "analyst", "text": ev.get("transcript", "")})
        elif kind == "input_audio_buffer.speech_started":
            self._emit("audio.clear")
        elif kind == "conversation.item.input_audio_transcription.completed":
            text = ev.get("transcript", "")
            self._answer.append(text)
            self._remember("executive", text)
            self._emit("transcript.final", {"speaker": "executive", "text": text})
        elif kind == "response.function_call_arguments.done":
            task = asyncio.create_task(self._call_tool(ev))
            self._tool_tasks.add(task)
            task.add_done_callback(self._tool_tasks.discard)
        elif kind == "response.created":
            self._response_active = True
            self._active_id = (ev.get("response") or {}).get("id")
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
        async with self._tool_lock:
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
                await self._reply_unless_spoken(ev["response_id"])
            else:
                await self._request_response()

    def _mark_spoken(self, ev: dict[str, Any]) -> None:
        if ev.get("response_id"):
            self._spoke.add(ev["response_id"])

    async def _reply_unless_spoken(self, response_id: str) -> None:
        """#157: the model speaks the question and then calls doc_search in the same response (a response
        holds a message and then a function call). The output is context for the next turn; asking for a reply
        made the analyst ask the question again. Reply only when that response said nothing, so the call
        never stalls; while it is still active, decide on its response.done."""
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
        if name == "doc_search":
            if not isinstance(args.get("query"), str):
                return ToolResult({"error": "invalid_arguments"})
            return self._tools.doc_search(args["query"])
        if name == "grade_answer":
            block_id = args.get("block_id")
            if not isinstance(block_id, str):
                return ToolResult({"error": "invalid_arguments"})
            if block_id not in self._tools.candidate_ids:
                return ToolResult({"error": "unknown_block"})
            if not self._answer:
                return ToolResult({"error": "no_answer"})
            transcript, self._answer = " ".join(self._answer), []
            return self._tools.grade_answer(block_id, transcript)
        return ToolResult({"error": "unknown_tool"})

    async def _shutdown(self) -> None:
        await super()._shutdown()
        for t in list(self._tool_tasks):
            t.cancel()
