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


def prune(registry: dict[str, RehearsalSession]) -> None:
    cutoff = time.monotonic() - SESSION_TTL_S
    for sid in [s for s, r in registry.items() if r.created < cutoff and not r.connected]:
        del registry[sid]


class TurnRecorder:
    """Builds the stored transcript: analyst turns carry the block shown, executive turns the scorecard."""

    def __init__(self) -> None:
        self.turns: list[dict[str, Any]] = []
        self._analyst: dict[str, Any] | None = None
        self._executive: dict[str, Any] | None = None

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


def coach_line(card: dict[str, Any]) -> str:
    tips = [c["tip"] if isinstance(c, dict) else str(c) for c in card.get("coaching") or []]
    return " ".join(tips) if tips else "All required key points covered."


__all__ = ["AI_COACH_LABEL", "PROVIDERS", "RehearsalSession", "TurnRecorder", "coach_line", "provider_error"]
