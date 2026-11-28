### 2026-11-28: M7 S1 eval core — store/DDL calls left for Backend
**By:** Tester (M7 S1, Refs #8)
**What:** `app/eval/core.py` (lifecycle, `Suite` Protocol, A1 chat pacer, item/run timeouts, text-free OTel spans,
allowlist config snapshot, row sanitiser, JSON/MD report), `app/eval/store.py` (in-memory + PostgreSQL eval store,
own advisory lock 5150003), `EVAL_DDL` in `app/adapters/pg_schema.py`, CLI `--suite/--retriever/--repeats/--items/
--store`, and the three §8 `EVAL_*` settings in `app/config.py` and `.env.example` (no Terraform; Infra adds the app
settings later).
**Why:** Plan v2 row S1 + A1 + C-S1.
**Open (Backend to decide in review):**
- `eval_run` has two columns beyond the §6 list, `progress_done`/`progress_total` (int, default 0), so the S5 run
  detail can report progress without counting `eval_result`. Alternative: derive from `count(eval_result)`.
- The eval store is a separate `PostgresEvalStore(db)` over the shared `Db`, not folded into `PostgresStore`.
- `ITEM_TIMEOUT_S = 120` is a module constant, not a §8 setting.
- Startup `running|queued → interrupted` recovery is wired into the CLI only; app lifespan, API routes and the D6
  interlock are S5.
