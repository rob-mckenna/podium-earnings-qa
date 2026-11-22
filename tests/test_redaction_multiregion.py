"""Issue #22: a paragraph with several bounding regions (it continues onto another page) is redacted on
every page, and block highlight regions cover every region of every member paragraph."""

import copy

import pytest

from app.adapters.factory import build_adapters
from app.ingest.chunker import chunk_layout
from app.ingest.pipeline import ingest_collateral
from app.ingest.redact import detect_internal
from app.ingest.render import render_pages
from tests.conftest import make_settings
from tests.imagecheck import assert_only_masks_differ, assert_region_redacted, dark_pixels

DPI = 110


def _body_bullet_elsewhere(layout, avoid_page):
    """A body bullet on another page, whose polygon is full of real text in the `full` raster."""
    for p in layout["paragraphs"]:
        region = p["boundingRegions"][0]
        if (
            p["content"].startswith("•")
            and not p["content"].startswith("[Internal]")
            and region["pageNumber"] != avoid_page
            and region["pageNumber"] > 8
        ):
            return region
    raise AssertionError("fixture has no suitable bullet")


@pytest.fixture
def two_region_layout(layout_json):
    """First block-attached internal paragraph, extended with a second region on a different page."""
    layout = copy.deepcopy(layout_json)
    index = next(
        i
        for i, p in enumerate(layout["paragraphs"])
        if p["content"].startswith("[Internal]") and p["boundingRegions"][0]["pageNumber"] > 8
    )
    paragraph = layout["paragraphs"][index]
    first = paragraph["boundingRegions"][0]
    second = copy.deepcopy(_body_bullet_elsewhere(layout, first["pageNumber"]))
    paragraph["boundingRegions"].append(second)
    return layout, index, first, second


def _chunk(layout, executives):
    return chunk_layout(layout, detect_internal(layout), executives)


def test_internal_span_lists_every_region_with_one_text_entry(two_region_layout, executives):
    layout, index, first, second = two_region_layout
    spans = [s for s in _chunk(layout, executives).internal_spans if s["paragraph_index"] == index]
    assert len(spans) == 1
    assert spans[0]["regions"] == [
        {"page": first["pageNumber"], "polygon": first["polygon"]},
        {"page": second["pageNumber"], "polygon": second["polygon"]},
    ]


def test_block_regions_include_every_bounding_region_of_member_paragraphs(layout_json, executives):
    layout = copy.deepcopy(layout_json)
    result = _chunk(layout, executives)
    block = next(b for b in result.blocks if b["kind"] == "focus_question" and len(b["pages"]) == 1)
    member = next(i for i in result.provenance[block["id"]] if layout["paragraphs"][i]["content"][:1] == "•")
    extra_page = block["pages"][0] + 2
    layout["paragraphs"][member]["boundingRegions"].append(
        {"pageNumber": extra_page, "polygon": [1.0, 1.0, 2.0, 1.0, 2.0, 1.5, 1.0, 1.5]}
    )
    again = {b["id"]: b for b in _chunk(layout, executives).blocks}[block["id"]]
    assert extra_page in again["pages"]
    assert {r["page"] for r in again["regions"]} == set(again["pages"])


def test_redacted_images_are_masked_inside_both_regions(two_region_layout, executives, pdf_bytes):
    layout, index, first, second = two_region_layout
    result = _chunk(layout, executives)
    pages = [first["pageNumber"], second["pageNumber"]]
    rendered = {p.page_number: p for p in render_pages(pdf_bytes, DPI, result.internal_spans, pages=pages)}
    for region in (first, second):
        page = rendered[region["pageNumber"]]
        assert dark_pixels(page.full_png, region["polygon"], DPI) > 50  # `full` still shows text there
        assert_region_redacted(page.redacted_png, [region["polygon"]], DPI)
        polygons = [
            r["polygon"]
            for s in result.internal_spans
            for r in s["regions"]
            if r["page"] == region["pageNumber"]
        ]
        assert_only_masks_differ(page.full_png, page.redacted_png, polygons, DPI)


def test_ingest_stores_masked_second_page_and_one_internal_note(two_region_layout, pdf_bytes):
    layout, index, first, second = two_region_layout
    settings = make_settings()
    adapters = build_adapters(settings)
    adapters.di = type("Di", (), {"analyze_layout": lambda self, b: copy.deepcopy(layout)})()
    report = ingest_collateral(pdf_bytes, "focus_questions.pdf", adapters, settings)
    red = adapters.store.get_page_image(report.document_id, second["pageNumber"], "redacted")
    assert_region_redacted(red["png"], [second["polygon"]], red["dpi"])
    spans = adapters.store.list_internal_spans(report.document_id)
    assert len(spans) == 12 and report.internal_notes == 11
    text = layout["paragraphs"][index]["content"].removeprefix("[Internal]").strip()
    notes = [
        n
        for b in adapters.store.list_blocks()
        for n in adapters.store.get_block(b["id"], True)["internal_notes"]
    ]
    assert notes.count(text) == 1
