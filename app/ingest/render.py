"""Page images with pypdfium2 + Pillow (OQ-05).

`full` is the page as rendered. `redacted` is the same raster with every internal-only region painted over by
an opaque box labelled "Internal — hidden". The mask is applied to pixels, so no text layer or vector data of
the internal text survives in the redacted PNG.
"""

from __future__ import annotations

import io
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

import pypdfium2 as pdfium
from PIL import Image, ImageDraw, ImageFont

LABEL = "Internal — hidden"
MASK_COLOR = (0x5A, 0x5A, 0x5A)
LABEL_COLOR = (0xFF, 0xFF, 0xFF)
PAD_PX = 4
_PT_PER_IN = 72.0


@dataclass(frozen=True)
class RenderedPage:
    page_number: int
    width_in: float
    height_in: float
    dpi: int
    full_png: bytes
    redacted_png: bytes


def _png(img: Image.Image) -> bytes:
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def _box(polygon: Sequence[float], dpi: int, size: tuple[int, int]) -> tuple[int, int, int, int]:
    xs, ys = polygon[0::2], polygon[1::2]
    left = max(round(min(xs) * dpi) - PAD_PX, 0)
    top = max(round(min(ys) * dpi) - PAD_PX, 0)
    right = min(round(max(xs) * dpi) + PAD_PX, size[0])
    bottom = min(round(max(ys) * dpi) + PAD_PX, size[1])
    return left, top, right, bottom


def _fit_font(
    draw: ImageDraw.ImageDraw, width: int, height: int
) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    for size in range(24, 5, -1):
        font = ImageFont.load_default(size=size)
        left, top, right, bottom = draw.textbbox((0, 0), LABEL, font=font)
        if right - left <= width - 4 and bottom - top <= height - 2:
            return font
    return ImageFont.load_default(size=6)


def redact_image(img: Image.Image, polygons: Sequence[Sequence[float]], dpi: int) -> Image.Image:
    out = img.convert("RGB")
    draw = ImageDraw.Draw(out)
    for polygon in polygons:
        left, top, right, bottom = _box(polygon, dpi, out.size)
        draw.rectangle((left, top, right - 1, bottom - 1), fill=MASK_COLOR)
        font = _fit_font(draw, right - left, bottom - top)
        x0, t, x1, b = draw.textbbox((0, 0), LABEL, font=font)
        x = left + max((right - left - (x1 - x0)) // 2, 0) - x0
        y = top + max((bottom - top - (b - t)) // 2, 0) - t
        draw.text((x, y), LABEL, fill=LABEL_COLOR, font=font)
    return out


def render_pages(
    pdf_bytes: bytes,
    dpi: int,
    internal_spans: Sequence[Mapping[str, Any]],
    pages: Sequence[int] | None = None,
) -> list[RenderedPage]:
    by_page: dict[int, list[Sequence[float]]] = {}
    for span in internal_spans:
        for region in span["regions"]:
            by_page.setdefault(region["page"], []).append(region["polygon"])
    pdf = pdfium.PdfDocument(pdf_bytes)
    try:
        wanted = list(pages) if pages is not None else list(range(1, len(pdf) + 1))
        rendered: list[RenderedPage] = []
        for number in wanted:
            page = pdf[number - 1]
            try:
                width_pt, height_pt = page.get_size()
                full = page.render(scale=dpi / _PT_PER_IN).to_pil().convert("RGB")
            finally:
                page.close()
            full_png = _png(full)
            polygons = by_page.get(number)
            redacted_png = _png(redact_image(full, polygons, dpi)) if polygons else full_png
            rendered.append(
                RenderedPage(
                    page_number=number,
                    width_in=round(width_pt / _PT_PER_IN, 4),
                    height_in=round(height_pt / _PT_PER_IN, 4),
                    dpi=dpi,
                    full_png=full_png,
                    redacted_png=redacted_png,
                )
            )
        return rendered
    finally:
        pdf.close()
