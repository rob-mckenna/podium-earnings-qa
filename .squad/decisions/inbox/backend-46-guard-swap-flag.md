### 2026-11-23: Guard-swap flag on Ask parts (#46, option C, approved by Rob McKenna)
**By:** Backend

- Each `AskResult` part gains `guard_swapped` (bool) and `picked_block_id` (string or null), placed beside
  `alternatives`. They are `true` plus the model's pick only when the part answered and a retrieval guard
  (child to parent, topic tiebreak) changed the block. Otherwise they are `false` / `null`, which always covers
  abstains and IR-rule redirects. Only the ID is returned, never that block's text.
- `confidence` is unchanged (the picker's). Option B (`conf * min(1, swapped/picked)`) is **dropped**, not
  deferred (Rob McKenna): in the post-#64 replay it prevented no confident-wrong answers and left the newly
  allowed swaps only 0.02–0.04 above 0.70. #46 closes with this PR.
- Role rule (Lead review B1): `/api/practice/ask` sends the real values only to IR or Admin; Executives get the
  keys forced to `false` / `null` (same shape for every role). Rehearsal `doc_search` never forwards them.
- The contract text is the `AskResult` block in SQUAD_BOOTSTRAP.md section 7 (the brief said section 6, but that
  section has no AskResult). `match_log` already records `picked`/`final`, so there is no schema change.
