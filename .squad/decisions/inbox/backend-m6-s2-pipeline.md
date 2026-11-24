### 2026-11-24: M6 S2 live pipeline (Backend)
**By:** Backend
**What:** `app/live/session.py` is a transport-free `LiveSession`. Transcript partials/finals go in, and `(stream, frame)` pairs come out to subscribers.
- Each `ir` frame is stored in `live_event`. The `exec` frame is the fixed projection of that row (`exec_seq`).
- Questions close after 0.7 s of wall-clock silence (`LIVE_QUESTION_END_SILENCE_MS`). `ask(..., mode="live")` then runs outside the session lock.
- The iPad changes only on a human confirm or override.
- `/select` check order: role, then the Executive action, then session status, then awaiting, then the unknown question, then closed, then the block validity, then the proposal match. A re-confirm of the shown block is a no-op with no audit row.
- Executive numbering gaps are accepted (#61 item 10).
- Live tables are purged with `ATTEMPT_RETENTION_DAYS`. Write failures log counts and type names only (#59).
- New settings with defaults: `LIVE_QUESTION_END_SILENCE_MS=700`, `LIVE_PARTIAL_MIN_INTERVAL_MS=250`, `LIVE_MAX_SESSION_S=7200`.
**Why:** Implements S2 of Lead's M6 plan (#7) against the frozen contract (#75). Socket concerns (#60) stay with S3/S4.
