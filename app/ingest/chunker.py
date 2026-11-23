"""Structure-aware chunker: DI layout -> approved blocks (SQUAD_BOOTSTRAP.md 3.2).

Works only from paragraph text, roles and geometry. The `podium` test labels in the layout are never read.
Internal-only paragraphs are returned separately in `internal_spans` and never placed in a block.
"""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

from app.ingest.redact import InternalDetection, strip_marker

_FURNITURE_ROLES = {"pageHeader", "pageFooter", "pageNumber"}


class IngestError(ValueError):
    """The collateral cannot be chunked as approved; the message names the element, never body text."""


_FURNITURE_TEXT = {"continued on next page", "return to index"}
_FURNITURE_RE = re.compile(r"^(©.*|page\s+\d+)$", re.IGNORECASE)
# DI reads the middle dot as "." or "·" and may label a heading sectionHeading, title or nothing.
_HEADING_RE = re.compile(r"^(FQ-[A-Z0-9]+(?:-[A-Z0-9]+)*)\s*[·•.]\s+(.+?)(?:\s+\((\d+) of (\d+)\))?$")
# A placemat topic line ends with its page reference; it is a link even when written with a heading separator.
_PAGE_REF_END_RE = re.compile(r"\(p\.\s*\d+\)\s*$")
_PLACEMAT_TITLE_RE = re.compile(r"^Executive placemat\s*[—–\-]\s*")
_PRESSED_RE = re.compile(r"^If pressed on (.+?):$")
_LINK_RE = re.compile(r"(FQ-[A-Z0-9]+(?:-[A-Z0-9]+)*)\b[^\n]*?\(p\.\s*(\d+)\)")
_REDIRECT_RE = re.compile(r"^FQ-R\d+$")
_BULLET_RE = re.compile(r"^(?:[•\u2022\u00b7\u2219▪*\-]\s*|\.\s+)")
_FIELD_RE = re.compile(r"(?:^|\s)(Section|Speaker|Q):\s*")


@dataclass
class ChunkResult:
    blocks: list[dict[str, Any]] = field(default_factory=list)
    provenance: dict[str, list[int]] = field(default_factory=dict)
    internal_spans: list[dict[str, Any]] = field(default_factory=list)


def _is_furniture(p: Mapping[str, Any]) -> bool:
    text = p["content"].strip()
    return (
        p.get("role") in _FURNITURE_ROLES
        or text.lower() in _FURNITURE_TEXT
        or bool(_FURNITURE_RE.match(text))
    )


def _regions(p: Mapping[str, Any]) -> list[tuple[int, list[float]]]:
    """Every bounding region of a paragraph (DI emits several when one continues onto another page)."""
    return [(r["pageNumber"], list(r["polygon"])) for r in p["boundingRegions"]]


def content_hash(block: Mapping[str, Any]) -> str:
    keys = ("id", "parent_id", "kind", "section", "topic", "executive_id", "speaker", "question")
    keys += ("trigger", "answer_bullets", "links")
    payload = {k: block.get(k) for k in keys}
    return hashlib.sha256(json.dumps(payload, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def chunk_layout(
    layout: Mapping[str, Any], detection: InternalDetection, executives: Sequence[Mapping[str, Any]]
) -> ChunkResult:
    by_label = {e["label"]: e for e in executives}
    paragraphs = layout["paragraphs"]
    result = ChunkResult()
    members: dict[str, list[int]] = {}
    pages: dict[str, set[int]] = {}

    def new_block(**fields: Any) -> dict[str, Any]:
        block = {
            "id": None,
            "parent_id": None,
            "kind": None,
            "section": None,
            "topic": None,
            "executive_id": None,
            "speaker": None,
            "question": None,
            "trigger": None,
            "answer_bullets": [],
            "pages": [],
            "regions": [],
            "placemat_ref": None,
            "links": None,
            **fields,
        }
        result.blocks.append(block)
        members[block["id"]] = []
        pages[block["id"]] = set()
        return block

    def add(block: Mapping[str, Any], index: int) -> None:
        members[block["id"]].append(index)
        pages[block["id"]].update(page for page, _ in _regions(paragraphs[index]))

    parent: dict[str, Any] | None = None
    current: dict[str, Any] | None = None
    placemat: dict[str, Any] | None = None
    pm_mode: str | None = None
    pm_subtitle_pending = False
    pressed_count: dict[str, int] = {}
    after_question = False

    for i, p in enumerate(paragraphs):
        text = p["content"].strip()
        if i in detection.internal:
            owner = parent["id"] if parent is not None and placemat is None else None
            result.internal_spans.append(
                {
                    "paragraph_index": i,
                    "block_id": owner,
                    "text": strip_marker(text),
                    "regions": [{"page": page, "polygon": polygon} for page, polygon in _regions(p)],
                    "detected_by": "both"
                    if i in detection.by_style and i in detection.by_marker
                    else ("style" if i in detection.by_style else "marker"),
                }
            )
            continue
        if _is_furniture(p):
            continue

        title = _PLACEMAT_TITLE_RE.match(text)
        if title:
            rest = text[title.end() :]
            label = next((lb for lb in sorted(by_label, key=len, reverse=True) if rest.startswith(lb)), None)
            if label is None:
                raise IngestError(
                    f"placemat title names an executive label not found in executives.json: {rest!r}"
                )
            subtitle = rest[len(label) :].strip()
            ex = by_label[label]
            placemat = new_block(
                id=ex["placemat_id"], kind="placemat", executive_id=ex["id"], speaker=ex["label"], links=[]
            )
            parent = current = None
            pm_mode, pm_subtitle_pending = None, not subtitle
            if subtitle:
                placemat["topic"] = subtitle
            add(placemat, i)
            continue

        heading = _HEADING_RE.match(text) if len(text) <= 160 and not _PAGE_REF_END_RE.search(text) else None
        if heading:
            block_id, topic, part = heading.group(1), heading.group(2), heading.group(3)
            placemat = None
            if part and int(part) > 1 and parent is not None and parent["id"] == block_id:
                current = parent
            else:
                kind = "redirect" if _REDIRECT_RE.match(block_id) else "focus_question"
                parent = current = new_block(id=block_id, kind=kind, topic=topic)
                pressed_count[block_id] = 0
                after_question = False
            add(parent, i)
            continue

        if placemat is not None:
            add(placemat, i)
            if pm_subtitle_pending and not text.lower().startswith(("key messages", "topics")):
                placemat["topic"] = text
                pm_subtitle_pending = False
            elif text.lower().startswith("key messages"):
                pm_mode = "messages"
            elif text.lower().startswith("topics"):
                pm_mode = "links"
            elif pm_mode == "messages":
                placemat["answer_bullets"].append(_BULLET_RE.sub("", text))
            elif pm_mode == "links":
                for m in _LINK_RE.finditer(text):
                    placemat["links"].append({"focus_question_id": m.group(1), "page": int(m.group(2))})
            continue

        if parent is None or current is None:
            continue

        pressed = _PRESSED_RE.match(text)
        if pressed:
            pressed_count[parent["id"]] += 1
            child_id = f"{parent['id']}-P{pressed_count[parent['id']]}"
            current = new_block(
                id=child_id,
                parent_id=parent["id"],
                kind="if_pressed",
                trigger=pressed.group(1),
                section=parent["section"],
                topic=parent["topic"],
                executive_id=parent["executive_id"],
                speaker=parent["speaker"],
                placemat_ref=parent["placemat_ref"],
            )
            add(current, i)
        elif current is parent and (fields := _header_fields(text)):
            if "Section" in fields:
                parent["section"] = fields["Section"]
            if "Speaker" in fields:
                _set_speaker(parent, fields["Speaker"], by_label)
            if "Q" in fields:
                parent["question"] = fields["Q"]
                after_question = True
            add(parent, i)
        elif current is parent and after_question and text == "Approved answer":
            add(parent, i)
        elif _BULLET_RE.match(text):
            current["answer_bullets"].append(_BULLET_RE.sub("", text))
            add(current, i)

    for block in result.blocks:
        _finish(block, members[block["id"]], pages[block["id"]], paragraphs, detection)
        result.provenance[block["id"]] = members[block["id"]]
    _inherit_children(result.blocks)
    for block in result.blocks:
        block["content_hash"] = content_hash(block)
    return result


def _header_fields(text: str) -> dict[str, str]:
    """`Section:`, `Speaker:` and `Q:` fields; DI may put several in one paragraph."""
    if not text.startswith(("Section:", "Speaker:", "Q:")):
        return {}
    parts = _FIELD_RE.split(text)
    return {parts[n]: parts[n + 1].strip() for n in range(1, len(parts) - 1, 2)}


def _set_speaker(parent: dict[str, Any], label: str, by_label: Mapping[str, Mapping[str, Any]]) -> None:
    parent["speaker"] = label.strip()
    ex = by_label.get(parent["speaker"])
    parent["executive_id"] = ex["id"] if ex else None
    parent["placemat_ref"] = ex["placemat_id"] if ex else None


def _finish(
    block: dict[str, Any],
    indexes: list[int],
    page_set: set[int],
    paragraphs: Sequence[Mapping[str, Any]],
    detection: InternalDetection,
) -> None:
    block["pages"] = sorted(page_set)
    boxes: dict[int, list[float]] = {}
    for i in indexes:
        for page, poly in _regions(paragraphs[i]):
            xs, ys = poly[0::2], poly[1::2]
            box = boxes.setdefault(page, [min(xs), min(ys), max(xs), max(ys)])
            box[:] = [min(box[0], *xs), min(box[1], *ys), max(box[2], *xs), max(box[3], *ys)]
    block["regions"] = [
        {"page": pg, "polygon": [x0, y0, x1, y0, x1, y1, x0, y1]}
        for pg, (x0, y0, x1, y1) in sorted(boxes.items())
    ]
    if block["kind"] == "placemat":
        block["placemat_ref"] = None


def _inherit_children(blocks: list[dict[str, Any]]) -> None:
    parents = {b["id"]: b for b in blocks if b["parent_id"] is None}
    for b in blocks:
        if b["parent_id"]:
            src = parents[b["parent_id"]]
            for key in ("section", "speaker", "executive_id", "topic", "placemat_ref"):
                b[key] = src[key]
