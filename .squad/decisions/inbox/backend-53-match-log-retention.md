### 2026-11-24: #53 — `match_log` retention (eval rows exempt)
**By:** Backend · **Branch:** `squad/53-match-log-retention` (base `squad/m6-live`) · **Prerequisite for:** M6 (#7, B3)

- `match_log` rows are deleted after `ATTEMPT_RETENTION_DAYS` (default 90) by `ts`, in the existing purge
  (`app.retention`, startup then daily; same `Database.run` transaction, `PURGE_TIMEOUT_S` and
  statement_timeout, span `retention.purge` with `podium.purged.match_log`). No new setting: the question text
  is user data of the same kind as practice and rehearsal data. A row exactly at the cutoff is kept.
- **Covered modes:** every mode except `eval` — `ask`, `flashcard`, `rehearsal` and `live` (and any future mode).
  SQL: `DELETE FROM match_log WHERE ts < %s AND mode IS DISTINCT FROM 'eval'` (parameterised).
- **Eval rows:** identified by `mode = 'eval'` (the existing §6 column; constant `MATCH_LOG_EVAL_MODE` in
  `app/adapters/pg_schema.py`). No schema change. They are exempt because the M7 evaluation suite asks only
  synthetic questions from `data/` and reads these rows; no user or analyst question is written with `eval`.
  `mode` is not settable from any API (`core.ask(mode=...)` is a Python argument; the Ask body is
  `extra="forbid"`). M7 must keep it that way: a live-suite replay of a SIM script uses `eval`, a real call uses
  `live`.
- Logs and spans carry counts only. The table is skipped if it doesn't exist yet (`to_regclass`); no DDL.
