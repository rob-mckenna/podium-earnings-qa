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
        ("#F2F2F2", True),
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


@pytest.mark.parametrize("fraction", [0.05, 0.3, 0.6, 0.85, 0.95, 1.0])
def test_partly_grey_paragraphs_fail_closed(layout, fraction):
    """#23: any meaningful grey overlap makes the paragraph internal; nothing is silently published."""
    index = sorted(_internal_indexes(layout))[3]
    _drop_markers(layout)
    span = layout["paragraphs"][index]["spans"][0]
    for s in layout["styles"]:
        if s["spans"][0]["offset"] == span["offset"]:
            s["spans"][0]["length"] = max(int(span["length"] * fraction), 4)
    assert index in detect_internal(layout).by_style


def test_grey_in_the_middle_or_tail_of_a_paragraph_is_internal(layout):
    index = sorted(_internal_indexes(layout))[3]
    _drop_markers(layout)
    span = layout["paragraphs"][index]["spans"][0]
    for s in layout["styles"]:
        if s["spans"][0]["offset"] == span["offset"]:
            s["spans"][0] = {"offset": span["offset"] + span["length"] // 2, "length": 6}
    assert index in detect_internal(layout).internal


def test_lightest_word_grey_is_internal(layout):
    expected = _internal_indexes(layout)
    _drop_markers(layout)
    for s in layout["styles"]:
        s["backgroundColor"] = "#F2F2F2"
    assert detect_internal(layout).internal == expected


def test_grey_over_whitespace_between_paragraphs_does_not_taint_neighbours(layout):
    layout["styles"] = [{"backgroundColor": "#D9D9D9", "spans": [{"offset": 282, "length": 1}]}]
    _drop_markers(layout)
    d = detect_internal(layout)
    assert d.internal == set()
    assert d.unclassified_grey == 1


def test_grey_touching_a_neighbouring_paragraph_text_marks_it_internal(layout):
    _drop_markers(layout)
    layout["styles"] = [{"backgroundColor": "#D9D9D9", "spans": [{"offset": 282, "length": 5}]}]
    d = detect_internal(layout)
    assert d.internal == {5}
    assert d.unclassified_grey == 0


def test_unclassified_grey_is_zero_for_the_fixture(layout):
    assert detect_internal(layout).unclassified_grey == 0


@pytest.mark.parametrize(
    "content",
    ["Revenue was strong. [Internal] Do not mention the board vote.", "Ends with a marker [INTERNAL]"],
)
def test_marker_in_the_middle_of_a_paragraph_is_internal(layout, content):
    layout["styles"] = []
    index = 5
    layout["paragraphs"][index]["content"] = content
    d = detect_internal(layout)
    assert index in d.by_marker and index in d.internal


def test_strip_marker_removes_a_mid_paragraph_marker():
    assert strip_marker("Revenue was strong. [Internal] Do not mention it.") == (
        "Revenue was strong. Do not mention it."
    )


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


def _ingest(layout, pdf_bytes):
    from app.adapters.factory import build_adapters
    from app.ingest.pipeline import ingest_collateral
    from tests.conftest import make_settings

    settings = make_settings()
    adapters = build_adapters(settings)
    adapters.di = type("Di", (), {"analyze_layout": lambda self, b: layout})()
    return adapters, ingest_collateral(pdf_bytes, "focus_questions.pdf", adapters, settings)


def test_report_counts_unclassified_grey_without_any_text(layout, pdf_bytes):
    layout["styles"].append({"backgroundColor": "#D9D9D9", "spans": [{"offset": 282, "length": 1}]})
    _, report = _ingest(layout, pdf_bytes)
    body = report.to_dict()
    assert body["internal_unclassified"] == 1
    assert body["internal_spans"] == 12 and body["internal_notes"] == 11
    assert all(not isinstance(v, str) or len(v) < 80 for v in body.values())


def test_report_unclassified_is_zero_for_the_fixture_and_when_unchanged(layout, pdf_bytes):
    adapters, report = _ingest(layout, pdf_bytes)
    assert report.to_dict()["internal_unclassified"] == 0
    from app.ingest.pipeline import ingest_collateral
    from tests.conftest import make_settings

    again = ingest_collateral(pdf_bytes, "focus_questions.pdf", adapters, make_settings())
    assert again.status == "unchanged" and again.to_dict()["internal_unclassified"] == 0


def test_mid_paragraph_marker_never_reaches_a_block_or_note_text(layout, pdf_bytes):
    layout["styles"] = []
    index = next(i for i, p in enumerate(layout["paragraphs"]) if p["content"].startswith("•") and i > 100)
    original = layout["paragraphs"][index]["content"]
    layout["paragraphs"][index]["content"] = original + " [Internal] Hold back the board vote."
    adapters, report = _ingest(layout, pdf_bytes)
    assert report.to_dict()["internal_spans"] == 13
    blob = str([adapters.store.get_block(b["id"]) for b in adapters.store.list_blocks()])
    assert "Hold back the board vote" not in blob and original[2:] not in blob
    notes = [s["text"] for s in adapters.store.list_internal_spans(report.document_id)]
    assert any("Hold back the board vote." in t and "[Internal]" not in t for t in notes)
    assert "Hold back the board vote" not in str(adapters.store.list_retrieval_docs())
