"""Page rendering (pypdfium2 + Pillow) and the redacted variant."""

import io
from collections import defaultdict

import pytest
from PIL import Image

from app.ingest.render import render_pages
from tests.imagecheck import assert_only_masks_differ, assert_region_redacted, dark_pixels


def _by_page(internal_paragraphs):
    pages = defaultdict(list)
    for p in internal_paragraphs:
        pages[p["page"]].append(p["polygon"])
    return pages


def _spans(internal_paragraphs):
    return [{"regions": [{"page": p["page"], "polygon": p["polygon"]}]} for p in internal_paragraphs]


def test_every_internal_polygon_is_masked_in_the_stored_redacted_images(ingested, internal_paragraphs):
    adapters, report = ingested
    pages = _by_page(internal_paragraphs)
    assert sum(len(v) for v in pages.values()) == 12
    for n, polygons in pages.items():
        full = adapters.store.get_page_image(report.document_id, n, "full")
        red = adapters.store.get_page_image(report.document_id, n, "redacted")
        for polygon in polygons:
            # Teeth: the internal text really is visible in the full variant.
            assert dark_pixels(full["png"], polygon, full["dpi"]) > 50, (n, polygon)
        assert_region_redacted(red["png"], polygons, red["dpi"])
        assert_only_masks_differ(full["png"], red["png"], polygons, red["dpi"])


def test_full_variant_fails_the_redaction_check(ingested, internal_paragraphs):
    adapters, report = ingested
    p = internal_paragraphs[1]
    full = adapters.store.get_page_image(report.document_id, p["page"], "full")
    with pytest.raises(AssertionError):
        assert_region_redacted(full["png"], [p["polygon"]], full["dpi"])


def test_pages_without_internal_text_are_identical_in_both_variants(pdf_bytes):
    pages = render_pages(pdf_bytes, 72, [], pages=[2, 3])
    assert [p.page_number for p in pages] == [2, 3]
    assert all(p.full_png == p.redacted_png for p in pages)


def test_render_honours_dpi_and_reports_page_size(pdf_bytes, internal_paragraphs):
    (page,) = render_pages(pdf_bytes, 72, _spans(internal_paragraphs), pages=[20])
    assert (page.width_in, page.height_in, page.dpi) == (11.0, 8.5, 72)
    assert Image.open(io.BytesIO(page.full_png)).size == (792, 612)
    (page,) = render_pages(pdf_bytes, 110, _spans(internal_paragraphs), pages=[20])
    assert Image.open(io.BytesIO(page.redacted_png)).size == (1210, 935)


def test_mask_scales_with_dpi(pdf_bytes, internal_paragraphs):
    polygons = _by_page(internal_paragraphs)[20]
    (page,) = render_pages(pdf_bytes, 72, _spans(internal_paragraphs), pages=[20])
    assert_region_redacted(page.redacted_png, polygons, 72)
    assert_only_masks_differ(page.full_png, page.redacted_png, polygons, 72)
