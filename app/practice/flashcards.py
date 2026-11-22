"""Flash cards and answer grading (SQUAD_BOOTSTRAP.md sections 3.5 and 7).

A card is an approved focus question; nothing here returns answer text. Grading compares the executive's
answer with the approved key points and returns a Scorecard. Coaching is AI-generated and labelled as such.
"""

from __future__ import annotations

import random
from datetime import UTC, datetime
from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field

from app.auth import Principal, require_roles
from app.models import PointVerdict
from app.practice.grading import GradedPoint, grade_answer, score

router = APIRouter(prefix="/api/flashcards")
_any_role = require_roles("Executive", "IR", "Admin")

MAX_ANSWER_CHARS = 8000


class GradeRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    answer_text: str = Field(min_length=1, max_length=MAX_ANSWER_CHARS)
    input_mode: Literal["voice", "text"]


def _card(block: dict[str, Any]) -> dict[str, Any]:
    return {
        "block_id": block["id"],
        "question": block["question"],
        "section": block.get("section"),
        "topic": block.get("topic"),
        "executive_id": block.get("executive_id"),
        "speaker": block.get("speaker"),
        "pages": list(block.get("pages") or []),
    }


def _weakest_first(blocks: list[dict[str, Any]], attempts: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Attempted cards below full marks by latest score, then never-attempted cards, then mastered ones."""
    latest: dict[str, float] = {}
    for a in attempts:
        latest[a["block_id"]] = a["score"]

    def rank(block: dict[str, Any]) -> tuple[int, float, str]:
        s = latest.get(block["id"])
        if s is None:
            return (1, 0.0, block["id"])
        return (0, s, block["id"]) if s < 1.0 else (2, s, block["id"])

    return sorted(blocks, key=rank)


@router.get("/next")
def next_card(
    request: Request,
    section: str | None = None,
    executive_id: str | None = None,
    strategy: Literal["random", "weakest"] = "random",
    principal: Principal = Depends(_any_role),
) -> dict[str, Any]:
    store = request.app.state.adapters.store
    blocks = store.list_blocks(section=section, executive_id=executive_id, kind="focus_question")
    if not blocks:
        raise HTTPException(status_code=404, detail="no flash cards match")
    if strategy == "weakest":
        chosen = _weakest_first(blocks, store.list_attempts(principal.oid))[0]
    else:
        rng = getattr(request.app.state, "flashcard_rng", None) or random
        chosen = rng.choice(sorted(blocks, key=lambda b: b["id"]))
    return _card(chosen)


def _scorecard(block: dict[str, Any], key_points, graded: list[GradedPoint], coaching) -> dict[str, Any]:
    pages = list(block.get("pages") or [])
    by_id = {g.key_point_id: g for g in graded}
    points = []
    for kp in key_points:
        g = by_id[kp.id]
        points.append(
            {
                "key_point_id": kp.id,
                "text": kp.text,
                "required": kp.required,
                "verdict": g.verdict,
                "evidence_quote": g.evidence_quote,
                "figure_check": g.figure_check.to_dict(),
                "page": pages[0] if pages else None,
            }
        )
    return {
        "block_id": block["id"],
        "score": score(key_points, graded),
        "points": points,
        "coaching": [{"tip": c.tip, "cites": list(c.cites), "generated": True} for c in coaching],
    }


@router.post("/{block_id}/grade")
def grade(
    block_id: str, body: GradeRequest, request: Request, principal: Principal = Depends(_any_role)
) -> dict[str, Any]:
    adapters = request.app.state.adapters
    block = adapters.store.get_block(block_id)
    if block is None or block.get("kind") != "focus_question":
        raise HTTPException(status_code=404, detail="unknown flash card")
    if not body.answer_text.strip():
        raise HTTPException(status_code=422, detail="answer must not be blank")
    key_points = adapters.store.list_key_points(block_id)
    if not key_points:
        raise HTTPException(status_code=503, detail="key points are not available for this card")
    try:
        graded = grade_answer(adapters.grader, key_points, body.answer_text)
    except Exception as exc:  # noqa: BLE001 - never return a guessed scorecard
        raise HTTPException(status_code=503, detail="grading is unavailable") from exc
    verdicts = [PointVerdict(g.key_point_id, g.verdict, g.evidence_quote) for g in graded]
    try:
        coaching = adapters.coach.coach(block_id, verdicts, key_points, block.get("pages") or [])
    except Exception:  # noqa: BLE001 - coaching is optional
        coaching = []
    card = _scorecard(block, key_points, graded, coaching)
    adapters.store.add_attempt(
        {
            "ts": datetime.now(UTC).isoformat(),
            "user_oid": principal.oid,
            "block_id": block_id,
            "input_mode": body.input_mode,
            "answer_text": body.answer_text,
            "verdicts": card["points"],
            "score": card["score"],
            "coaching": card["coaching"],
        }
    )
    return card
