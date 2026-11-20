"""Mock embeddings (deterministic hashed bag-of-words) and mock Document Intelligence."""

from __future__ import annotations

import copy
import hashlib
import json
import math
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from app.adapters.mock_text import tokenize


class MockEmbedder:
    def __init__(self, dimensions: int = 1536) -> None:
        self.dimensions = dimensions

    def _vector(self, text: str) -> list[float]:
        vec = [0.0] * self.dimensions
        tokens = tokenize(text)
        for feature in tokens + [f"{a}_{b}" for a, b in zip(tokens, tokens[1:], strict=False)]:
            digest = hashlib.blake2b(feature.encode("utf-8"), digest_size=8).digest()
            value = int.from_bytes(digest, "big")
            vec[value % self.dimensions] += 1.0 if (value >> 63) & 1 else -1.0
        norm = math.sqrt(sum(x * x for x in vec))
        return [x / norm for x in vec] if norm else vec

    def embed(self, texts: Sequence[str]) -> list[list[float]]:
        return [self._vector(t) for t in texts]


class MockDocumentIntelligence:
    """Returns data/collateral_layout.json (DI prebuilt-layout shape) whatever bytes it is given."""

    def __init__(self, data_dir: Path) -> None:
        self._path = data_dir / "collateral_layout.json"
        self._layout: dict[str, Any] | None = None

    def analyze_layout(self, pdf_bytes: bytes) -> dict[str, Any]:
        if self._layout is None:
            self._layout = json.loads(self._path.read_text(encoding="utf-8"))
        return copy.deepcopy(self._layout)
