"""Spoken-number and figure normalisation plus the deterministic figure check (SQUAD_BOOTSTRAP.md 3.5.3)."""

import pytest

from app.practice.figures import check_figures, extract_figures, normalize_spoken_numbers


@pytest.mark.parametrize(
    ("spoken", "expected"),
    [
        ("eighty-eight point nine percent", "88.9%"),
        ("came in at eighty eight point nine per cent", "came in at 88.9%"),
        ("twenty-six point four million members", "26.4 million members"),
        ("one hundred and five percent", "105%"),
        ("seven dollars and forty cents", "$7.40"),
        ("three point one times", "3.1 times"),
        ("forty-five days", "45 days"),
        ("two billion dollars", "2 billion dollars"),
        ("twenty percent", "20%"),
    ],
)
def test_spoken_numbers_become_digits_with_units(spoken, expected):
    assert normalize_spoken_numbers(spoken) == expected


@pytest.mark.parametrize(
    "text",
    [
        "one of our largest clients",
        "no one expects that",
        "in twenty twenty-six we grew",
        "the first quarter",
        "point taken",
    ],
)
def test_ordinary_words_are_left_alone(text):
    assert normalize_spoken_numbers(text) == text


def _fig(text):
    return [(f.kind, float(f.value), f.text) for f in extract_figures(text)]


def test_extract_figures_normalises_units_and_scales():
    assert _fig("EPS of $7.40") == [("money", 7.4, "$7.40")]
    assert _fig("about $2.0 billion of buybacks") == [("money", 2.0e9, "$2.0 billion")]
    assert _fig("2 billion dollars") == [("money", 2.0e9, "2 billion dollars")]
    assert _fig("88.9%") == [("percent", 88.9, "88.9%")]
    assert _fig("eighty-eight point nine percent") == [("percent", 88.9, "88.9%")]
    assert _fig("3.0 times leverage") == [("times", 3.0, "3.0 times")]
    assert _fig("3.0x leverage") == [("times", 3.0, "3.0 times")]
    assert _fig("within 45 days") == [("days", 45.0, "45 days")]
    assert _fig("26.4 million members") == [("count", 26_400_000.0, "26.4 million")]
    assert _fig("$1,200 million") == [("money", 1.2e9, "$1,200 million")]


@pytest.mark.parametrize(
    "text",
    ["GLP-1 utilization", "Q4 results", "FY2026", "340B program", "on January 1", "in 2027", "4-star plans"],
)
def test_identifiers_dates_and_years_are_not_figures(text):
    assert extract_figures(text) == []


def _kp_figures(*items):
    units = {"$": "usd", "%": "percent"}
    out = []
    for text, number, unit in items:
        out.append({"text": text, "number": number, "value": float(number), "unit": unit or units[text[0]]})
    return out


MBR = _kp_figures(("88.9%", "88.9", "percent"))
EPS = _kp_figures(("$7.40", "7.40", "usd"), ("$7.60", "7.60", "usd"))
MEMBERS = [{"text": "26.4 million", "number": "26.4", "value": 26.4, "unit": "million"}]


def test_exact_figures_match_including_spoken_forms():
    check = check_figures(MBR, "MBR came in at eighty-eight point nine percent")
    assert check.result == "match" and check.expected == ["88.9%"] and check.found == ["88.9%"]
    assert check_figures(EPS, "guiding $7.40 to $7.60").result == "match"


def test_a_contradicting_figure_is_a_mismatch():
    check = check_figures(MBR, "MBR came in at 88.6%")
    assert check.result == "mismatch" and check.expected == ["88.9%"] and check.found == ["88.6%"]
    assert check_figures(EPS, "guiding $7.43 to $7.60").result == "mismatch"
    assert check_figures(MBR, "MBR came in at 88.6%").to_dict() == {
        "expected": ["88.9%"],
        "found": ["88.6%"],
        "result": "mismatch",
    }


def test_approximation_within_stated_precision_is_approximate_not_mismatch():
    for said in ("a little over 26 million members", "roughly 26 million", "about twenty-six million"):
        assert check_figures(MEMBERS, said).result == "approximate"


def test_approximation_outside_stated_precision_is_a_mismatch():
    assert check_figures(MEMBERS, "about 27 million members").result == "mismatch"
    assert check_figures(MBR, "about 90% MBR").result == "mismatch"


def test_no_figure_stated_is_absent_and_no_expected_figures_is_none():
    assert check_figures(MBR, "MBR was elevated, as we signalled").result == "absent"
    assert check_figures([], "anything 12%").result == "none"


def test_a_different_unit_is_not_a_conflict():
    assert check_figures(MBR, "we returned $2.0 billion").result == "absent"


def test_extra_correct_context_figures_do_not_cause_a_mismatch():
    assert check_figures(MBR, "88.9%, up from 87.0% a year ago").result == "match"


def test_missing_one_of_several_expected_figures_is_not_a_match():
    assert check_figures(EPS, "guiding to $7.40").result == "absent"


def test_unit_scales_compare_by_value():
    two_billion = [{"text": "$2 billion", "number": "2", "value": 2.0, "unit": "usd_billion"}]
    assert check_figures(two_billion, "$2,000 million").result == "match"
    assert check_figures(two_billion, "$2.0 billion").result == "match"


@pytest.mark.parametrize(
    ("abbreviated", "expanded"),
    [("$1.2B", "$1.2 billion"), ("$350M", "$350 million"), ("1.2B", "1.2 billion"), ("$2.0bn", "$2 billion")],
)
def test_abbreviated_scales_are_the_same_figure_as_the_scale_word(abbreviated, expanded):
    (short,) = extract_figures(abbreviated)
    (long,) = extract_figures(expanded)
    assert short.same_value(long)


def test_an_integer_with_a_bare_b_suffix_stays_an_identifier():
    assert extract_figures("the 340B drug pricing program") == []
