### 2026-11-28: M7 S5 eval API and background runner: implementation decisions
**By:** Backend (M7 S5, #8 plan v2; branch `squad/m7-s5-eval-api`)
**What:**
- **Routes** (`app/eval/api.py`): `POST /api/eval/run`, `GET /api/eval/runs` and `GET /api/eval/runs/{id}` use
  `require_roles("Admin")`. The POST body is read inside the route, after the role check. Executive and IR therefore
  get 403 `insufficient role` even for a malformed body, and FastAPI's default 422 (which echoes input) never runs.
  Any JSON or schema failure is 422 `invalid_request`. A well-formed ID that isn't in `data/eval_set.jsonl` or
  `data/practice_answers.jsonl` is 422 `unknown_item`. Neither body ever echoes input. A bad `offset` or `limit`
  is 422 `invalid_request`. A non-UUID or unknown run ID is 404 `run_not_found`. The parser is tested against the
  frozen `eval.run.request.json`.
- **One run at a time, atomic (Lead #147 item 1):** the store refuses a second unfinished run at creation with
  `EvalBusy` (status_code 409, never retried).
  - InMemory: the check and the insert happen under one lock.
  - Postgres: one `Db.run` transaction does `pg_advisory_xact_lock(EVAL_LOCK_KEY)`, then a check for unfinished
    runs, then the INSERT.
  - No DDL or index change, and no new lock key. The DDL's existing eval lock is reused.
  - The API's and CLI's `has_unfinished` pre-checks remain as fast paths only. The CLI maps `EvalBusy` to
    `eval_busy` and exit 2.
- **Interrupted elsewhere (item 2):** between items, `EvalRunner._gate` re-reads `store.status(run_id)`, once before
  the pacer and again after it. If the run isn't `running`, the runner stops with no further items. The status
  stays `interrupted`, because the final transition is rejected (`EvalTransitionRejected`; CLI exit 3, as in S1).
- **Start failure (item 3):** `execute` raises `EvalStartError(error_class)` in two cases: `queued -> running` is
  rejected, or the store raises. When it raises, the run is first moved to `interrupted` with that `error_class` on a
  best-effort basis, so it never blocks the next run.
  - CLI: exit 3 and a one-line stderr containing the class only.
  - API: the background thread logs `eval run did not start (<class>)`. The POST has already answered 202, the run
    ends `interrupted`, and the next POST works.
- **Background runner:** one daemon thread per run (`eval-run`), with the S1 per-item worker and
  `core.ITEM_TIMEOUT_S` (still the 120 s constant) and `EVAL_RUN_TIMEOUT_S`. Unexpected runner failures log
  `eval run failed (<class>)`, never with `exc_info`, and the run is marked `failed` on a best-effort basis.
- **Lifecycle:**
  - Startup recovery (`interrupt_unfinished`, the `--recover` logic) runs on a thread from the lifespan, and starts
    wait for it (up to 30 s, else `eval_busy`).
  - On shutdown the runner is asked to stop. If the in-flight item hasn't finished within `SHUTDOWN_GRACE_S` (5 s),
    the run is marked `interrupted` directly.
  - On Azure the store is `PostgresEvalStore` over the app's `Db` pool, with no pool of its own. A run makes one
    store call at a time.
- **D6:**
  - `SessionConfig.origin` defaults to `"user"`. It is in memory only, not a §6 column, and no request model has the
    field. `replay()` in `app/eval/live.py` sets `origin="eval"`.
  - Any live session that isn't `ended` and isn't `origin="eval"` blocks a start (`live_active`). It also pauses a
    running run before its next item: the run stays `running`, the paused state is polled every `PAUSE_POLL_S`
    (1 s), and it resumes when no such session remains.
  - The exemption never keys on `created_by_oid` or the harness name.
- **API live defaults:** API runs that include the live suite record `live_speed=1` and `live_clock="real"`, the
  CLI defaults. S4 may revisit.
- No new §8 setting, no §7 or schema change, and no `degraded` status.

**Why:** These implement S5 as approved (plan v2 D1–D9), Lead's #147 follow-ups 1–3 and Security's S0 condition.

**Open questions for Rob / Coordinator:**
1. §7 prose says `item_ids` may be "null or absent". `eval.run.request.json` rejects null, and the API follows the
   frozen schema (absent means the full set). Should the prose or the schema change?
2. A suite not registered yet (S2–S4 pending) returns 422 `invalid_request`. Is there a better code, or is this fine
   until all suites land?
3. D6 counts any session that isn't `ended` (including `created`) as active, matching the §7 wording "creating a
   session pauses". As a result, a session created and never stopped blocks evals until it's stopped.
4. D6 is enforced in the app process only. A `--store` CLI run doesn't see the app's live sessions.
5. The run timeout keeps counting while a run is paused for D6.
