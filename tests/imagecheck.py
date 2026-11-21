"""Pixel helpers for the redaction tests (OQ-05): the mask is painted on the raster inside the DI polygons."""

import io

from PIL import Image, ImageChops

BOX = 0x5A  # solid redaction colour #5A5A5A
PAD = 4
DARK = 0x40


def px_box(polygon, dpi, pad=0, size=None):
    xs, ys = polygon[0::2], polygon[1::2]
    box = [min(xs) * dpi - pad, min(ys) * dpi - pad, max(xs) * dpi + pad, max(ys) * dpi + pad]
    left, top, right, bottom = (round(v) for v in box)
    if size:
        left, top = max(left, 0), max(top, 0)
        right, bottom = min(right, size[0]), min(bottom, size[1])
    return left, top, right, bottom


def _pixels(img: Image.Image, box):
    raw = img.convert("RGB").crop(box).tobytes()
    return [tuple(raw[i : i + 3]) for i in range(0, len(raw), 3)]


def dark_pixels(png: bytes, polygon, dpi) -> int:
    img = Image.open(io.BytesIO(png))
    return sum(1 for r, g, b in _pixels(img, px_box(polygon, dpi, 0, img.size)) if max(r, g, b) < DARK)


def assert_region_redacted(png: bytes, polygons, dpi):
    """Each internal polygon (plus padding) holds only neutral grey no darker than the box, plus the label."""
    img = Image.open(io.BytesIO(png)).convert("RGB")
    for polygon in polygons:
        box = px_box(polygon, dpi, PAD, img.size)
        pixels = _pixels(img, box)
        assert all(r == g == b and r >= BOX for r, g, b in pixels), f"unmasked pixels inside {polygon}"
        solid = sum(1 for p in pixels if p == (BOX, BOX, BOX))
        assert solid / len(pixels) > 0.5, f"mask is not solid inside {polygon}"
        assert sum(1 for r, _, _ in pixels if r >= 0xF0) >= 20, (
            f"missing 'Internal - hidden' label in {polygon}"
        )


def assert_only_masks_differ(full_png: bytes, redacted_png: bytes, polygons, dpi):
    """Outside the padded internal polygons the redacted page is pixel-identical to the full page."""
    full = Image.open(io.BytesIO(full_png)).convert("RGB")
    red = Image.open(io.BytesIO(redacted_png)).convert("RGB")
    assert full.size == red.size
    diff = ImageChops.difference(full, red).convert("L").point(lambda v: 255 if v else 0)
    keep = Image.new("L", full.size, 255)
    for polygon in polygons:
        keep.paste(0, px_box(polygon, dpi, PAD, full.size))
    outside = ImageChops.multiply(diff, keep)
    assert outside.getbbox() is None, f"redacted differs from full outside the masks at {outside.getbbox()}"
