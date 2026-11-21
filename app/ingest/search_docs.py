"""Search/embedding documents and prompt candidates built from redacted block text only."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

from app.models import Candidate


def block_text(block: Mapping[str, Any]) -> str:
    parts = [
        block.get("topic"),
        block.get("question") or block.get("trigger"),
        *block.get("answer_bullets", []),
    ]
    return "\n".join(p for p in parts if p)


def block_to_candidate(block: Mapping[str, Any], score: float = 0.0) -> Candidate:
    """Prompt candidate for a block. Refuses placemats and anything carrying internal notes."""
    if block.get("kind") == "placemat":
        raise ValueError("placemat blocks are never answer candidates")
    if "internal_notes" in block:
        raise ValueError("internal notes must never reach a prompt")
    return Candidate(
        block_id=block["id"],
        score=score,
        text=block_text(block),
        doc_type="block",
        parent_id=block.get("parent_id"),
    )


def build_search_documents(blocks: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
    docs = []
    for b in blocks:
        if b.get("kind") == "placemat":
            continue
        docs.append(
            {
                "doc_type": "block",
                "block_id": b["id"],
                "kind": b["kind"],
                "parent_id": b.get("parent_id"),
                "section": b.get("section"),
                "executive_id": b.get("executive_id"),
                "topic": b.get("topic"),
                "pages": list(b.get("pages") or []),
                "text": block_text(b),
            }
        )
    return docs
