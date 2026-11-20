"""Mock retriever: lexical BM25 over data/question_variants.csv with data/synonyms.json query expansion.

Scores are normalised to 0..1 (BM25 divided by its per-term upper bound over the original query terms) so the
mock picker can use them as calibrated confidence. Only question phrasing is indexed, never answer text.
"""

from __future__ import annotations

import csv
import json
import math
import re
from collections import Counter
from pathlib import Path

from app.adapters.mock_text import tokenize
from app.models import Candidate, SearchContext

K1 = 1.5
B = 0.75
SYNONYM_WEIGHT = 0.5
CONTEXT_BOOST = 0.15
_CHILD_ID = re.compile(r"^(?P<parent>.+)-P\d+$")


def load_synonym_groups(path: Path) -> list[list[list[str]]]:
    """Each group is a list of term token-sequences (unstopped, so 'MA' and 'Medicare Advantage' work)."""
    groups = json.loads(path.read_text(encoding="utf-8")).get("groups", [])
    return [[tokenize(t, drop_stopwords=False) for t in g["terms"]] for g in groups]


class MockBM25Retriever:
    def __init__(self, data_dir: Path, name: str = "search") -> None:
        self.name = name
        self._docs: list[tuple[str, str | None, str, Counter[str], int]] = []
        with (data_dir / "question_variants.csv").open(encoding="utf-8", newline="") as fh:
            for row in csv.DictReader(fh):
                block_id = row["block_id"]
                m = _CHILD_ID.match(block_id)
                tokens = tokenize(row["text"])
                self._docs.append(
                    (block_id, m["parent"] if m else None, row["text"], Counter(tokens), len(tokens))
                )
        self._avgdl = sum(d[4] for d in self._docs) / len(self._docs) if self._docs else 1.0
        df: Counter[str] = Counter()
        for _, _, _, tf, _ in self._docs:
            df.update(tf.keys())
        n = len(self._docs)
        self._idf = {t: math.log(1 + (n - c + 0.5) / (c + 0.5)) for t, c in df.items()}
        self._groups = load_synonym_groups(data_dir / "synonyms.json")

    def _expand(self, raw_tokens: list[str]) -> dict[str, float]:
        weights: dict[str, float] = {}
        joined = " ".join(raw_tokens)
        for group in self._groups:
            if any(f" {' '.join(t)} " in f" {joined} " for t in group):
                for term in group:
                    for tok in term:
                        if tok not in weights:
                            weights[tok] = SYNONYM_WEIGHT
        return weights

    def search(self, query: str, k: int, context: SearchContext | None = None) -> list[Candidate]:
        raw = tokenize(query, drop_stopwords=False)
        original = list(dict.fromkeys(tokenize(query)))
        terms = dict.fromkeys(original, 1.0)
        for tok, w in self._expand(raw).items():
            if tok not in terms and tok in self._idf:
                terms[tok] = w
        # Upper bound: the query scored against an identical document of its own length.
        dl = len(tokenize(query))
        bound = (
            sum(
                self._idf[t] * (K1 + 1) / (1 + K1 * (1 - B + B * dl / self._avgdl))
                for t in original
                if t in self._idf
            )
            or 1.0
        )

        best: dict[str, Candidate] = {}
        for block_id, parent_id, text, tf, dl in self._docs:
            score = 0.0
            for term, weight in terms.items():
                f = tf.get(term, 0)
                if f:
                    score += (
                        weight * self._idf[term] * f * (K1 + 1) / (f + K1 * (1 - B + B * dl / self._avgdl))
                    )
            norm = min(1.0, score / bound)
            if norm <= 0:
                continue
            if context and context.context_block_id and parent_id == context.context_block_id:
                norm = min(1.0, norm + CONTEXT_BOOST)
            current = best.get(block_id)
            if current is None or norm > current.score:
                best[block_id] = Candidate(block_id, round(norm, 6), text, "variant", parent_id)

        ranked = sorted(best.values(), key=lambda c: (-c.score, c.block_id))
        return ranked[:k]
