### 2026-11-24: M6 S3 — Rob's decisions on #90 (contract)
**By:** Rob McKenna (via Copilot) · **Refs:** #90 (Lead review 6048036139 B3 and Q1–Q4; Security review
6047983687 Q1–Q4, N4), #85 S3 condition 3, #60
**What:**
- **429 on `/select` (Lead B3, Security Q1):** approved. `POST /api/live/sessions/{id}/select` returns
  429 `rate_limited`, limited per session and per user: one token bucket per (session, user OID), checked in the
  route after the 404 and 403 checks and before the control executor. New setting `LIVE_SELECT_MAX_PER_S`
  (default `5`, burst twice that). §7 error table, §8, `live.error.json`, `config.py` and `.env.example` updated.
  Closes Security S3 condition 3 for `/select` (`ack` is already capped by `LIVE_WS_MAX_FRAMES_PER_S`).
- **`GET /audit` shape (Q2):** approved as built: `{rows, audit_write_failures}`; rows never carry `actor_oid`
  (it stays in Postgres for Admin investigation). Recorded in the §7 route row.
- **`exec_link` (Q3):** keep the fragment form `/static/live-exec.html#session={id}`. The comment is corrected:
  the fragment keeps the session ID out of the page request (and its Referer) only; the WS and REST paths still
  carry it in their URLs, which is acceptable because the session ID is not a credential (every connect checks
  Entra sign-in and the role server side).
- **Self-connect `viewers.updated` (Q4):** keep the behaviour (every connect, the socket's own included, is a
  change). One note under the §7 `ir-stream` example says C-1's own event is left out; the example is not
  renumbered.
**Why:** Rob's 2026-11-24 answers to Backend's open questions on #90, following Lead's and Security's
recommendations. The 429 row and the `/audit` wrapper change the frozen §7 contract, so they needed Rob's OK;
the other two keep the contract and fix wording only. Implemented by Retrieval as revision author under the
reviewer lockout (Backend locked out), together with Lead B1 (no session call on the loop at socket teardown)
and B2 (Executive non-confirm rejected in the `/select` route).
