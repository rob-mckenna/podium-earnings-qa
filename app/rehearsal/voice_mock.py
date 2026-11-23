"""Text-driven analyst for mock mode and tests: asks bank questions and is graded by the real grader."""

from __future__ import annotations

import asyncio
import random
from collections.abc import AsyncIterator
from typing import Any

from app.models import VoiceConfig, VoiceEvent

_END = object()


def pick_next(
    persona: dict[str, Any],
    bank: list[dict[str, Any]],
    asked: set[str],
    current: dict[str, Any] | None,
    was_follow_up: bool,
    rng: random.Random,
) -> dict[str, Any] | None:
    """A follow-up from the current question's "if pressed" children, else a fresh unasked question."""
    if current and not was_follow_up and current.get("if_pressed"):
        children = [c for c in current["if_pressed"] if c["block_id"] not in asked]
        if children and rng.random() < float(persona.get("follow_up_probability", 0.0)):
            c = children[0]
            return {
                "block_id": c["block_id"],
                "question": c["trigger"],
                "section": current["section"],
                "if_pressed": [],
                "follow_up": True,
            }
    fresh = sorted((q for q in bank if q["block_id"] not in asked), key=lambda q: q["block_id"])
    if not fresh:
        return None
    return {**rng.choice(fresh), "follow_up": False}


class MockVoiceSession:
    def __init__(self, config: VoiceConfig, tools: Any) -> None:
        self._cfg = config
        self._tools = tools
        self._rng = config.rng or random.Random()
        self._q: asyncio.Queue[Any] = asyncio.Queue()
        self._asked: set[str] = set()
        self._current: dict[str, Any] | None = None
        self._first = True
        self._closed = False

    async def start(self, persona_id: str | None = None) -> None:
        self._q.put_nowait(VoiceEvent("session.started", {"provider": "mock"}))
        history = self._cfg.history
        self._asked = {h["block_id"] for h in history if h.get("role") == "analyst" and h.get("block_id")}
        last = history[-1] if history else None
        if last and last.get("role") == "analyst" and last.get("block_id"):
            current = self._find(last["block_id"])
            if current is not None:  # resumed with a question still unanswered: ask it again
                self._first = False
                self._current = current
                self._q.put_nowait(
                    VoiceEvent("transcript.final", {"speaker": "analyst", "text": last["text"]})
                )
                for e in self._tools.select(current["block_id"]).events:
                    self._q.put_nowait(e)
                return
        self._first = not history
        self._ask_next(False)

    def _find(self, block_id: str) -> dict[str, Any] | None:
        for q in self._cfg.bank:
            if q["block_id"] == block_id:
                return {**q, "follow_up": False}
            for c in q["if_pressed"]:
                if c["block_id"] == block_id:
                    return {
                        "block_id": block_id,
                        "question": c["trigger"],
                        "section": q["section"],
                        "if_pressed": [],
                        "follow_up": True,
                    }
        return None

    def _ask_next(self, was_follow_up: bool) -> None:
        nxt = pick_next(
            self._cfg.persona, self._cfg.bank, self._asked, self._current, was_follow_up, self._rng
        )
        if nxt is None:
            self._current = None
            self._q.put_nowait(VoiceEvent("session.closed", {"reason": "completed"}))
            self._q.put_nowait(_END)
            return
        self._current = nxt
        self._asked.add(nxt["block_id"])
        text = nxt["question"]
        if self._first:
            text = f"{self._cfg.persona.get('opener', 'Thanks for taking my question.')} {text}"
            self._first = False
        self._q.put_nowait(VoiceEvent("transcript.final", {"speaker": "analyst", "text": text}))
        res = self._tools.select(nxt["block_id"])
        for e in res.events:
            self._q.put_nowait(e)

    async def send_audio(self, pcm: bytes) -> None:
        return None

    async def send_text(self, text: str) -> None:
        if self._closed or not text.strip():
            return
        self._q.put_nowait(VoiceEvent("transcript.final", {"speaker": "executive", "text": text}))
        follow_up = bool(self._current and self._current.get("follow_up"))
        if self._current:
            res = self._tools.grade_answer(self._current["block_id"], text)
            for e in res.events:
                self._q.put_nowait(e)
        self._ask_next(follow_up)

    async def close(self) -> None:
        if not self._closed:
            self._closed = True
            self._q.put_nowait(_END)

    async def events(self) -> AsyncIterator[VoiceEvent]:
        while True:
            item = await self._q.get()
            if item is _END:
                return
            yield item
