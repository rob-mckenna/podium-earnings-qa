# Retrieval: live parts are published as soon as each is ready (M6 Azure eval, PR B)

**By:** Retrieval · **Date:** M6 Azure eval fix plan (Rob, `coordinator-m6-eval-fix-plan.md`) · **Stacks on:** #103

## What
- `RetrievalCore.ask` takes two optional keyword callbacks: `on_split(texts)` once the parts are known (after
  the split, the whole-question IR rule and the topic carry; before any part is retrieved) and
  `on_part(i, part)` as each part is answered. Parts stay sequential (Guard 1 sibling context, #103). Without
  callbacks `ask` behaves exactly as before (Ask, Flash cards, Rehearsal, eval).
- `LiveSession.answer_due` publishes `question.detected` (parts `pending`) and the tracker from `on_split`,
  then `candidates.updated` + `candidates_emit_ms` for each part from `on_part`. Part 1's sample no longer
  includes part 2's retrieval; that is the D2 gate sample on multi-part questions.

## §7 contract check (no change)
- Event types, payload shapes and order are unchanged: `question.detected` still precedes every
  `candidates.updated` of the question, parts in order; other events already interleave between parts in the
  §7 example frames. `pending` is an existing §7 part status ("pending, proposed and abstained parts keep it
  open").
- `candidates_emit_ms` keeps its meaning (question end → that part's `candidates.updated`).

## Edge cases
- **Session ends before the split:** nothing is published (#85 S3, unchanged). **Ends between parts:** the
  question and the parts already published stand; retrieval stops (the callback raises) and nothing more is
  published after the final `session.state`.
- **Retrieval fails mid-call:** parts already published stand; the remaining parts are published abstained
  with their split text (Rob: abstain only). Only the error type is logged. A failure before the split is
  unchanged (one abstained part, the whole question).
- **IR acts on a pending part** (override/clear/offline, allowed by §7 on an open question): when that part's
  candidates arrive, `candidates.updated` is still sent and the proposal recorded, but IR's status and
  selection stand.

## Expected effect (estimate, not measured)
Estimated to save one part's embed+search+pick (~1.3–2 s at Azure p50) on the gate sample of every multi-part
question; single-part questions are unchanged. Unverified until the next Azure live eval (not run here).
