"""Schema validation for model JSON (picker, splitter). Invalid output is treated as no answer.

The Azure chat adapters (Phase 2) must run their raw model output through these functions; the core also
re-checks the result, so an ID outside the candidate set can never become an answer.
"""

from __future__ import annotations

import json
from collections.abc import Collection
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from app.models import PickResult, SubQuestion

MAX_PARTS = 6
# The abstain reason when the picker call itself failed (error, timeout, throttle), not a model abstain.
PICK_CALL_FAILED = "picker call failed"

PICK_JSON_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "block_id": {"type": ["string", "null"]},
        "confidence": {"type": "number", "minimum": 0, "maximum": 1},
        "rationale": {"type": "string"},
    },
    "required": ["block_id", "confidence", "rationale"],
    "additionalProperties": False,
}

SPLIT_JSON_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "parts": {
            "type": "array",
            "maxItems": MAX_PARTS,
            "items": {
                "type": "object",
                "properties": {
                    "text": {"type": "string"},
                    "start": {"type": "integer", "minimum": 0},
                    "end": {"type": "integer", "minimum": 1},
                },
                "required": ["text", "start", "end"],
                "additionalProperties": False,
            },
        }
    },
    "required": ["parts"],
    "additionalProperties": False,
}


class _Pick(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    block_id: str | None
    confidence: float = Field(ge=0.0, le=1.0)
    rationale: str = ""


class _Part(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    text: str
    start: int = Field(ge=0)
    end: int = Field(ge=1)


class _Split(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    parts: list[_Part] = Field(max_length=MAX_PARTS)


def _load(raw: Any) -> Any:
    return json.loads(raw) if isinstance(raw, str | bytes | bytearray) else raw


def abstain(reason: str) -> PickResult:
    return PickResult(None, 0.0, reason)


def parse_pick(raw: Any, candidate_ids: Collection[str]) -> PickResult:
    """Picker JSON -> PickResult. Invalid JSON/schema, or an ID outside the candidate set, means abstain."""
    try:
        data = _Pick.model_validate(_load(raw))
    except (ValueError, ValidationError):
        return abstain("picker output failed schema validation")
    if data.block_id is not None and data.block_id not in candidate_ids:
        return abstain("picker chose an id outside the candidate set")
    return PickResult(data.block_id, data.confidence, data.rationale)


def valid_spans(text: str, parts: list[SubQuestion]) -> bool:
    """Every span must be a non-empty substring of `text` at its stated offsets, in order, without overlap."""
    if not parts or len(parts) > MAX_PARTS:
        return False
    cursor = 0
    for p in parts:
        if (
            not (cursor <= p.start < p.end <= len(text))
            or text[p.start : p.end] != p.text
            or not p.text.strip()
        ):
            return False
        cursor = p.end
    return True


def parse_split(raw: Any, text: str) -> list[SubQuestion] | None:
    """Splitter JSON -> sub-questions, or None when invalid (caller keeps the whole question)."""
    try:
        data = _Split.model_validate(_load(raw))
    except (ValueError, ValidationError):
        return None
    parts = [SubQuestion(p.text, p.start, p.end) for p in data.parts]
    return parts if valid_spans(text, parts) else None
