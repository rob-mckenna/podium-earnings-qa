# Backend M4 — grading decisions (phase 1, mock)

- Figure check runs on the verbatim evidence quote only; `incorrect` requires a figure conflict, else downgraded to `partial`.
- Eval script lives at `app/practice/grading_eval.py` (`python -m app.practice.grading_eval`); `app/eval/` stays with Tester.
- Mock grader is lexical: wrong-figure 100%, false-incorrect <= 5%; missing recall target relaxed to >= 0.7 for the mock (Azure target 0.9 in phase 3).
- `strategy` values: `random` | `weakest`.
- "AI coaching" label is carried by `generated: true` on coaching items; the UI renders the label.
- Per-point `page` is the block's first page.
- No key-point IR review endpoint exists in §7; `reviewed_by` column is present. Needs a decision from Rob.
- Re-ingest keeps key points when block `content_hash` is unchanged.
- Store/Coach protocol extensions and `practice_attempt` DDL follow §6 (internal, not contract changes).
- No new speech adapter: M3 transcriber reused for `/api/practice/transcribe`.
