"""Seed reference data (idempotent): IR rules, reminders, personas, executives, synonym groups, question
variants, plus the variant retrieval docs and the search index. Run `python -m app.ingest` first so the
variants can attach to approved blocks. Output is counts only.
"""

from __future__ import annotations

import csv
import json
import sys
from pathlib import Path
from typing import Any

from app.adapters.factory import Adapters, build_adapters
from app.config import Settings, get_settings
from app.index_sync import sync_index_or_raise

_JSON_TABLES = {
    "ir_rule": "ir_rules.json",
    "reminder": "reminders.json",
    "executive": "executives.json",
    "analyst_persona": "analyst_personas.json",
}


def ensure_schema(adapters: Adapters) -> None:
    prepare = getattr(adapters.store, "ensure_schema", None)
    if prepare is not None:
        prepare()


def _read_json(data_dir: Path, name: str) -> Any:
    return json.loads((data_dir / name).read_text(encoding="utf-8"))


def _read_variants(data_dir: Path) -> list[dict[str, str]]:
    with (data_dir / "question_variants.csv").open(encoding="utf-8", newline="") as fh:
        return list(csv.DictReader(fh))


def seed(adapters: Adapters, settings: Settings) -> dict[str, Any]:
    data_dir = settings.data_path
    store = adapters.store
    ensure_schema(adapters)

    counts: dict[str, Any] = {}
    for table, filename in _JSON_TABLES.items():
        rows = _read_json(data_dir, filename)
        store.replace_reference(table, rows)
        counts[table] = len(rows)
    groups = [
        {"id": f"G{i:03d}", **g}
        for i, g in enumerate(_read_json(data_dir, "synonyms.json")["groups"], start=1)
    ]
    store.replace_reference("synonym_group", groups)
    counts["synonym_group"] = len(groups)

    variants = _read_variants(data_dir)
    store.replace_reference("question_variant", variants)
    counts["question_variant"] = len(variants)

    blocks = {b["id"]: b for b in store.list_blocks() if b["kind"] != "placemat"}
    attachable = [v for v in variants if v["block_id"] in blocks]
    vectors = adapters.embedder.embed([v["text"] for v in attachable]) if attachable else []
    docs = []
    for v, vec in zip(attachable, vectors, strict=True):
        b = blocks[v["block_id"]]
        docs.append(
            {
                "id": v["variant_id"],
                "doc_type": "variant",
                "block_id": b["id"],
                "parent_id": b.get("parent_id"),
                "kind": b["kind"],
                "section": b.get("section"),
                "executive_id": b.get("executive_id"),
                "topic": b.get("topic"),
                "pages": list(b.get("pages") or []),
                "text": v["text"],
                "embedding": vec,
            }
        )
    store.replace_retrieval_docs("variant", docs)
    counts["variant_docs"] = len(docs)
    counts["variants_without_block"] = len(variants) - len(attachable)

    indexed = sync_index_or_raise(adapters)
    counts["index"] = indexed if indexed is not None else "skipped (mock mode)"
    return counts


def main() -> int:
    settings = get_settings()
    try:
        print(json.dumps(seed(build_adapters(settings), settings), indent=2))
    except Exception as exc:  # noqa: BLE001 - CLI boundary: report the error class only, never data
        print(f"seed failed: {type(exc).__name__}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
