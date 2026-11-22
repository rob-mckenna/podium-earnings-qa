"""IR rules (data/ir_rules.json): deterministic redirects evaluated before any retrieval or model call."""

from __future__ import annotations

import json
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from app.adapters.mock_text import tokenize


@dataclass(frozen=True)
class IRRule:
    id: str
    name: str
    redirect_to: str
    priority: int
    keywords: tuple[str, ...]


def parse_rules(rows: Sequence[Mapping[str, Any]]) -> list[IRRule]:
    return [
        IRRule(
            id=r["id"],
            name=r.get("name", r["id"]),
            redirect_to=r["redirect_to"],
            priority=int(r["priority"]),
            keywords=tuple(r["keywords"]),
        )
        for r in rows
        if r.get("action", "redirect") == "redirect"
    ]


def load_ir_rules(data_dir: Path) -> list[IRRule]:
    return parse_rules(json.loads((data_dir / "ir_rules.json").read_text(encoding="utf-8")))


class RulesNotSeeded(RuntimeError):
    """The `ir_rule` table is empty: run the seed (`python -m app.seed` or POST /api/admin/seed)."""


def load_rules_from_store(store: Any, data_dir: Path, *, allow_files: bool) -> list[IRRule]:
    """IR rules come from the database; mock mode may fall back to data/ when nothing has been seeded."""
    rows = store.list_reference("ir_rule")
    if rows:
        return parse_rules(rows)
    if allow_files:
        return load_ir_rules(data_dir)
    raise RulesNotSeeded("IR rules have not been seeded")


def _keyword_pattern(keyword: str) -> re.Pattern[str]:
    words = tokenize(keyword, drop_stopwords=False)
    return re.compile(r"(?<![a-z0-9])" + r"[^a-z0-9]+".join(map(re.escape, words)) + r"(?![a-z0-9])")


def match_rule(text: str, rules: Sequence[IRRule]) -> IRRule | None:
    """The matching rule with the lowest priority number (ties: lowest ID). Whole-word, case-insensitive."""
    lowered = text.lower()
    hits = [r for r in rules if any(_keyword_pattern(k).search(lowered) for k in r.keywords)]
    return min(hits, key=lambda r: (r.priority, r.id)) if hits else None
