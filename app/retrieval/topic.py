"""Topic-match prior: does a block's topic name what the question is about (synonym-expanded)?"""

from __future__ import annotations

import functools
import json
import re
from collections.abc import Sequence
from pathlib import Path

from app.adapters.mock_text import tokenize


def _contains(text: str, term: str) -> bool:
    return re.search(rf"(?<![a-z0-9]){re.escape(term)}(?![a-z0-9])", text) is not None


@functools.lru_cache(maxsize=8)
def load_synonym_terms(data_dir: Path) -> tuple[tuple[str, ...], ...]:
    """Lower-cased synonym groups; read once per process per data directory (the file is static data)."""
    path = data_dir / "synonyms.json"
    if not path.is_file():
        return ()
    groups = json.loads(path.read_text(encoding="utf-8")).get("groups", [])
    return tuple(tuple(t.lower() for t in g.get("terms", [])) for g in groups)


def topic_concepts(
    question: str, groups: Sequence[Sequence[str]], *, synonyms_only: bool = False
) -> list[set[str]]:
    """One term set per question word (4+ letters) and per synonym group the question mentions."""
    lowered = question.lower()
    concepts = [] if synonyms_only else [{w} for w in tokenize(question) if len(w) >= 4]
    for group in groups:
        if any(_contains(lowered, t) for t in group):
            concepts.append(set(group))
    return concepts


def coverage(text: str, concepts: Sequence[set[str]]) -> int:
    """How many question concepts the text mentions."""
    lowered = text.lower()
    return sum(any(_contains(lowered, term) for term in concept) for concept in concepts)


def topic_matches(topic: str | None, concepts: Sequence[set[str]]) -> bool:
    if not topic:
        return False
    lowered = topic.lower()
    return any(_contains(lowered, term) for concept in concepts for term in concept)
