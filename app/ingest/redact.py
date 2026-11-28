"""Internal-only detection (OQ-01).

A paragraph is internal when Document Intelligence reports a grey background style over ANY of its text
(it fails closed: one grey sentence inside a longer paragraph makes the whole paragraph internal), OR it
contains the `[Internal]` marker anywhere. The result is the union of both paths, so either alone is enough to
keep text out of search, embeddings, prompts and Executive responses. Grey style spans that overlap no
paragraph text are counted (`unclassified_grey`) and returned as `orphan_spans`; the caller masks them in the
Executive page images. They are never reported with text.
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

INTERNAL_MARKER = "[Internal]"
# `[Internal]` plus variants such as `[INTERNAL only]`, `[Internal/IR only]` or `[Internal use only, do not
# share]`: a bracket that opens with the word "internal", whatever follows up to the closing bracket on the
# same line. The brackets keep ordinary prose ("internal controls") from matching.
_MARKER = r"\[\s*internal\b[^\[\]\n]{0,80}\]"
_MARKER_RE = re.compile(_MARKER, re.IGNORECASE)
_MARKER_STRIP_RE = re.compile(r"\s*" + _MARKER + r"\s*", re.IGNORECASE)
_HEX_RE = re.compile(r"^#?([0-9a-f]{3}|[0-9a-f]{6}|[0-9a-f]{8})$", re.IGNORECASE)
_RGB_RE = re.compile(
    r"^rgba?\(\s*([^,\s)]+)[,\s]+([^,\s)]+)[,\s]+([^,\s)/]+)\s*(?:[,/]\s*[^)]*)?\)$", re.IGNORECASE
)
_NAMED = {
    "gray": "808080",
    "grey": "808080",
    "dimgray": "696969",
    "dimgrey": "696969",
    "darkgray": "a9a9a9",
    "darkgrey": "a9a9a9",
    "silver": "c0c0c0",
    "lightgray": "d3d3d3",
    "lightgrey": "d3d3d3",
    "gainsboro": "dcdcdc",
    "whitesmoke": "f5f5f5",
}
# Read without a parse error but never grey (CSS keywords and Word highlight names); anything else
# unparseable is counted as unrecognised.
_KNOWN_NOT_GREY = {
    *("", "transparent", "none", "inherit", "initial", "white", "black"),
    *("yellow", "brightgreen", "lime", "green", "turquoise", "cyan", "aqua", "teal", "pink", "magenta"),
    *("fuchsia", "red", "darkred", "blue", "darkblue", "navy", "violet", "purple", "darkyellow", "olive"),
    *("orange",),
}
_GREY_TOLERANCE = 8
_GREY_MIN, _GREY_MAX = 0xB0, 0xF2  # up to Word's lightest grey highlight, #F2F2F2


@dataclass(frozen=True)
class InternalDetection:
    internal: frozenset[int]
    by_style: frozenset[int]
    by_marker: frozenset[int]
    method: str  # "style" when the DI style path found anything, otherwise "marker"
    unclassified_grey: int = 0  # grey style spans that overlap no paragraph text (a count, never text)
    orphan_spans: tuple[tuple[int, int], ...] = ()  # content ranges with grey outside every paragraph
    unrecognised_colours: int = 0  # background styles whose colour format could not be read (a count)


def _channel(token: str) -> int | None:
    try:
        value = float(token[:-1]) * 255 / 100 if token.endswith("%") else float(token)
    except ValueError:
        return None
    return round(value) if 0 <= value <= 255 else None


def _readings(color: str) -> list[tuple[int, int, int]]:
    """Every plausible RGB reading of a colour. Eight hex digits are ambiguous (#rrggbbaa in CSS, aarrggbb
    in Office/ARGB), so both readings are returned and the caller fails closed if either is grey."""
    text = color.strip().lower()
    if text in _NAMED:
        text = _NAMED[text]
    m = _HEX_RE.match(text)
    if m:
        h = m.group(1)
        if len(h) == 3:
            h = "".join(c * 2 for c in h)
        out = [(int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16))]
        if len(h) == 8:
            out.append((int(h[2:4], 16), int(h[4:6], 16), int(h[6:8], 16)))
        return out
    m = _RGB_RE.match(text)
    if m:
        channels = [_channel(g) for g in m.groups()]
        if None not in channels:
            return [(channels[0], channels[1], channels[2])]  # type: ignore[list-item]
    return []


def _grey_rgb(r: int, g: int, b: int) -> bool:
    return max(r, g, b) - min(r, g, b) <= _GREY_TOLERANCE and _GREY_MIN <= (r + g + b) / 3 <= _GREY_MAX


def is_grey(color: str | None) -> bool:
    """Neutral light grey (the highlight used for internal-only text), not white, yellow or dark grey.

    Accepts #rgb, #rrggbb, 8-digit #rrggbbaa or ARGB #aarrggbb, rgb()/rgba() (numbers or percentages) and
    CSS grey names.
    """
    return any(_grey_rgb(*rgb) for rgb in _readings(color or ""))


def is_recognised_colour(color: str) -> bool:
    return color.strip().lower() in _KNOWN_NOT_GREY or bool(_readings(color))


def orphan_regions(layout: Mapping[str, Any], spans: Sequence[tuple[int, int]]) -> list[dict[str, Any]]:
    """Page regions to mask for grey text outside every paragraph.

    Uses the polygons of the words (else lines) whose span overlaps; when the layout carries neither,
    the whole page holding the span is masked, so nothing is published unredacted.
    """
    out: list[dict[str, Any]] = []
    for page in layout.get("pages") or []:
        number = page["pageNumber"]
        items = [*(page.get("words") or []), *(page.get("lines") or [])]
        hit = False
        for a, b in spans:
            found = [
                i
                for i in items
                if i.get("polygon")
                and i.get("span")
                and i["span"]["offset"] < b
                and i["span"]["offset"] + i["span"]["length"] > a
            ]
            if found:
                hit = True
                out.extend({"page": number, "polygon": list(i["polygon"])} for i in found)
        if hit:
            continue
        on_page = any(
            s["offset"] < b and s["offset"] + s["length"] > a
            for a, b in spans
            for s in page.get("spans") or []
        )
        if on_page:
            w, h = page["width"], page["height"]
            out.append({"page": number, "polygon": [0, 0, w, 0, w, h, 0, h]})
    return out


def has_marker(content: str) -> bool:
    return _MARKER_RE.search(content) is not None


# Free-text guard (#128) for approved strings outside the PDF (e.g. data/reminders.json). Before `has_marker`
# runs: NFKC folds fullwidth brackets and letters, format characters (zero-width) are removed, lookalike
# brackets become ASCII and any whitespace run (newlines included) becomes one space. An opening
# `[internal` that never closes within the detector's window also counts, so the check fails closed.
_OPENERS = "\u2045\u27e6\u27ec\u2983\u298b\u298d\u298f\u3010\u3014\u3016\u3018\u301a\ufe5d\ufe47"
_CLOSERS = "\u2046\u27e7\u27ed\u2984\u298c\u298e\u2990\u3011\u3015\u3017\u3019\u301b\ufe5e\ufe48"
_LOOKALIKE_BRACKETS = str.maketrans({**dict.fromkeys(_OPENERS, "["), **dict.fromkeys(_CLOSERS, "]")})
_WHITESPACE_RE = re.compile(r"\s+")
_OPEN_MARKER_RE = re.compile(r"\[\s*internal\b", re.IGNORECASE)


def _normalise_free_text(text: str) -> str:
    text = unicodedata.normalize("NFKC", text)
    text = "".join(c for c in text if unicodedata.category(c) != "Cf")
    return _WHITESPACE_RE.sub(" ", text.translate(_LOOKALIKE_BRACKETS))


def contains_internal(value: Any) -> bool:
    """True when any string in `value` (a str, or nested dicts/lists/tuples of them) carries an internal-only
    marker. Ordinary prose such as "internal controls" or "[International]" is not a marker."""
    if isinstance(value, str):
        text = _normalise_free_text(value)
        return has_marker(text) or _OPEN_MARKER_RE.search(text) is not None
    if isinstance(value, Mapping):
        return any(contains_internal(v) for v in value.values())
    if isinstance(value, list | tuple):
        return any(contains_internal(v) for v in value)
    return False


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


def _subtract(a: int, b: int, cuts: list[tuple[int, int]]) -> list[tuple[int, int]]:
    out: list[tuple[int, int]] = []
    pos = a
    for c, d in sorted(cuts):
        if d <= pos or c >= b:
            continue
        if c > pos:
            out.append((pos, c))
        pos = max(pos, d)
    if pos < b:
        out.append((pos, b))
    return out


def detect_internal(layout: Mapping[str, Any]) -> InternalDetection:
    intervals = _grey_intervals(layout)
    content = layout.get("content") or ""
    by_style: set[int] = set()
    by_marker: set[int] = set()
    touched: set[tuple[int, int]] = set()
    covered = [
        (s["offset"], s["offset"] + s["length"])
        for p in layout.get("paragraphs") or []
        for s in p.get("spans") or []
    ]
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
    orphans = [
        (a, b)
        for g in sorted(set(intervals))
        for a, b in (_subtract(*g, covered) if g in touched else [g])
        if g not in touched or _has_text(content, a, b)
    ]
    return InternalDetection(
        internal=frozenset(by_style | by_marker),
        by_style=frozenset(by_style),
        by_marker=frozenset(by_marker),
        method="style" if by_style else "marker",
        unclassified_grey=len(set(intervals) - touched),
        orphan_spans=tuple(orphans),
        unrecognised_colours=sum(
            1
            for style in layout.get("styles") or []
            if isinstance(style.get("backgroundColor"), str)
            and not is_recognised_colour(style["backgroundColor"])
        ),
    )
