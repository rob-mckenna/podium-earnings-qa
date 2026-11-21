"""Internal-only detection (OQ-01): DI grey background style, `[Internal]` marker fallback and their union."""

import pytest

from app.ingest.redact import detect_internal, is_grey, strip_marker

EXPECTED_INTERNAL = 12  # 11 block notes + the cover legend example
COVER_PREFIX = "[Internal] Example: internal-only text looks like this."


def _internal_indexes(layout):
    return {i for i, p in enumerate(layout["paragraphs"]) if p["content"].startswith("[Internal]")}


def _drop_markers(layout):
    # Same length as "[Internal]" so the DI span offsets stay valid.
    for p in layout["paragraphs"]:
        if p["content"].startswith("[Internal]"):
            p["content"] = "[Reviewed]" + p["content"][len("[Internal]") :]


@pytest.mark.parametrize(
    ("color", "expected"),
    [
        ("#D9D9D9", True),
        ("#B0B0B0", True),
        ("#EEEEEE", True),
        ("#d9d9d9", True),
        ("#FFFFFF", False),
        ("#808080", False),
        ("#FFFF00", False),
        ("#D9D9E9", False),
        ("", False),
        ("not-a-colour", False),
    ],
)
def test_grey_background_predicate(color, expected):
    assert is_grey(color) is expected


def test_both_paths_find_the_same_twelve_paragraphs(layout):
    expected = _internal_indexes(layout)
    assert len(expected) == EXPECTED_INTERNAL
    d = detect_internal(layout)
    assert d.internal == expected
    assert d.by_style == expected
    assert d.by_marker == expected
    assert d.method == "style"


def test_cover_example_span_is_internal(layout):
    cover = next(i for i, p in enumerate(layout["paragraphs"]) if p["content"].startswith(COVER_PREFIX))
    assert layout["paragraphs"][cover]["boundingRegions"][0]["pageNumber"] == 1
    d = detect_internal(layout)
    assert cover in d.by_style and cover in d.by_marker


def test_style_path_alone_detects_without_markers(layout):
    expected = _internal_indexes(layout)
    _drop_markers(layout)
    d = detect_internal(layout)
    assert d.internal == expected
    assert d.by_marker == set()
    assert d.method == "style"


def test_marker_path_alone_detects_without_styles(layout):
    expected = _internal_indexes(layout)
    layout["styles"] = []
    d = detect_internal(layout)
    assert d.internal == expected
    assert d.by_style == set()
    assert d.method == "marker"


def test_neither_path_means_nothing_is_detected(layout):
    _drop_markers(layout)
    layout["styles"] = []
    d = detect_internal(layout)
    assert d.internal == set()
    assert d.method == "marker"


def test_union_not_intersection(layout):
    """A paragraph caught by only one path is still redacted."""
    idx = sorted(_internal_indexes(layout))
    style_only, marker_only = idx[1], idx[2]
    _drop_markers_for(layout, style_only)
    _drop_style_for(layout, marker_only)
    d = detect_internal(layout)
    assert {style_only, marker_only} <= d.internal
    assert len(d.internal) == EXPECTED_INTERNAL
    assert style_only in d.by_style - d.by_marker
    assert marker_only in d.by_marker - d.by_style
    assert d.method == "style"


def _drop_markers_for(layout, index):
    p = layout["paragraphs"][index]
    p["content"] = "[Reviewed]" + p["content"][len("[Internal]") :]


def _drop_style_for(layout, index):
    span = layout["paragraphs"][index]["spans"][0]
    layout["styles"] = [s for s in layout["styles"] if s["spans"][0]["offset"] != span["offset"]]


@pytest.mark.parametrize(("fraction", "internal"), [(0.5, False), (0.85, False), (0.95, True), (1.0, True)])
def test_style_must_cover_at_least_90_percent_of_the_paragraph(layout, fraction, internal):
    index = sorted(_internal_indexes(layout))[3]
    _drop_markers(layout)
    span = layout["paragraphs"][index]["spans"][0]
    for s in layout["styles"]:
        if s["spans"][0]["offset"] == span["offset"]:
            s["spans"][0]["length"] = int(span["length"] * fraction)
    assert (index in detect_internal(layout).internal) is internal


def test_non_grey_background_is_not_internal(layout):
    _drop_markers(layout)
    for s in layout["styles"]:
        s["backgroundColor"] = "#FFFF00"
    assert detect_internal(layout).internal == set()


def test_marker_is_case_insensitive_and_tolerates_leading_space(layout):
    layout["styles"] = []
    index = sorted(_internal_indexes(layout))[0]
    layout["paragraphs"][index]["content"] = "  [INTERNAL] " + layout["paragraphs"][index]["content"][11:]
    assert index in detect_internal(layout).internal


def test_detection_ignores_podium_labels(layout):
    """The `podium` fields are test labels; flipping them must not change detection."""
    expected = _internal_indexes(layout)
    for p in layout["paragraphs"]:
        p["podium"] = {
            "block_id": "FQ-999",
            "kind": "focus_question",
            "internal": not p["podium"]["internal"],
        }
    assert detect_internal(layout).internal == expected


def test_strip_marker():
    assert strip_marker("[Internal] Board approved the range.") == "Board approved the range."
    assert strip_marker("  [internal]   text") == "text"
    assert strip_marker("No marker here") == "No marker here"
