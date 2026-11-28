"""Topic-match prior: does a block's topic name what the question is about (synonym-expanded)?"""

from __future__ import annotations

import functools
import json
import re
from collections.abc import Iterable, Sequence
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


# #66/#76: topic-name words that also turn up in call framing and pleasantries ("congrats on the quarter",
# "thanks for the results", "for my part") or are broad business words that name no single topic on their own.
# They still count as a part's own topic (that only suppresses a carry) but are never carried to another part.
GENERIC_TOPIC_WORDS = frozenset(
    {
        "quarter", "fourth", "results", "summary", "season", "guidance", "outlook",
        "part", "share", "value", "based", "care", "business", "growth", "cost", "services", "program",
    }
)  # fmt: skip


def topic_vocabulary(topics: Iterable[str | None]) -> frozenset[str]:
    """Content words (4+ characters) of the collateral's topic names, e.g. "medicaid", "dividend"."""
    return frozenset(w for t in topics if t for w in tokenize(t) if len(w) >= 4)


def topic_mentions(text: str, vocabulary: frozenset[str], groups: Sequence[Sequence[str]]) -> list[str]:
    """Words or synonym terms in `text` that name a collateral topic, as written, in order of appearance."""
    lowered = text.lower()
    spans = [(m.start(), m.end()) for m in re.finditer(r"[a-z0-9]+", lowered) if m.group() in vocabulary]
    for group in groups:
        for term in group:
            m = re.search(rf"(?<![a-z0-9]){re.escape(term)}(?![a-z0-9])", lowered)
            if m:
                spans.append((m.start(), m.end()))
    out: list[str] = []
    end = -1
    for start, stop in sorted(spans, key=lambda s: (s[0], -s[1])):
        if start < end:  # inside a longer term already taken
            continue
        term = text[start:stop]
        if term.lower() not in {t.lower() for t in out}:
            out.append(term)
        end = stop
    return out


def topic_matches(topic: str | None, concepts: Sequence[set[str]]) -> bool:
    if not topic:
        return False
    lowered = topic.lower()
    return any(_contains(lowered, term) for concept in concepts for term in concept)
