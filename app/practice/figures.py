"""Spoken-number normalisation and the deterministic figure check (SQUAD_BOOTSTRAP.md 3.5.3).

Pure functions, no model calls. The check compares the figures an executive stated (the grader's evidence
quote) with the approved figures of a key point:

* `match`: every checkable approved figure was stated exactly;
* `approximate`: nothing contradicts, but at least one figure was stated at lower precision that still rounds
  to the approved value ("a little over 26 million" for 26.4 million);
* `mismatch`: an approved figure was not stated and a figure of the same kind was stated that explains no
  approved figure ("88.6%" for 88.9%);
* `absent`: not all approved figures were stated and nothing contradicts;
* `none`: the key point has no checkable figure.
"""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from typing import Any

_UNITS = ["zero", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine"]
_TEENS = [
    "ten",
    "eleven",
    "twelve",
    "thirteen",
    "fourteen",
    "fifteen",
    "sixteen",
    "seventeen",
    "eighteen",
    "nineteen",
]
_TENS = ["twenty", "thirty", "forty", "fifty", "sixty", "seventy", "eighty", "ninety"]
_WORD_VALUE: dict[str, int] = {w: i for i, w in enumerate(_UNITS)}
_WORD_VALUE.update({w: 10 + i for i, w in enumerate(_TEENS)})
_WORD_VALUE.update({w: 20 + 10 * i for i, w in enumerate(_TENS)})
_INT_WORD = "|".join([*_UNITS, *_TEENS, *_TENS, "hundred", "thousand"])
_DIGIT_WORD = "|".join([*_UNITS, "oh"])
_SEP = r"(?:[\s-]+(?:and[\s-]+)?)"
_INT_RUN = rf"(?:{_INT_WORD})\b(?:{_SEP}(?:{_INT_WORD})\b)*"
_DECIMAL = rf"(?:\s+point(?:\s+(?:{_DIGIT_WORD}))+)"
_SPOKEN_MONEY = re.compile(
    rf"\b(?P<int>{_INT_RUN})(?P<dec>{_DECIMAL})?\s+dollars?(?:\s+and\s+(?P<cents>{_INT_RUN})\s+cents?)?\b",
    re.IGNORECASE,
)
_SPOKEN_NUMBER = re.compile(
    rf"\b(?P<int>{_INT_RUN})(?P<dec>{_DECIMAL})?"
    r"(?P<unit>\s*(?:%|percent\b|per\s+cent\b|million\b|billion\b|times\b|days?\b))?",
    re.IGNORECASE,
)
_SCALE_WORDS = {"million": 10**6, "billion": 10**9, "bn": 10**9, "mn": 10**6, "b": 10**9, "m": 10**6}
_NUMBER = r"(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?|\.\d+"
_FIGURE = re.compile(
    rf"(?<![\w.\-])(?P<dollar>\$\s?)?(?P<num>{_NUMBER})"
    r"(?:\s*(?P<unit>%|percent\b|per\s+cent\b|x\b|times\b|days?\b)"
    r"|\s*(?P<scale>billion|million|bn|mn)\b(?P<dollars>\s+dollars?\b)?"
    r"|(?P<abbr>[bm])\b"
    r"|(?P<dollars2>\s+dollars?\b))?"
    r"(?![\w]|-[A-Za-z]|\.\d)",
    re.IGNORECASE,
)
_UNIT_KIND = {
    "usd": ("money", 1),
    "usd_million": ("money", 10**6),
    "usd_billion": ("money", 10**9),
    "percent": ("percent", 1),
    "times": ("times", 1),
    "days": ("days", 1),
    "count": ("count", 1),
    "million": ("count", 10**6),
    "billion": ("count", 10**9),
}


def _parse_int_words(words: str) -> int | None:
    """'eighty-eight' -> 88, 'one hundred and five' -> 105; None when the run is not a valid number."""
    tokens = [t for t in re.split(r"[\s-]+", words.lower()) if t and t != "and"]
    total = current = 0
    previous = ""
    for token in tokens:
        value = _WORD_VALUE.get(token)
        if value is not None:
            tens_then_unit = previous in _TENS and 1 <= value <= 9
            fresh = previous in ("", "hundred", "thousand")
            if not (tens_then_unit or fresh):
                return None
            current += value
        elif token == "hundred":
            if previous in ("", "hundred", "thousand") or current == 0 or current >= 100:
                return None
            current *= 100
        else:  # thousand
            if current == 0 or previous == "thousand":
                return None
            total, current = total + current * 1000, 0
        previous = token
    return total + current


def _spoken_decimal(dec: str | None) -> str:
    if not dec:
        return ""
    digits = [("0" if w.lower() == "oh" else str(_WORD_VALUE[w.lower()])) for w in dec.split()[1:]]
    return "." + "".join(digits)


def _money_sub(m: re.Match[str]) -> str:
    dollars = _parse_int_words(m["int"])
    if dollars is None:
        return m.group()
    cents = 0
    if m["cents"]:
        cents = _parse_int_words(m["cents"])
        if cents is None or cents > 99:
            return m.group()
    if m["dec"]:
        return f"${dollars}{_spoken_decimal(m['dec'])}"
    return f"${dollars}.{cents:02d}" if m["cents"] else f"${dollars}"


def _number_sub(m: re.Match[str]) -> str:
    value = _parse_int_words(m["int"])
    if value is None:
        return m.group()
    unit = (m["unit"] or "").strip().lower()
    # A bare small number ("one of our clients") is ordinary speech; require a unit or a decimal for it.
    if value < 10 and not unit and not m["dec"]:
        return m.group()
    number = f"{value}{_spoken_decimal(m['dec'])}"
    if unit in ("%", "percent") or unit.startswith("per"):
        return f"{number}%"
    return f"{number} {unit}" if unit else number


def normalize_spoken_numbers(text: str) -> str:
    """Rewrite spoken numbers as digits with units: 'eighty-eight point nine percent' -> '88.9%'."""
    return _SPOKEN_NUMBER.sub(_number_sub, _SPOKEN_MONEY.sub(_money_sub, text))


@dataclass(frozen=True)
class Figure:
    kind: str  # money | percent | times | days | count
    value: Decimal  # absolute value (scale applied)
    mantissa: Decimal  # the number as stated, before the scale word
    scale: int
    decimals: int
    text: str = field(compare=False)

    def same_value(self, other: Figure) -> bool:
        return self.kind == other.kind and self.value == other.value

    def approximates(self, expected: Figure) -> bool:
        """Stated at lower precision; rounding the approved value to that precision gives the stated one."""
        if self.kind != expected.kind or self.scale != expected.scale or self.decimals >= expected.decimals:
            return False
        step = Decimal(1).scaleb(-self.decimals)
        return expected.mantissa.quantize(step, ROUND_HALF_UP) == self.mantissa.quantize(step, ROUND_HALF_UP)


def _decimals(number: str) -> int:
    return len(number.split(".")[1]) if "." in number else 0


def _format(kind: str, mantissa: str, scale: int, dollar: bool) -> str:
    suffix = {10**6: " million", 10**9: " billion"}.get(scale, "")
    if kind == "percent":
        return f"{mantissa}%"
    if kind == "times":
        return f"{mantissa} times"
    if kind == "days":
        return f"{mantissa} days"
    if kind == "money" and dollar:
        return f"${mantissa}{suffix}"
    return f"{mantissa}{suffix} dollars" if kind == "money" else f"{mantissa}{suffix}"


def extract_figures(text: str) -> list[Figure]:
    """Figures stated in `text`, after spoken-number normalisation. Years, dates, identifiers (GLP-1, Q4,
    340B) and bare single digits are not figures. Abbreviated scales count when the number carries a dollar
    sign or a decimal ("$1.2B", "$350M", "1.2B")."""
    figures: list[Figure] = []
    for m in _FIGURE.finditer(normalize_spoken_numbers(text)):
        raw = m["num"]
        unit = (m["unit"] or "").lower()
        if m["abbr"] and not (m["dollar"] or "." in raw):
            continue  # "340B" is an identifier; "$1.2B" and "1.2B" are figures
        scale_word = (m["scale"] or m["abbr"] or "").lower()
        scale = _SCALE_WORDS.get(scale_word, 1)
        dollar = bool(m["dollar"])
        if dollar or m["dollars"] or m["dollars2"]:
            kind = "money"
        elif unit in ("%", "percent") or unit.startswith("per"):
            kind = "percent"
        elif unit in ("x", "times"):
            kind = "times"
        elif unit.startswith("day"):
            kind = "days"
        else:
            kind = "count"
        mantissa_text = raw.replace(",", "")
        try:
            mantissa = Decimal(mantissa_text)
        except InvalidOperation:
            continue
        bare = not (unit or scale_word or dollar or m["dollars2"])
        if (
            kind == "count"
            and bare
            and "." not in mantissa_text
            and (mantissa < 10 or 1900 <= mantissa <= 2100)
        ):
            continue  # single digits, years and dates are not figures
        figures.append(
            Figure(
                kind=kind,
                value=mantissa * scale,
                mantissa=mantissa,
                scale=scale,
                decimals=_decimals(mantissa_text),
                text=_format(kind, raw, scale, dollar),
            )
        )
    return figures


def figure_items(text: str) -> list[dict[str, Any]]:
    """Figures stated in approved text as key-point figure items ({'text','number','value','unit'})."""
    out = []
    for f in extract_figures(text):
        unit = next(
            (u for u, (kind, scale) in _UNIT_KIND.items() if kind == f.kind and scale == f.scale), None
        )
        if unit is not None:
            out.append(
                {"text": f.text, "number": format(f.mantissa, "f"), "value": float(f.mantissa), "unit": unit}
            )
    return out


def expected_figure(item: Mapping[str, Any]) -> Figure | None:
    """A key-point figure ({'text','number','value','unit'}) as a Figure; None when it is not checkable."""
    kind, scale = _UNIT_KIND.get(str(item.get("unit")), (None, 1))
    number = str(item.get("number", ""))
    if kind is None:
        return None
    try:
        mantissa = Decimal(number)
    except InvalidOperation:
        return None
    if kind == "count" and scale == 1 and mantissa < 10:
        return None  # "1" from "January 1" or "GLP-1": too ambiguous to check
    return Figure(kind, mantissa * scale, mantissa, scale, _decimals(number), str(item.get("text", number)))


@dataclass(frozen=True)
class FigureCheck:
    result: str  # match | approximate | mismatch | absent | none
    expected: list[str] = field(default_factory=list)
    found: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {"expected": list(self.expected), "found": list(self.found), "result": self.result}


NO_FIGURES = FigureCheck("none")


def check_figures(expected_items: Sequence[Mapping[str, Any]], evidence: str) -> FigureCheck:
    expected = [e for e in (expected_figure(i) for i in expected_items) if e is not None]
    if not expected:
        return NO_FIGURES
    kinds = {e.kind for e in expected}
    stated = [f for f in extract_figures(evidence) if f.kind in kinds]
    exact, approximate, unmatched = [], [], []
    explained: set[int] = set()
    for e in expected:
        hit = next((i for i, f in enumerate(stated) if f.same_value(e)), None)
        if hit is not None:
            exact.append(e)
            explained.add(hit)
            continue
        hit = next((i for i, f in enumerate(stated) if f.approximates(e)), None)
        if hit is not None:
            approximate.append(e)
            explained.add(hit)
        else:
            unmatched.append(e)
    contradicting = [f for i, f in enumerate(stated) if i not in explained]
    found = [f.text for f in stated]
    labels = [e.text for e in expected]
    if unmatched and contradicting:
        return FigureCheck("mismatch", labels, found)
    if unmatched:
        return FigureCheck("absent", labels, found)
    return FigureCheck("approximate" if approximate else "match", labels, found)
