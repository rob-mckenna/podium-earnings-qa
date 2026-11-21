# Backend — M1 ingestion decisions (2026-11-20)

- **Executive asks for `variant=full` → 403** (matches HANDS_ON_LAB Module 3); invalid variant → 422. Default variant is `full` for IR/Admin, `redacted` for Executive. Role comes only from the server-side principal.
- **Internal detection (OQ-01):** a paragraph is internal if ≥90% of its span lies under a grey (R≈G≈B ±8, 0xB0–0xEE) DI background style, OR it starts with `[Internal]` (case-insensitive). Union of both; `internal_detection` = `style` if the style path found anything, else `marker`. Stored text has the marker stripped. The cover legend example is a document-level span (`block_id` null).
- **Block `regions`** are per-page axis-aligned bounding boxes (inches, 8-number polygon) of the block's non-internal paragraphs. No internal polygons are exposed through the API; the IR toggle switches page variant and shows `internal_notes` strings.
- **Placemat key messages** are stored in `answer_bullets`; placemats are never search docs or candidates (`block_to_candidate` raises).
- **Versions:** document version is per filename (new sha256 gives n+1, blocks replaced); block version only moves when `content_hash` changes.
- **Deferred:** key-point decomposition (`key_point`) is not in issue #2 → M4. No Postgres DDL until M3 (PostgresStore methods are stubs). `python -m app.ingest` (referenced in the lab) is not implemented.
