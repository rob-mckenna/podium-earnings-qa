"""Rehearsal session registry, provider availability and the transcript recorder."""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

from app.config import Settings
from app.rehearsal.prompts import AI_COACH_LABEL

PROVIDERS = ("realtime", "gpt-live")
SESSION_TTL_S = 3600.0


def provider_error(settings: Settings, provider: str) -> str | None:
    """Why `provider` cannot be used (None = available). There is never a silent fallback."""
    if provider not in PROVIDERS:
        return f"unknown voice provider '{provider}'; use one of: {', '.join(PROVIDERS)}"
    if provider == "gpt-live" and not settings.gpt_live_deployment:
        return "voice provider 'gpt-live' is not deployed (GPT_LIVE_DEPLOYMENT is not set)"
    if settings.mock_azure:
        return None
    if not settings.azure_openai_endpoint:
        return f"voice provider '{provider}' is unavailable: AZURE_OPENAI_ENDPOINT is not set"
    if provider == "realtime":
        if not settings.voice_deployment:
            return "voice provider 'realtime' is unavailable: VOICE_DEPLOYMENT is not set"
        if not settings.realtime_transcribe_deployment:
            return "voice provider 'realtime' is unavailable: REALTIME_TRANSCRIBE_DEPLOYMENT is not set"
    return None


def now_iso() -> str:
    return datetime.now(UTC).isoformat()


@dataclass
class RehearsalSession:
    id: str
    user_oid: str
    persona: dict[str, Any]
    provider: str
    sections: list[str]
    created: float = field(default_factory=time.monotonic)
    connected: bool = False
    recorder: TurnRecorder = field(default_factory=lambda: TurnRecorder())
    tools: Any = None
    started: float | None = None  # first connection; the 30-minute cap counts from here, across resumes
    detached_at: float | None = None  # set while the browser is away and the session can be resumed
    ended: bool = False

    def resumable(self, grace_s: float) -> bool:
        return not self.ended and (self.detached_at is None or time.monotonic() - self.detached_at < grace_s)

    def remaining_s(self, max_s: float) -> float:
        return max_s if self.started is None else max_s - (time.monotonic() - self.started)


def expired(registry: dict[str, RehearsalSession], grace_s: float) -> list[RehearsalSession]:
    """Remove and return sessions nobody can resume any more (never attached, or detached past the grace)."""
    now = time.monotonic()
    out = []
    for sid, r in list(registry.items()):
        if r.connected:
            continue
        stale = (
            now - r.detached_at >= grace_s if r.detached_at is not None else now - r.created >= SESSION_TTL_S
        )
        if stale:
            out.append(registry.pop(sid))
    return out


class TurnRecorder:
    """Builds the stored transcript: analyst turns carry the block shown, executive turns the scorecard."""

    def __init__(self) -> None:
        self.turns: list[dict[str, Any]] = []
        self._analyst: dict[str, Any] | None = None
        self._executive: dict[str, Any] | None = None
        self._taken = 0

    def _add(
        self, role: str, text: str, block_id: str | None = None, scorecard: Any = None
    ) -> dict[str, Any]:
        turn = {
            "idx": len(self.turns),
            "role": role,
            "text": text,
            "block_id": block_id,
            "scorecard": scorecard,
            "ts": now_iso(),
        }
        self.turns.append(turn)
        return turn

    def _flush_analyst(self) -> None:
        if self._analyst is not None:
            self._add("analyst", self._analyst["text"], self._analyst.get("block_id"))
            self._analyst = None

    def _flush_executive(self) -> None:
        if self._executive is not None:
            self._add("executive", self._executive["text"], self._executive.get("block_id"))
            self._executive = None

    def transcript(self, speaker: str, text: str) -> None:
        if speaker == "analyst":
            self._flush_analyst()
            self._flush_executive()
            self._analyst = {"text": text}
        elif speaker == "executive":
            self._flush_analyst()
            self._flush_executive()
            self._executive = {"text": text}
        else:
            self._add(speaker, text)

    def panel(self, block_id: str) -> None:
        if self._analyst is not None and "block_id" not in self._analyst:
            self._analyst["block_id"] = block_id
        self._flush_analyst()

    def scorecard(self, card: dict[str, Any], coach_text: str) -> None:
        self._flush_analyst()
        block_id = card.get("block_id")
        text = self._executive["text"] if self._executive else ""
        self._executive = None
        self._add("executive", text, block_id, card)
        self._add("coach", coach_text, block_id)

    def finish(self) -> list[dict[str, Any]]:
        self._flush_analyst()
        self._flush_executive()
        return self.turns

    def take(self) -> list[dict[str, Any]]:
        """Turns completed since the last call, for incremental persistence."""
        new = self.turns[self._taken :]
        self._taken = len(self.turns)
        return new

    def history(self, limit: int = 10) -> list[dict[str, Any]]:
        spoken = [t for t in self.turns if t["role"] in ("analyst", "executive") and t["text"]]
        return [{"role": t["role"], "text": t["text"], "block_id": t["block_id"]} for t in spoken[-limit:]]


def coach_line(card: dict[str, Any]) -> str:
    tips = [c["tip"] if isinstance(c, dict) else str(c) for c in card.get("coaching") or []]
    if tips:
        return " ".join(tips)
    # No tips can also mean the coaching figure guard dropped them all (#34): never claim full coverage then.
    required = [p for p in card.get("points") or [] if p.get("required", True)]
    if all(p.get("verdict") == "covered" for p in required):
        return "All required key points covered."
    return "Some key points need work. Review the approved answer for this question."


__all__ = ["AI_COACH_LABEL", "PROVIDERS", "RehearsalSession", "TurnRecorder", "coach_line", "provider_error"]
