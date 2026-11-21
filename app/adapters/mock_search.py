"""Mock retriever: lexical BM25 over data/question_variants.csv with data/synonyms.json query expansion.

Scores are normalised to 0..1 (IDF-weighted share of the query's concepts found in the variant) so the mock
picker can use them as calibrated confidence. Only question phrasing is indexed, never answer text.
"""

from __future__ import annotations

import csv
import json
import math
import re
import statistics
from collections import Counter
from collections.abc import Sequence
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
        self._unknown_idf = statistics.median(self._idf.values()) if self._idf else 1.0

    def _units(self, raw_tokens: list[str]) -> list[tuple[set[str], float]]:
        """Query concepts: each informative token, or a synonym group that matches any of its terms.

        A unit counts as matched when the document contains any of its tokens. Weights are IDF, so the score
        is
        the share of the query's informative content found in the document (0..1).
        """
        joined = f" {' '.join(raw_tokens)} "
        grouped: set[str] = set()
        units: list[tuple[set[str], float]] = []
        for group in self._groups:
            hit = [term for term in group if f" {' '.join(term)} " in joined]
            if not hit:
                continue
            for term in hit:
                grouped.update(term)
            members = {tok for term in group for tok in term}
            units.append((members, max((self._idf.get(t, 0.0) for t in members), default=0.0)))
        for tok in dict.fromkeys(tokenize(" ".join(raw_tokens))):
            if tok not in grouped:
                units.append(({tok}, self._idf.get(tok, self._unknown_idf)))
        return units

    def search(
        self,
        query: str,
        k: int,
        context: SearchContext | None = None,
        query_vector: Sequence[float] | None = None,
    ) -> list[Candidate]:
        raw = tokenize(query, drop_stopwords=False)
        units = self._units(raw)
        total = sum(w for _, w in units) or 1.0

        best: dict[str, Candidate] = {}
        for block_id, parent_id, text, tf, _dl in self._docs:
            matched = sum(w for members, w in units if any(tok in tf for tok in members))
            norm = min(1.0, matched / total)
            if norm <= 0:
                continue
            if context and context.context_block_id and parent_id == context.context_block_id:
                norm = min(1.0, norm + CONTEXT_BOOST)
            current = best.get(block_id)
            if current is None or norm > current.score:
                best[block_id] = Candidate(block_id, round(norm, 6), text, "variant", parent_id)

        ranked = sorted(best.values(), key=lambda c: (-c.score, c.block_id))
        return ranked[:k]
