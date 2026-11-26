# Backend — M6: recover from a closed DB pool without an app restart

**Date:** 2026-11-26 · **Author:** Backend · **Approved by:** Rob McKenna · **Branch:** squad/m6-live-db-pool-recover

## Context
The demo PostgreSQL server is stopped daily at about 05:05 UTC by governance automation. `ConnectionPool.open(wait=True)`
timed out, and psycopg_pool closes the pool when `wait()` times out (`PoolTimeout`). A closed pool cannot be re-opened.
`Database` kept the closed pool, so every later call raised `PoolClosed` until the app was restarted.

## Decision
- `Database._get_pool()` builds a new pool if there is none, or the current one is closed or flagged stale. A double-checked
  `threading.Lock` means concurrent callers build only one pool. A pool is stored only after `open()` succeeds. If `open()`
  fails, the pool is closed and the error goes to the existing `call()` retries.
- `PoolClosed` raised from `pool.connection()` discards that pool by identity. The jittered retry or the next call then
  builds a new one.
- `reconnect_failed=` (psycopg_pool ≥ 3.1, pinned 3.3.3) flags the pool as stale. The callback runs on a pool worker
  thread, so it does not close the pool itself. The next caller replaces it.
- Unchanged: `connect_timeout=10`, a 30 s open wait (now `POOL_OPEN_TIMEOUT_S`), per-attempt pool/statement timeouts,
  ≤2 jittered retries, OTel spans, fresh Entra token per connection. Nothing new is logged.

## Not in scope
question.closed work, §7/§8 changes, new packages, Azure changes.
