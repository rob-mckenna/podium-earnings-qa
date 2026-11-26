# Frontend — M6 C0 "Searching…" state on the IR live console (PR H)

- **Date:** 2026-11-25 · **By:** Frontend · **Requested by:** Rob McKenna (approved as option C0 of the M6
  latency plan, Lead `m6-latency-gate-options.md`)
- **Scope:** `app/static/live-ir.html`, `js/live-ir.js`, `css/live-ir.css`, `tests/test_live_static.py`,
  `HANDS_ON_LAB.md` Module 7. No backend, pipeline, §7 or Executive view change.

## Decision

1. **Trigger: the existing `question.detected` (§7).** The server sends it once the split is known and before any
   retrieval, with every part `pending` (`session.py` `_detect`). A part is *searching* while it is `pending`,
   has no `candidates.updated` result, the session is `running` or `stopped`, and the `ir` socket is connected.
   It is derived on every render, not stored.
2. **It ends with** the part's `candidates.updated` (proposal or abstain; a failed lookup is published as an
   abstain), an IR action on the pending part (tracker status leaves `pending`), session `ended`, or any socket
   state other than open (drop, 1008, 1000).
3. **After a reconnect** it comes back only at `onSnapshotEnd`, when the snapshot's tracker and candidates have
   redrawn the parts, so finished parts never flash "searching".
4. **What IR sees:** the part heading reads *Part N · searching* and the part shows a spinner (`aria-hidden`,
   static under `prefers-reduced-motion`) and "Searching approved answers…". No answer text, candidates, block IDs,
   confidence or ranking (guardrail 2). A part with no proposal that is not searching reads "No Podium proposal
   yet." (replaces the old unconditional "Searching approved answers…" hint).
5. **Accessibility:** one visually hidden polite region `#search-status` (`role="status"`, `aria-atomic`). It says
   "Question N: searching approved answers." once per question, 800 ms after `question.detected` and only if the
   question is still searching then, so a fast proposal (and the `#status` "Waiting for the Executive…" line it
   brings) is never queued behind it. The region is emptied silently when the search ends. No focus moves.
6. **Executive view unchanged:** its "Waiting for an approved answer." is the idle text, not a per-question state.

## Gap (needs Rob if wanted; §7 change, not done)

The blank window is not fully closed: `question.detected` is sent **after** the split, so the end-of-question
wait (~700 ms) plus a model split (up to ~1.5–1.9 s on Azure) still show nothing. Covering it needs a new IR-only
§7 event at question close, e.g. `question.closed {question_id, speaker_id, segment_ids}` (✓ IR, — Executive,
allow-list entry, contract schema, stored per D8), sent before the split.

## Verification

- `tests/test_live_static.py`: 3 new static checks (trigger/end conditions, no answer text while searching,
  announce-once without focus) plus the lab strings.
- Headless Edge over CDP against the mock server (SIM-A ×2, `candidates.updated` held 2.5 s by a test-only
  in-page shim to mimic Azure retrieval): searching shown for single and multi-part questions, cleared on the
  proposal/abstain and on a forced socket drop, no flash after reconnect, one announcement per question, no
  focus change. Screenshots in the session `files\searching-screens\`.
