### 2026-11-28: M7 S1 R1 — eval recovery is explicit, `--store` refuses when busy
**By:** Backend (PR #147 revision after review R1; Tester locked out)
**What:** `python -m app.eval --store` exits 2 with `eval_busy` (stderr) while any `eval_run` is `queued` or
`running` and touches nothing. Recovery (`queued|running → interrupted`) runs only via `python -m app.eval
--recover` (mutually exclusive with `--suite`). If a run's final status transition is rejected (another process
already finished it), the runner logs and spans the class `EvalTransitionRejected` (no text) and the CLI exits 3.
New store method `has_unfinished()` (PostgreSQL: `to_regclass` guard, no DDL).
**Note for S5:** call `store.interrupt_unfinished(now)` from the app lifespan (single instance) and use
`has_unfinished()` for the API's 409 `eval_busy`. The CLI busy check is check-then-create, not atomic; S5's API
path should serialise create under its own lock.
