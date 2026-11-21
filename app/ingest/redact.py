"""Internal-only detection (OQ-01).

A paragraph is internal when Document Intelligence reports a grey background style over ANY of its text
(it fails closed: one grey sentence inside a longer paragraph makes the whole paragraph internal), OR it
contains the `[Internal]` marker anywhere. The result is the union of both paths, so either alone is enough to
keep text out of search, embeddings, prompts and Executive responses. Grey style spans that overlap no
paragraph text are only counted (`unclassified_grey`), never reported with text.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

INTERNAL_MARKER = "[Internal]"
_MARKER_RE = re.compile(r"\[\s*internal\s*\]", re.IGNORECASE)
_MARKER_STRIP_RE = re.compile(r"\s*\[\s*internal\s*\]\s*", re.IGNORECASE)
_HEX_RE = re.compile(r"^#?([0-9a-fA-F]{6})$")
_GREY_TOLERANCE = 8
_GREY_MIN, _GREY_MAX = 0xB0, 0xF2  # up to Word's lightest grey highlight, #F2F2F2


@dataclass(frozen=True)
class InternalDetection:
    internal: frozenset[int]
    by_style: frozenset[int]
    by_marker: frozenset[int]
    method: str  # "style" when the DI style path found anything, otherwise "marker"
    unclassified_grey: int = 0  # grey style spans that overlap no paragraph text (a count, never text)


def is_grey(color: str | None) -> bool:
    """Neutral light grey (the highlight used for internal-only text), not white, yellow or dark grey."""
    m = _HEX_RE.match((color or "").strip())
    if not m:
        return False
    h = m.group(1)
    r, g, b = (int(h[i : i + 2], 16) for i in (0, 2, 4))
    return max(r, g, b) - min(r, g, b) <= _GREY_TOLERANCE and _GREY_MIN <= (r + g + b) / 3 <= _GREY_MAX


def has_marker(content: str) -> bool:
    return _MARKER_RE.search(content) is not None


def strip_marker(content: str) -> str:
    return _MARKER_STRIP_RE.sub(" ", content).strip()


def _grey_intervals(layout: Mapping[str, Any]) -> list[tuple[int, int]]:
    out: list[tuple[int, int]] = []
    for style in layout.get("styles") or []:
        if is_grey(style.get("backgroundColor")):
            for span in style.get("spans") or []:
                out.append((span["offset"], span["offset"] + span["length"]))
    return out


def _merged(start: int, end: int, intervals: list[tuple[int, int]]) -> list[tuple[int, int]]:
    merged: list[list[int]] = []
    for a, b in sorted((max(a, start), min(b, end)) for a, b in intervals if a < end and b > start):
        if merged and a <= merged[-1][1]:
            merged[-1][1] = max(merged[-1][1], b)
        else:
            merged.append([a, b])
    return [(a, b) for a, b in merged]


def _has_text(content: str, a: int, b: int) -> bool:
    """True when [a, b) holds a non-whitespace character (every character counts without layout content)."""
    return bool(content[a:b].strip()) if content else b > a


def detect_internal(layout: Mapping[str, Any]) -> InternalDetection:
    intervals = _grey_intervals(layout)
    content = layout.get("content") or ""
    by_style: set[int] = set()
    by_marker: set[int] = set()
    touched: set[tuple[int, int]] = set()
    for i, p in enumerate(layout.get("paragraphs") or []):
        if has_marker(p.get("content", "")):
            by_marker.add(i)
        if not intervals:
            continue
        for s in p.get("spans") or []:
            for a, b in _merged(s["offset"], s["offset"] + s["length"], intervals):
                if _has_text(content, a, b):
                    by_style.add(i)
        for g in intervals:
            if any(
                _has_text(content, a, b)
                for s in p.get("spans") or []
                for a, b in _merged(s["offset"], s["offset"] + s["length"], [g])
            ):
                touched.add(g)
    return InternalDetection(
        internal=frozenset(by_style | by_marker),
        by_style=frozenset(by_style),
        by_marker=frozenset(by_marker),
        method="style" if by_style else "marker",
        unclassified_grey=len(set(intervals) - touched),
    )
