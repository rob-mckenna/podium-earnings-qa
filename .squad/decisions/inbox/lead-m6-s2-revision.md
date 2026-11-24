### 2026-11-24: M6 S2 revision under lockout (Lead)
**By:** Lead (Backend locked out on #85; Tester re-reviews)
**What:**
- Q8 (blocking): the IR snapshot sends `candidates.updated` for exactly the selectable questions (`_selectable`):
  tracker open, the display's question, or the question of the block kept under the gate=exec banner (Rob, #75
  edge case 1). §7 selectable sentence corrected.
- Q6 (Rob): an Executive `confirm` with a non-null `block_id` stays 403 `forbidden`; added to the §7 403 row.
- Q7 (Lead) / Security #85: an idempotent re-confirm of the block on display writes no `selection_audit` row;
  stated in §6 and §7 `/select`.
- Q9 (Lead): the question-end silence window is script time; a ×N scripted replay waits window / N (§8 row).
- Q1 (Lead): cooldown stays per (reminder, analyst); the expected-reminder lists are must-include. No change.
- Q4 (Lead): `session.state` after a confirm in gate=ir is correct; S3 fixes the §7 example.
- Q2 (Rob): SIM-A Q8 `follow_up_of` data fix goes to Tester in S6; `data/` unchanged in #85.
- Q3: deferred to the S6 latency baseline; a retrieval API issue only if D2 fails.
- `.env.example` gains the three `LIVE_*` settings (already in §8).
**S3 requirements:** Q5 — no `LiveSession` call (replay runner, `answer_due`/`ask`, `select`) runs on the event
loop: one worker per session via `asyncio.to_thread`/executor; subscribers only enqueue with
`call_soon_threadsafe` into a bounded queue (overflow closes 1013). Security's S3 conditions 1–4 are recorded on
#85 (comment 7137474569). Also S3: drop an `ask` result that lands after `ended`; fix the Q4 example. S3/S4: mic
max-duration timer.
**Why:** Rob's go on #85 (Lead revises, Tester re-reviews; Q2 and Q6 decided).
