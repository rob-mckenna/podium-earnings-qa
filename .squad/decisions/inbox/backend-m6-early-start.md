# Backend — M6 live early start (J) + session warm-up

**By:** Backend · **Requested by:** Rob McKenna · **Branch:** `squad/m6-live-early-start` → `squad/m6-live`

## Decision
1. **J, early start.**
   - `LiveSession` starts `retrieve` (split + pick) on a background thread when an analyst final makes the pending speech a question. That is during the ~700 ms end-of-question wait.
   - Events (split/part) are queued and nothing is published.
   - At close, `answer_due` reuses the early run only if its key matches. The key is pending text, speaker, follow_up_of, context and retriever, and the run must not have been discarded. Otherwise it calls `retrieve` on the full text as before.
   - Any later analyst final, `input_finished`, the session ending, or non-question speech discards the early run.
   - A discarded run stops at its next callback. An in-flight HTTP call can't be interrupted, so at most one extra model call is wasted.
2. **match_log stays one row per answered question.**
   - `core.deferred_match_log` (a ContextVar sink) holds the speculative rows.
   - The rows are written only when the run is adopted at close. Discarded runs write nothing.
   - The `retrieve` signature is unchanged.
3. **candidates_emit_ms is measured from the question close.** Rob acknowledged this, and it clarifies §3.7. It is not a §7/§8/§10 contract change.
4. **Warm-up (`app/live/warmup.py`).**
   - At live start (api and eval harness), one `ping()` each goes to the embedder, the selected retriever and the picker. The chat ping is `ping_chat`.
   - The pings run in parallel under `LIVE_BUDGET`, inside the span `live.warm_up`, on the shared keep-alive clients from #106.
   - Start waits at most `WARM_UP_WAIT_S = 1.0` s. Failures are logged by adapter name and error type only.
   - There are no DB writes and no answer text. Adapters without `ping` are skipped.
   - New pings: `AzureSearchRetriever.ping()` (`SearchClient.get_document_count`, Learn) and `PgVectorRetriever.ping()` (`db.ping()`).
5. Guardrails 1–3 are unchanged: approved text by ID, abstain below 0.70, a human confirms before anything is shown.

## Evidence
- `tests/test_live_early_start.py` (10 tests) and `tests/test_live_warmup.py` (7 tests), written first.
- Full mock suite: 1301 passed, 6 xfailed.
- Mock live eval (virtual clock, search, 6 runs), base → J:
  - candidates_emit_ms p50/p95 went from 5/9 ms to 1/1 ms.
  - question_end_to_first_candidate_ms p95 went from 706 to 701 ms.
  - Behaviours are identical. The two multi-part/follow-up failures also happen on base, because the mock picker does not split.
  - Real gains need the Azure rerun.

## Adjacent (not fixed)
- Mic mode can start one early run per analyst final, which means more Azure split/pick calls per question. Consider debouncing if cost or throttling shows up.
- `search.ping` is not in the `LIVE_BUDGET` prefixes, so it uses the default timeout. It runs in the background, so start is still bounded at 1 s.
- `ping_chat` uses up to 256 completion tokens per session start.
- The mock live eval shows SIM-A S-8/S-11 part 1 = None on base too (the mock picker does not split).
