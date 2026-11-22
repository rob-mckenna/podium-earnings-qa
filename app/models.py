"""Plain data types shared by adapters and the retrieval core."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Literal

Verdict = Literal["covered", "partial", "missing", "incorrect"]


@dataclass(frozen=True)
class Candidate:
    """A retrieval hit. `score` is normalised to 0..1; `text` is redacted (never internal-only text)."""

    block_id: str
    score: float
    text: str = ""
    doc_type: str = "block"
    parent_id: str | None = None


@dataclass(frozen=True)
class SearchContext:
    """Optional retrieval context: the previous question's block (its children get boosted in)."""

    context_block_id: str | None = None


@dataclass(frozen=True)
class PickResult:
    block_id: str | None
    confidence: float
    rationale: str = ""


@dataclass(frozen=True)
class SubQuestion:
    text: str
    start: int
    end: int


@dataclass(frozen=True)
class KeyPoint:
    id: str
    text: str
    required: bool = True
    figures: tuple[dict[str, Any], ...] = ()
    source: Literal["model", "reference"] = "model"
    reviewed_by: str | None = None
    reviewed_at: str | None = None


@dataclass(frozen=True)
class PointVerdict:
    key_point_id: str
    verdict: Verdict
    evidence_quote: str = ""


@dataclass(frozen=True)
class CoachTip:
    tip: str
    cites: tuple[dict[str, Any], ...] = ()
    generated: bool = True


@dataclass
class VoiceEvent:
    """Normalised event from a voice session: session.started, transcript.delta|final, audio, audio.clear,
    figures.panel, scorecard, status, error, session.closed."""

    type: str
    data: dict[str, Any] = field(default_factory=dict)


@dataclass
class VoiceConfig:
    """What a voice session needs; `tools` is a `RehearsalTools`, `bank` and `rng` drive the mock persona."""

    persona: dict[str, Any]
    instructions: str
    tools: Any
    provider: str = "realtime"
    bank: list[dict[str, Any]] = field(default_factory=list)
    rng: Any = None
    history: list[dict[str, Any]] = field(
        default_factory=list
    )  # recent {role, text, block_id} turns to re-prime
