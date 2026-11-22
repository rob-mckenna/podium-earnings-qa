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
    type: str
    data: dict[str, Any] = field(default_factory=dict)
