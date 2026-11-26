# Backend — `question.closed` implemented (M6, follow-up to #113)

- **Date:** 2026-11-26 · **By:** Backend · **Requested by:** Rob McKenna
- **What:** `LiveSession.answer_due` emits `question.closed {question_id}` through `_emit`, under the session lock,
  right after the `question_id` is reserved and before the split (both the normal close and the option J
  early-start replay). No projection branch: no exec frame, `exec_seq` null in `live_event`. Not in either
  connect snapshot or the tracker. The envelope `ts` is the close time (zero of `candidates_emit_ms`).
- **Telemetry:** one span `live.question_closed` with `podium.question_id` and `podium.question_end_ms` only.
- **IR console (minimal, Frontend to review):** on `question.closed` the console adds "Question N · searching" with
  "Searching approved answers…", built from `question_id` only, until `question.detected` brings the parts.
  Hidden when the session ends or the socket drops; not listed in the tracker. No Executive change.
- **Harness:** no change (Tester owns it); the close time is the `question.closed` frame/row `ts`.
