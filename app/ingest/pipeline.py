"""Collateral ingestion: PDF, Document Intelligence, detection, chunker, store (idempotent by sha256)."""

from __future__ import annotations

import hashlib
import json
import logging
from dataclasses import dataclass
from typing import Any

from app.adapters.factory import Adapters
from app.config import Settings
from app.index_sync import sync_index_or_raise
from app.ingest.chunker import chunk_layout
from app.ingest.redact import detect_internal, orphan_regions
from app.ingest.render import render_pages
from app.ingest.search_docs import build_search_documents

log = logging.getLogger(__name__)
_KINDS = ("focus_question", "redirect", "if_pressed", "placemat")


@dataclass(frozen=True)
class IngestReport:
    status: str  # "ingested" | "unchanged"
    document_id: int
    version: int
    sha256: str
    page_count: int
    internal_detection: str
    block_counts: dict[str, int]
    internal_spans: int
    internal_notes: int
    internal_unclassified: int = 0

    def to_dict(self) -> dict[str, Any]:
        """Counts and metadata only; never any collateral text."""
        return {
            "status": self.status,
            "document_id": self.document_id,
            "version": self.version,
            "sha256": self.sha256,
            "page_count": self.page_count,
            "internal_detection": self.internal_detection,
            "blocks": {**self.block_counts, "total": sum(self.block_counts.values())},
            "internal_spans": self.internal_spans,
            "internal_notes": self.internal_notes,
            "internal_unclassified": self.internal_unclassified,
        }


def _report(status: str, doc: dict[str, Any], adapters: Adapters) -> IngestReport:
    store = adapters.store
    blocks = store.list_blocks()
    spans = store.list_internal_spans(doc["id"])
    return IngestReport(
        status=status,
        document_id=doc["id"],
        version=doc["version"],
        sha256=doc["sha256"],
        page_count=doc["page_count"],
        internal_detection=doc["internal_detection"],
        block_counts={k: sum(1 for b in blocks if b["kind"] == k) for k in _KINDS},
        internal_spans=sum(1 for s in spans if s.get("paragraph_index") is not None),
        internal_notes=sum(1 for s in spans if s.get("block_id")),
        internal_unclassified=doc.get("internal_unclassified", 0),
    )


def _decompose_key_points(adapters: Adapters, blocks, prior_hashes: dict[str, str | None]) -> None:
    """Key points per focus question, extracted from approved bullets only. A block whose content is
    unchanged keeps its stored (possibly IR-reviewed) key points; a changed or new block is re-extracted."""
    for block in blocks:
        if block["kind"] != "focus_question":
            continue
        unchanged = prior_hashes.get(block["id"]) == block.get("content_hash")
        if unchanged and adapters.store.list_key_points(block["id"]):
            continue
        try:
            extracted = adapters.keypoints.extract(block["id"], block["answer_bullets"])
        except Exception as exc:  # noqa: BLE001 - one bad model response must not fail the whole ingest
            log.warning("key-point extraction skipped for %s (%s)", block["id"], type(exc).__name__)
            extracted = []  # the card then reports "key points unavailable" instead of grading stale ones
        adapters.store.replace_key_points(block["id"], extracted)


def ingest_collateral(
    pdf_bytes: bytes, filename: str, adapters: Adapters, settings: Settings, *, force: bool = False
) -> IngestReport:
    digest = hashlib.sha256(pdf_bytes).hexdigest()
    current = adapters.store.get_current_document()
    if not force and current is not None and current["sha256"] == digest:
        # The store is current, but an earlier sync may have failed after it was saved: re-sync (idempotent)
        # so a retry never reports "unchanged" over a stale index.
        sync_index_or_raise(adapters)
        return _report("unchanged", current, adapters)

    layout = adapters.di.analyze_layout(pdf_bytes)
    detection = detect_internal(layout)
    if detection.unclassified_grey:
        log.warning(
            "grey style spans overlap no paragraph text", extra={"count": detection.unclassified_grey}
        )
    if detection.unrecognised_colours:
        log.warning(
            "background colours in an unrecognised format: %d (not treated as grey)",
            detection.unrecognised_colours,
        )
    executives = json.loads((settings.data_path / "executives.json").read_text(encoding="utf-8"))
    chunks = chunk_layout(layout, detection, executives)
    chunks.internal_spans.extend(
        {"paragraph_index": None, "block_id": None, "text": "", "regions": [r], "detected_by": "style"}
        for r in orphan_regions(layout, detection.orphan_spans)
    )

    pages = render_pages(pdf_bytes, settings.page_image_dpi, chunks.internal_spans)
    search_docs = build_search_documents(chunks.blocks)
    vectors = adapters.embedder.embed([d["text"] for d in search_docs])
    retrieval_docs = [{**d, "embedding": v} for d, v in zip(search_docs, vectors, strict=True)]

    prior_hashes = {b["id"]: b.get("content_hash") for b in adapters.store.list_blocks(kind="focus_question")}

    doc = adapters.store.save_document(
        meta={
            "sha256": digest,
            "filename": filename,
            "page_count": len(pages),
            "internal_detection": detection.method,
            "internal_unclassified": detection.unclassified_grey,
            "di_model": f"{layout.get('modelId', 'unknown')}@{layout.get('apiVersion', 'unknown')}",
        },
        pdf_bytes=pdf_bytes,
        pages=[
            {
                "page": p.page_number,
                "width_in": p.width_in,
                "height_in": p.height_in,
                "dpi": p.dpi,
                "full_png": p.full_png,
                "redacted_png": p.redacted_png,
            }
            for p in pages
        ],
        blocks=chunks.blocks,
        internal_spans=chunks.internal_spans,
        retrieval_docs=retrieval_docs,
    )
    _decompose_key_points(adapters, chunks.blocks, prior_hashes)
    report = _report("ingested", doc, adapters)
    sync_index_or_raise(adapters)
    log.info("collateral ingested", extra={"document_id": doc["id"], "version": doc["version"]})
    return report
