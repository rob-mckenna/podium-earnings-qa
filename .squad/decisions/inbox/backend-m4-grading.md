# Backend M4 — grading decisions (phase 1, mock)

- Figure check runs on the verbatim evidence quote only; `partial` requires a verbatim quote that shares a content word with the key point, or an approximate figure match (numbers/years do not count as word overlap), otherwise it is `missing`.
- Eval script lives at `app/practice/grading_eval.py` (`python -m app.practice.grading_eval`); `app/eval/` stays with Tester.
- Mock grader is lexical: wrong-figure 100%, false-incorrect <= 5%; missing recall target relaxed to >= 0.7 for the mock (Azure target 0.9 in phase 3).
- `strategy` values: `random` | `weakest`.
- "AI coaching" label is carried by `generated: true` on coaching items; the UI renders the label.
- Per-point `page` is the block's first page.
- No key-point IR review endpoint existed in §7; **Rob approved adding one in M4**: `GET /api/flashcards/{block_id}/key-points` and `PATCH /api/flashcards/{block_id}/key-points/{key_point_id}` (IR/Admin only, Executive 403). PATCH `{text?, required?}` (empty body = approve) recomputes figures, sets `reviewed_by`/`reviewed_at` (new `key_point.reviewed_at` column) and the grader reads the stored key points. §6/§7 and HANDS_ON_LAB.md updated.
- Rob approved: mock missing-recall >= 0.7 offline; >= 0.9 checked on Azure in phase 3. strategy random|weakest, `generated: true` coaching, first-page links, reused transcriber, no new packages all accepted.
- Re-ingest keeps key points when block `content_hash` is unchanged.
- Store/Coach protocol extensions and `practice_attempt` DDL follow §6 (internal, not contract changes).
- No new speech adapter: M3 transcriber reused for `/api/practice/transcribe`.

## Phase 3 follow-ups (Azure eval: missing recall 24/24 = 100%, false-incorrect 0/154, wrong-figure 15/15, accuracy 93.4%)

- **Key-point extraction failures:** the extractor retries invalid/truncated model output up to 2 more times
  (`MAX_RETRIES`); if it still fails, ingest logs a warning (block ID + exception class only) and stores no key
  points for that block, so the card answers 503 "key points are not available" rather than grading stale ones.
  The rest of the ingest completes (§3.5 requires key points but not that one bad response fails the ingest).
  The ingest report shape is unchanged; re-run ingest with `--force` to retry skipped blocks.
- **CLI errors:** `python -m app.ingest` prints `ingest failed: <ExceptionClass> (<module>.<function>)`; never the message.
- **Schema ownership:** decisions.md (M3 Postgres Entra auth) says the app creates its own schema "at startup/seed";
  M3 implemented it in ingest, seed and admin ingest, and no startup hook exists. Not adding DB work to startup
  (the app should boot and report `/readyz` when PG is down). Instead `PostgresStore` runs the idempotent
  `ALTER TABLE key_point ADD COLUMN IF NOT EXISTS reviewed_at` once before the first key-point read/update.
- **Missing vs partial (deterministic):** a `partial` needs a verbatim evidence quote that shares a content word
  (5-letter stem, stop words/numbers excluded) with the key point, or an approximate figure; otherwise `missing`.
  A bare `partial` with no valid quote is `missing`. Prompt rubric clarified (missing unless the answer states
  this key point's own claim; repeated numbers/years are not coverage). Reasoning models (gpt-5.6 family) do not
  support `temperature`/`top_p` (Learn: azure/foundry/openai/how-to/reasoning), so the model cannot be pinned;
  the guard makes the outcome independent of that variance. `finish_reason == "length"` (reasoning tokens used up
  `max_completion_tokens`=4000) now yields an unusable response that is retried instead of a silent parse error;
  the first Azure ingest `ValueError` was most likely an empty/truncated response. Phase 3 re-run should log
  `completion_tokens_details.reasoning_tokens` to confirm.
- **Eval:** `python -m app.practice.grading_eval --azure [--out file.json]` (serial, reference key points).
  Targets: mock recall >= 0.7, Azure >= 0.9.
