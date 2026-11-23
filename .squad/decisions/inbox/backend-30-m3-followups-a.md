### 2026-11-23: #30 PR A — M3 follow-ups (ingest, redaction, retrieval robustness)
**By:** Backend
**What:**
- NB3: 8-digit hex colours are read both as `#rrggbbaa` and ARGB `#aarrggbb`; grey if either reading is
  grey (fail closed). Background colours in an unrecognised format are counted
  (`InternalDetection.unrecognised_colours`) and logged as a count only; they are not treated as grey.
- NB4: the `[Internal]` marker is now any bracket opening with the word "internal" up to the closing bracket
  on the same line (max 80 chars), so `/` separators and more than four trailing words match.
- N7: a line ending with a `(p. N)` page reference is never a heading (placemat links written with `·`/`.`).
- N4: index sync failures raise `IndexSyncError` (fixed message, error type logged only); Admin ingest → 503;
  CLI exit 1. Re-ingesting an unchanged PDF re-syncs the index (idempotent) instead of reporting a stale index
  as done.
- N5/NB6: a `log_match` failure is logged (error type only) and recorded on the current span
  (`podium.match_log_failed`); the answer is returned.
- N6: `load_synonym_terms` is cached per process per data directory; `app.models.family_id` /
  `parent_block_id` are the single child-ID rule (core family margin, Azure Search mapping, mock BM25).
- N12: `scrubber_works()` self-tests the span scrubber on the installed OTel SDK; if it fails, telemetry is not
  configured (export nothing rather than leak). Guard test pins the private SDK attributes.
- N13: supersedes "Also set: `instrumentation_options={"psycopg2": {"enabled": False}}`" in the telemetry
  decision — the option is removed (no-op: psycopg2 is not installed, the app uses psycopg 3, and the distro
  has no psycopg 3 instrumentation), so SQL instrumentation stays off.
**Why:** issue #30 review follow-ups (Lead N4–N7, N12, N13; Security NB3, NB4, NB6).
