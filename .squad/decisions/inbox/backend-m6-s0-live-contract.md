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
- gate=`exec`: the iPad learns only that a proposal is waiting (`session.state.display.status =
  awaiting_confirm`, no block ID) and confirms blind; the block appears after the tap (keeps guardrail 2 and the
  Executive allow-list). **Open question for Rob.**
- `clear`/`offline` change `session.state.display.status`; they never send `exec.display`.
- `/select` errors: 403 `forbidden`, 404 `session_not_found`, 409 `session_not_active` / `stale_question`
  (not the latest question) / `proposal_changed` / `nothing_to_confirm`, 422 `unknown_block`.
- Close codes: 1000 `session_ended`, 1008 `session_unavailable` (all refusals, generic), 1009
  `message_too_big`, 1013 `try_again_later` (rate or `LIVE_MAX_VIEWERS`).
- `jsonschema` is not pinned, so the tests use a small in-repo validator (`tests/contracts/schema_lite.py`)
  that rejects any keyword it does not implement.

**Why:** Frontend (S5) and the S2/S3 slices need one frozen event model; Security gates the allow-list,
close codes and D8 persistence.
