# Backend — #161 rehearsal: server-side question lookup (option B)

**Date:** 2026-11-30 · **By:** Backend · **For:** Rob McKenna (approved option B)

## Decision
- The server, not the model, looks up each analyst question and sends `figures.panel`. `doc_search` is removed
  from the realtime and gpt-live tools; the model's only tool is `grade_answer()` (a `block_id` argument is
  accepted and ignored).
- Trigger: realtime `response.output_audio_transcript.done` (final transcript, also sent on interrupt);
  gpt-live: the adapter's inferred analyst turn end (`ANALYST_QUIET_MS` output silence; there is no
  turn-completed event).
- **Question vs feedback:** a deterministic gate (`app/rehearsal/questions.py`). A sentence counts as a question
  if it ends with "?" or opens, after fillers, with an interrogative/request word. Feedback-only turns: no lookup,
  no panel change. Mixed turns go whole to `RetrievalCore.ask(..., mode="rehearsal")` (unchanged), the parts are
  filtered to question-shaped ones, and the first matched answer block that is not the current block wins. If all
  parts are unmatched → abstain panel. If the only match is the current block (pushback) → re-show it.
- The opening panel is shown by the bank's block ID. The opening transcript never triggers a lookup (#164).
- All panel updates, answer snapshots and tool calls run in FIFO order under one lock, so question N's panel
  never lands after N+1's (#164).
- `grade_answer` grades against the block that was current when the executive started answering (a snapshot).
  With no block (abstained), the existing guard answers `unknown_block` and no scorecard is made (#162).
- The #159 `_reply_unless_spoken` net stays for a stray `doc_search` call, which is now answered `unknown_tool`.
- No §7 contract change: same `figures.panel` shape and the approved abstain frame.

## Known limits
- The heuristic gate can miss a request that does not end in "?" and starts with an unlisted verb.
- A pushback that matches the current block, followed by an unmatched new question in the same turn, keeps the
  current panel.
- #163 (question repeated after `grade_answer`) is not fixed; grading is now immune to its ordering.
