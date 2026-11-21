"""Internal-only detection (OQ-01).

A paragraph is internal when Document Intelligence reports a grey background style over (almost) all of its
span, OR it starts with the `[Internal]` marker. The result is the union of both paths, so either alone is
enough to keep text out of search, embeddings, prompts and Executive responses.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

INTERNAL_MARKER = "[Internal]"
STYLE_COVERAGE = 0.90
_MARKER_RE = re.compile(r"^\s*\[internal\]\s*", re.IGNORECASE)
_HEX_RE = re.compile(r"^#?([0-9a-fA-F]{6})$")
_GREY_TOLERANCE = 8
_GREY_MIN, _GREY_MAX = 0xB0, 0xEE


@dataclass(frozen=True)
class InternalDetection:
    internal: frozenset[int]
    by_style: frozenset[int]
    by_marker: frozenset[int]
    method: str  # "style" when the DI style path found anything, otherwise "marker"


def is_grey(color: str | None) -> bool:
    """Neutral light grey (the highlight used for internal-only text), not white, yellow or dark grey."""
    m = _HEX_RE.match((color or "").strip())
    if not m:
        return False
    h = m.group(1)
    r, g, b = (int(h[i : i + 2], 16) for i in (0, 2, 4))
    return max(r, g, b) - min(r, g, b) <= _GREY_TOLERANCE and _GREY_MIN <= (r + g + b) / 3 <= _GREY_MAX


def has_marker(content: str) -> bool:
    return _MARKER_RE.match(content) is not None


def strip_marker(content: str) -> str:
    return _MARKER_RE.sub("", content, count=1).strip()


def _grey_intervals(layout: Mapping[str, Any]) -> list[tuple[int, int]]:
    out: list[tuple[int, int]] = []
    for style in layout.get("styles") or []:
        if is_grey(style.get("backgroundColor")):
            for span in style.get("spans") or []:
                out.append((span["offset"], span["offset"] + span["length"]))
    return out


def _covered(start: int, end: int, intervals: list[tuple[int, int]]) -> int:
    merged: list[list[int]] = []
    for a, b in sorted((max(a, start), min(b, end)) for a, b in intervals if a < end and b > start):
        if merged and a <= merged[-1][1]:
            merged[-1][1] = max(merged[-1][1], b)
        else:
            merged.append([a, b])
    return sum(b - a for a, b in merged)


def detect_internal(layout: Mapping[str, Any]) -> InternalDetection:
    intervals = _grey_intervals(layout)
    by_style: set[int] = set()
    by_marker: set[int] = set()
    for i, p in enumerate(layout.get("paragraphs") or []):
        if has_marker(p.get("content", "")):
            by_marker.add(i)
        total = sum(s["length"] for s in p.get("spans") or [])
        if total and intervals:
            covered = sum(_covered(s["offset"], s["offset"] + s["length"], intervals) for s in p["spans"])
            if covered / total >= STYLE_COVERAGE:
                by_style.add(i)
    return InternalDetection(
        internal=frozenset(by_style | by_marker),
        by_style=frozenset(by_style),
        by_marker=frozenset(by_marker),
        method="style" if by_style else "marker",
    )
