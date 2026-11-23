# Backend: #34 L3 retention (PR C, branch `squad/34-retention`)

**Date:** 2026-11-23 · **Approved by:** Rob McKenna · **Supersedes:** "Rai F4 retention" (kept until deleted).

- `practice_attempt`, `rehearsal_session` and `rehearsal_turn` rows are deleted after `ATTEMPT_RETENTION_DAYS`
  (default 90). The setting must be a whole number from 1 to 36500; anything else fails startup with a clear
  error (no fallback). The upper bound stops a `timedelta` overflow.
- **Age column:** `practice_attempt.ts` and `rehearsal_session.started_at` (both are the creation time). Turns
  go with their session, whatever their own `ts`; they are deleted explicitly (the FK also cascades) so the
  count is known. A row strictly older than `now - days` is purged; a row exactly at the cutoff is kept.
- **Open sessions:** a session with `ended_at` null is aged by `started_at` like any other and purged. Sessions
  are capped at `REHEARSAL_MAX_SESSION_S` (30 min) and the in-memory registry is lost on restart, so an open
  session at least a day old was abandoned and can never be resumed.
- **Schedule:** `app.retention.run_retention` runs from the FastAPI lifespan: once at startup (in the background,
  so it never delays startup), then every 24 h. Single instance, so no lock, no new Azure resource and no
  Terraform. A failure logs a warning (exception type only) and waits for the next run.
- **PostgreSQL:** one transaction via `Database.run` (60 s timeout, statement_timeout, retries, span
  `postgres.purge_before`) inside span `retention.purge` with count attributes. Tables that don't exist yet are
  skipped (`to_regclass`), so the purge never runs DDL.
- **Separate finding (not changed):** `match_log` has no retention. It keeps the asked `question` text and the
  rehearsal `session_id` forever, so a question from a purged rehearsal survives in `match_log`.
