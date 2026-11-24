### 2026-11-24: M6 S0 — live contract freeze (Backend)

**By:** Backend (requested by Rob McKenna). PR: M6 S0 into `squad/m6-live`.

**What:** SQUAD_BOOTSTRAP.md §3.7/§6/§7/§8 now freeze the live contract; JSON Schemas and the per-stream
allow-list live in `tests/contracts/`, checked by `tests/test_live_contract.py`. Applies Rob's D2, D3, D5, D6,
D8 (partials persisted), D9, D10, D11.

**Contract choices beyond the Lead's frozen list (own; for Lead/Security review):**
- Two streams per session (`ir`, `exec`), `seq` per stream; connect snapshots repeat the current seq and are not
  stored. A `role=exec` socket gets the exec stream whatever roles the principal holds.
- Extra IR-only event types needed by D5/D6/D10: `reminder.shown`, `turn.updated`, `viewers.updated`; extra
  IR/Admin routes `POST …/reminders/{reminder_event_id}/show` and `POST …/turn`.
- gate=`exec` blind confirm (Rob, #75 Q2, accepted): the iPad shows the question number/part and "Podium
  proposal ready" (`awaiting_confirm`, no block ID, no transcript text); the approved text appears only after
  the tap.
- `clear`/`offline` never send `exec.display`. On the exec stream `offline` is sent as `cleared`, so the iPad
  clears quietly (Rob, #75 Q6).
- `/select` acts on any open question (Rob, #75 Q3): errors 403 `forbidden`, 404 `session_not_found`, 409
  `session_not_active` / `question_closed` / `unknown_question` / `proposal_changed` / `nothing_to_confirm`,
  422 `unknown_block`.
- Close codes are the shared guard's (S1 #74): 1000 `session_ended`, 1008 `session_unavailable` (all refusals,
  generic), 1009 `too_big`, 1013 `rate_limited` (rate or `LIVE_MAX_VIEWERS`). 1009/1013 never end a session;
  rehearsal stays resumable by its owner (Rob, #75 Q7).
- `heartbeat` on live sockets is enveloped, `data: {}`, repeats the current seq, both streams, not stored.
- `LIVE_WS_*` / `LIVE_AUDIO_*` are per-endpoint caps passed to the guard (effective = lower of endpoint and
  `WS_*`); `*_MSGS_PER_S` renamed `*_FRAMES_PER_S` to match the guard.
- `LOW_RETRIEVAL_FLOOR_SEARCH=0.50`, `LOW_RETRIEVAL_FLOOR_PGVECTOR=0.60` (S7 #76; pgvector provisional until
  the Azure eval).
- Contract tests use `jsonschema==4.26.0` (Rob, #75 Q1); the in-repo validator was removed.

**Why:** Frontend (S5) and the S2/S3 slices need one frozen event model; Security gates the allow-list,
close codes and D8 persistence.
