### 2026-11-24: M6 S0 contract revision (Lead, #75, reviewer lockout)
**By:** Lead (revision owner, named by Rob McKenna)
**What:** Applied the Security, Lead and Fact Checker reviews and Rob's #7 decisions to the live contract
(`SQUAD_BOOTSTRAP.md` §3.7, §4–§8, §10; `tests/contracts/live_allowlist.json`; `HANDS_ON_LAB.md` Module 7):
- WS rate state per (endpoint, session ID, user OID) that survives reconnects; `RECONNECT_MIN_S` = 1 s (#74).
  Clients back off with jitter after 1009/1013. `viewers.updated` is merged per `LIVE_VIEWERS_COALESCE_MS`.
- Socket caps (B2): `LIVE_MAX_VIEWERS` 10 with `LIVE_IR_RESERVED_VIEWERS` 2 for `role=ir`,
  `LIVE_MAX_SOCKETS_PER_USER` 3, closed 1013 `rate_limited`; one uncounted audio socket per session.
- #53 (`match_log` retention) is a prerequisite for M6 (B3).
- Reconnect snapshots re-send display, candidates and reminder cards. Executive frames are a fixed projection of
  stored `ir` events (`exec_projection`). Defined selectability and the gate `exec` queue.
- Mic mode (S4): `turn_detection: null`, app-side commits (`LIVE_MIC_COMMIT_SILENCE_MS` 700,
  `LIVE_MIC_FORCE_COMMIT_MS` 3000); partials only if `.delta` arrives; #79 renewal, #78 model comparison.
- `jsonschema` moved to `requirements-dev.txt`.
**Why:** Reviews on #75 and Rob's decisions on #7. Open for Rob: iPad keeps the previous block while
awaiting confirm; clear/offline affect the iPad only for the part on display; a second audio socket gets 1008.
