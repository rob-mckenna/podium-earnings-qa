"""Mock store (in-memory), mock transcription and the mock fake-voice session."""

from __future__ import annotations

import asyncio
import copy
import threading
from collections.abc import AsyncIterator, Mapping, Sequence
from typing import Any

from app.models import VoiceEvent

_CLOSED = object()


class InMemoryStore:
    """Approved blocks keyed by ID. Internal-only text is kept apart and returned only on request."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._blocks: dict[str, dict[str, Any]] = {}
        self._internal: dict[str, list[str]] = {}
        self.match_log: list[dict[str, Any]] = []

    def put_blocks(
        self, blocks: Sequence[Mapping[str, Any]], internal: Mapping[str, Sequence[str]] | None = None
    ) -> None:
        with self._lock:
            for b in blocks:
                self._blocks[b["id"]] = copy.deepcopy(dict(b))
            for block_id, texts in (internal or {}).items():
                self._internal[block_id] = list(texts)

    def get_block(self, block_id: str, include_internal: bool = False) -> dict[str, Any] | None:
        with self._lock:
            block = self._blocks.get(block_id)
            if block is None:
                return None
            out = copy.deepcopy(block)
            if include_internal:
                out["internal_notes"] = list(self._internal.get(block_id, []))
            return out

    def list_blocks(
        self, section: str | None = None, executive_id: str | None = None, kind: str | None = None
    ) -> list[dict[str, Any]]:
        with self._lock:
            return [
                copy.deepcopy(b)
                for b in self._blocks.values()
                if (section is None or b.get("section") == section)
                and (executive_id is None or b.get("executive_id") == executive_id)
                and (kind is None or b.get("kind") == kind)
            ]

    def log_match(self, record: Mapping[str, Any]) -> None:
        with self._lock:
            self.match_log.append(dict(record))


class MockTranscriber:
    """Typed/script text in, text out: returns `hint_text`, else decodes the clip bytes as UTF-8 text."""

    def transcribe(self, audio: bytes, content_type: str, hint_text: str | None = None) -> str:
        if hint_text is not None:
            return hint_text
        return audio.decode("utf-8", errors="ignore").strip()


class MockVoiceSession:
    """Text-driven stand-in for a voice model (M5 adds the persona/coach behaviour). Audio is discarded."""

    def __init__(self) -> None:
        self._queue: asyncio.Queue[Any] = asyncio.Queue()
        self._persona_id: str | None = None

    async def start(self, persona_id: str) -> None:
        self._persona_id = persona_id
        await self._queue.put(VoiceEvent("session.started", {"persona_id": persona_id}))

    async def send_audio(self, pcm16_24khz_mono: bytes) -> None:
        return None

    async def send_text(self, text: str) -> None:
        await self._queue.put(VoiceEvent("transcript.final", {"speaker": "executive", "text": text}))

    async def events(self) -> AsyncIterator[VoiceEvent]:
        while True:
            item = await self._queue.get()
            if item is _CLOSED:
                return
            yield item

    async def close(self) -> None:
        await self._queue.put(_CLOSED)


class MockVoiceProvider:
    def open_session(self) -> MockVoiceSession:
        return MockVoiceSession()
