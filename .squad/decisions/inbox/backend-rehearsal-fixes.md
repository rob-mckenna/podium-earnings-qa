# Backend: Rehearsal fixes #157 and #158 (2026-11-30)

**#157 (realtime asks each question twice).** `RealtimeVoiceSession` no longer sends `response.create` after a
`doc_search` output when the response that called it already spoke (the analyst asked the question, then called
the tool). It still replies after a silent `doc_search` response (so the call never stalls) and after every
`grade_answer` (the analyst reacts and moves on). Source: Learn, realtime audio reference, `response.create`: "A
response includes at least one item, and can have two, in which case the second is a function call."

**#158 (stale approved-answer panel).** An abstained `doc_search` now sends `figures.panel` with
`{"block_id": null, "abstained": true, "bullets": [], "figures": [], "pages": []}` and the page shows
"No approved answer". Additive to the existing `figures.panel` frame (§7 lists the frame type, not its fields);
no new frame type, setting or threshold. **Needs Rob's confirmation** that this additive field is acceptable
under §7; otherwise the alternative is a client-only clear on each new analyst turn.

**Approved (Rob, 2026-11-30):** "#160 contract: APPROVED server-side. `figures.panel` may carry `abstained: true`
with `block_id: null`." Recorded in `SQUAD_BOOTSTRAP.md` §7 (the `/ws/rehearsal/{session_id}` row).
