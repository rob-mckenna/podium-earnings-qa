# Backend — #161 rehearsal: server-side question lookup (option B)

**Date:** 2026-11-30 · **By:** Backend · **For:** Rob McKenna (approved option B)

## Decision
- The server, not the model, looks up each analyst question and sends `figures.panel`. `doc_search` is removed
  from the realtime and gpt-live tools; the model's only tool is `grade_answer()` (a `block_id` argument is
  accepted and ignored).
- Trigger: realtime `response.output_audio_transcript.done` (final transcript, also sent on interrupt);
  gpt-live: the adapter's inferred analyst turn end (`ANALYST_QUIET_MS` output silence; there is no
  turn-completed event).
- **Question vs feedback (revised by Retrieval for #165 review, Rob's decision a):** a deterministic per-sentence
  gate (`app/rehearsal/questions.py`). A sentence is feedback when it is an acknowledgement
  (`split_rules.ACKNOWLEDGEMENTS`), a bare reaction ("Really?"), hindsight ("Would have liked…", "…next time",
  "Update noted.") or a statement about the answer ("You…", "That's…", "Does not…") with no interrogative clause
  and no collateral topic other than the current block's (`topic_mentions`). Anything else counts as a question:
  when unsure, it is looked up. Only the question sentences go to `RetrievalCore.ask(..., mode="rehearsal")`
  (unchanged), so feedback text cannot trigger an IR rule (#165 B1). Feedback-only turns (including a bare
  pushback such as "That's not what you said, is it?"): no lookup, no panel change. Several questions in one turn
  (Rob's decision b, applied literally): the first question decides the panel and the grading block; a question
  that matches the current block is a pushback and is skipped. If the first question has no approved answer →
  abstain panel and no grading block, even if a later question matches. A turn of pushbacks only → re-show the
  current block.
- Realtime only: the opening panel is shown by the bank's block ID and the opening transcript never triggers a
  lookup (#164). gpt-live still looks up its opening question.
- All panel updates, answer snapshots and tool calls run in FIFO order under one lock, so question N's panel
  never lands after N+1's (#164).
- `grade_answer` grades against the block that was current when the executive's turn started: realtime
  `input_audio_buffer.committed` (sent before the model responds; the input transcript can arrive after the
  response events, #165 B2) or a typed answer. Speech before a new question (e.g. "Thanks." after a grade) is
  re-anchored by the first speech after that question.
  With no block (abstained), the existing guard answers `unknown_block` and no scorecard is made (#162).
- The #159 `_reply_unless_spoken` net stays for a stray `doc_search` call, which is now answered `unknown_tool`.
- No §7 contract change: same `figures.panel` shape and the approved abstain frame.

## Known limits
- The heuristic gate can still treat unusual feedback as a question (it is looked up: re-shows the current block or
  abstains) or miss feedback-shaped questions about the current topic ("You expect margins to hold?").
- A pushback on the current block plus a new question with no approved answer in the same turn shows
  "No approved answer" (Rob's decision c): the executive answers the new question.
- If the model calls `grade_answer` before the executive's transcript arrives, the call returns `no_answer`.
- #163 (question repeated after `grade_answer`) is not fixed; grading is now immune to its ordering.
