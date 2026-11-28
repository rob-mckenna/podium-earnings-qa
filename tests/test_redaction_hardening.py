"""Security findings 1, 3, 4, 5 on PR #28: grey outside every paragraph is masked, marker variants and grey
colour forms are recognised, and marker stripping handles several markers."""

import copy

import pytest

from app.adapters.factory import build_adapters
from app.ingest.pipeline import ingest_collateral
from app.ingest.redact import contains_internal, detect_internal, has_marker, is_grey, strip_marker
from tests.conftest import make_settings
from tests.imagecheck import assert_region_redacted, dark_pixels

DPI = 110
GAP = 282  # whitespace between two paragraphs on page 1 (offset in the fixture's `content`)


@pytest.mark.parametrize(
    "text",
    [
        "[Internal only] Hold the vote.",
        "[INTERNAL] Hold the vote.",
        "Revenue held. [Internal use only] Hold the vote.",
        "[ internal - do not share ] Hold the vote.",
        "Revenue held. [Internal: IR only] Hold the vote.",
        # #30 NB4: slash separators and more than four trailing words
        "[Internal/IR only] Hold the vote.",
        "Revenue held. [Internal / do not share] Hold the vote.",
        "[Internal use only do not share] Hold the vote.",
        "[Internal - IR team only, do not distribute externally] Hold the vote.",
        "Revenue held / [Internal] Hold the vote.",
        "[Internal]/ Hold the vote.",
    ],
)
def test_marker_variants_are_detected(text):
    assert has_marker(text)
    assert "nternal" not in strip_marker(text).replace("Internal", "", 0) or "[" not in strip_marker(text)
    assert "[" not in strip_marker(text) and "Hold the vote." in strip_marker(text)


@pytest.mark.parametrize(
    "text",
    [
        "Our internal controls improved.",
        "Internal audit found no issues.",
        "The internal rate of return was 12%.",
        "See note [1] for internal revenue detail.",
        "[Reviewed] Approved language.",
    ],
)
def test_ordinary_use_of_the_word_internal_is_not_a_marker(text):
    assert not has_marker(text)
    assert strip_marker(text) == text


@pytest.mark.parametrize(
    "text",
    [
        "[Internal] Hold the vote.",
        "Hold the vote. [internal]",
        "Hold [INTERNAL] the vote.",
        "[ Internal ] Hold the vote.",
        "[\tinternal only\t] Hold the vote.",
        "[Internal/IR only] Hold the vote.",
        # #128: a marker split across lines, fullwidth and other lookalike brackets, zero-width characters
        "[Internal\n] Hold the vote.",
        "[\nInternal]\nHold the vote.",
        "[Internal\r\nonly] Hold the vote.",
        "\uff3bInternal\uff3d Hold the vote.",
        "\u3010Internal\u3011 Hold the vote.",
        "\u27e6Internal\u27e7 Hold the vote.",
        "\u3014Internal\u3015 Hold the vote.",
        "\ufe5dInternal\ufe5e Hold the vote.",
        "[\u200bInternal\u200d] Hold the vote.",
        "\uff3b\uff29\uff4e\uff54\uff45\uff52\uff4e\uff41\uff4c\uff3d Hold the vote.",
        # fails closed on an opener that never closes (or closes beyond the detector's 80 characters)
        "[Internal - hold the vote",
        "[Internal " + "x" * 120 + "] Hold the vote.",
    ],
)
def test_internal_text_is_found_in_free_text_near_misses(text):
    assert contains_internal(text)


@pytest.mark.parametrize(
    "text",
    [
        "Our internal controls improved.",
        "Internal audit found no issues.",
        "Internally, we track the internal rate of return.",
        "See note [1] for internal revenue detail.",
        "[International] guidance is unchanged.",
        "[Reviewed] Approved language.",
        "(Internal) estimates are not shared.",
    ],
)
def test_ordinary_use_of_the_word_internal_is_not_internal_text(text):
    assert not contains_internal(text)


def test_internal_text_is_found_anywhere_in_a_nested_record():
    assert not contains_internal({"id": "REM-1", "keywords": ["mbr"], "n": 3, "flag": True, "x": None})
    assert contains_internal({"id": "REM-1", "keywords": ["mbr", "[Internal] floor"], "n": 3})
    assert contains_internal({"id": "REM-1", "meta": {"notes": ("ok", "\uff3binternal\uff3d")}})


def test_strip_marker_handles_two_markers():
    assert strip_marker("Keep. [Internal] drop one [INTERNAL only] drop two.") == "Keep. drop one drop two."
    assert strip_marker("[Internal][Internal] Both gone.") == "Both gone."


@pytest.mark.parametrize(
    "color",
    [
        "#ddd",
        "#DDD",
        "#D9D9D9",
        "#d9d9d9ff",
        "D9D9D9",
        "rgb(217,217,217)",
        "rgb(217, 217, 217)",
        "RGB(217 217 217)",
        "rgba(217,217,217,1)",
        "rgb(85%, 85%, 85%)",
        "lightgray",
        "LightGrey",
        "silver",
        "gainsboro",
        # #30 NB3: 8-digit ARGB (alpha first), as Office and some DI versions emit it
        "FFD9D9D9",
        "#FFBFBFBF",
        "#ffd9d9d9",
        "#FFF2F2F2",
    ],
)
def test_grey_colour_forms(color):
    assert is_grey(color)


@pytest.mark.parametrize(
    "color",
    [
        "#fff",
        "#ff0",
        "#808080ff",
        "#FF808080",
        "#FFFFFFFF",
        "#FFFFFF00",
        "rgb(255,255,0)",
        "rgb(217,217,230)",
        "rgb(300,300,300)",
        "rgb(217,217)",
        "gray",
        "dimgray",
        "white",
        "yellow",
        None,
        "transparent",
    ],
)
def test_non_grey_colour_forms(color):
    assert not is_grey(color)


def test_every_grey_form_marks_the_fixture_paragraphs(layout):
    expected = {i for i, p in enumerate(layout["paragraphs"]) if p["content"].startswith("[Internal]")}
    for p in layout["paragraphs"]:
        if p["content"].startswith("[Internal]"):
            p["content"] = "[Reviewed]" + p["content"][10:]
    for form in ("#ddd", "rgb(217,217,217)", "lightgray", "FFD9D9D9"):
        for s in layout["styles"]:
            s["backgroundColor"] = form
        assert detect_internal(layout).internal == expected


def test_unrecognised_background_colours_are_counted_never_reported_with_text(layout):
    """#30 NB3: a colour format the parser cannot read is counted so it can be investigated."""
    assert detect_internal(layout).unrecognised_colours == 0
    layout["styles"].append({"backgroundColor": "hsl(0, 0%, 85%)", "spans": [{"offset": 0, "length": 5}]})
    for named in ("transparent", "yellow", "Yellow", "brightGreen", "darkYellow", "turquoise", "pink", "red"):
        layout["styles"].append({"backgroundColor": named, "spans": [{"offset": 0, "length": 5}]})
    assert detect_internal(layout).unrecognised_colours == 1


def _gap_layout(layout):
    layout["styles"] = [{"backgroundColor": "#D9D9D9", "spans": [{"offset": GAP, "length": 1}]}]
    for p in layout["paragraphs"]:
        if p["content"].startswith("[Internal]"):
            p["content"] = "[Reviewed]" + p["content"][10:]
    return layout


def _page_one_region(layout):
    return next(
        p["boundingRegions"][0]
        for p in layout["paragraphs"]
        if p["boundingRegions"][0]["pageNumber"] == 1 and p["content"] == "Contoso Health"
    )


def _ingest(layout, pdf_bytes):
    settings = make_settings()
    adapters = build_adapters(settings)
    adapters.di = type("Di", (), {"analyze_layout": lambda self, b: copy.deepcopy(layout)})()
    return adapters, ingest_collateral(pdf_bytes, "focus_questions.pdf", adapters, settings)


def test_grey_outside_every_paragraph_is_masked_where_the_word_sits(layout, pdf_bytes):
    layout = _gap_layout(layout)
    region = _page_one_region(layout)
    layout["pages"][0]["words"] = [
        {"content": " ", "polygon": region["polygon"], "span": {"offset": GAP, "length": 1}}
    ]
    adapters, report = _ingest(layout, pdf_bytes)
    full = adapters.store.get_page_image(report.document_id, 1, "full")
    red = adapters.store.get_page_image(report.document_id, 1, "redacted")
    assert dark_pixels(full["png"], region["polygon"], DPI) > 50
    assert_region_redacted(red["png"], [region["polygon"]], red["dpi"])
    assert report.to_dict()["internal_unclassified"] == 1


def test_grey_outside_every_paragraph_without_geometry_masks_the_whole_page(layout, pdf_bytes):
    layout = _gap_layout(layout)
    adapters, report = _ingest(layout, pdf_bytes)
    red = adapters.store.get_page_image(report.document_id, 1, "redacted")
    page = layout["pages"][0]
    whole = [0, 0, page["width"], 0, page["width"], page["height"], 0, page["height"]]
    assert_region_redacted(red["png"], [whole], red["dpi"])
    other = adapters.store.get_page_image(report.document_id, 2, "redacted")
    full2 = adapters.store.get_page_image(report.document_id, 2, "full")
    assert other["png"] == full2["png"]


def test_unclassified_regions_are_persisted_with_no_block_and_no_text(layout, pdf_bytes):
    layout = _gap_layout(layout)
    adapters, report = _ingest(layout, pdf_bytes)
    spans = adapters.store.list_internal_spans(report.document_id)
    orphans = [s for s in spans if s["paragraph_index"] is None]
    assert len(orphans) == 1
    assert orphans[0]["block_id"] is None and orphans[0]["text"] == ""
    assert orphans[0]["regions"] and orphans[0]["regions"][0]["page"] == 1
    body = report.to_dict()
    assert body["internal_spans"] == 0 and body["internal_notes"] == 0


def test_page_with_no_grey_outside_paragraphs_is_unchanged(layout, pdf_bytes):
    adapters, report = _ingest(layout, pdf_bytes)
    spans = adapters.store.list_internal_spans(report.document_id)
    assert all(s["paragraph_index"] is not None for s in spans) and len(spans) == 12
    assert report.to_dict()["internal_unclassified"] == 0
