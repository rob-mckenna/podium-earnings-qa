# Backend — M7 S2/S5 follow-ups: Rob's decisions recorded (#8)

Branch `squad/m7-s2s5-followups` → `squad/m7-eval`. Rob approved these decisions; this note records how
they were implemented.

## D. Mock confident-wrong ceiling (named)
- METRICS.md §7: for the retrieval suite in mock mode, the confident-wrong ceiling is the **named** set
  E-032, E-049, E-059, E-094, E-095, E-101 (`app/eval/retrieval.py::MOCK_CONFIDENT_WRONG_CEILING`).
- A mock run passes only if, on every repeat, its confident-wrong items are a subset of that set. Any item
  outside the set fails the metric.
- The stored target is `<= 6, every_repeat, scope mock`, because the target schema is closed. `_metric_rows`
  adds the subset check.
- The Azure target stays `= 0`. Live and grading in mock stay `= 0`.
- A test pins the exact six IDs and their METRICS §7 text, so the list cannot grow without Rob. The mocks were
  not tuned to the eval set.

## E. `item_ids` is omitted, not null
- SQUAD_BOOTSTRAP.md §7 now says to omit `item_ids` for the full pinned set. A `null` value is still rejected
  (`invalid_request`).
- Clients treat an absent `item_ids` as all items. `run_summary` and the markdown report now read it with
  `.get`; a test covers this.
- Responses still carry `item_ids: null`, because the S0 response schema requires the field. That is unchanged.

## F. `degraded` stays internal
- A new end-to-end test drives the renewal-failure path in mock. Every `session.state` input sent to IR and
  the Executive view stays within {ok, reconnecting, unavailable}, and "degraded" appears in no frame and in
  neither the tracker nor the audit HTTP response.
- No leak was found, and no §7 value was added.

## G. `FAMILY_MARGIN_PGVECTOR` revert rule (option B)
- METRICS.md §8 (S8 procedure): revert to 0.02 only if a confident-wrong on a pgvector part is *caused* by the
  margin. "Caused" means the wrong answer disappears when that item is rerun at 0.02.
- Helpers `rerun_item(..., family_margin_pgvector=0.02)` and `margin_caused_wrong(...)` support the check.
- The default (0.005) is unchanged.

## H. S5 API notes (METRICS.md §9)
- `item_ids`: null is rejected, per the schema (see E).
- An unregistered suite answers 422 `invalid_request`.
- D6: sessions that are only `created` still block a start.
- CLI `--store` runs don't see live sessions.
- The run timeout keeps counting while a run is paused.
- Item threads are non-daemon. Queued work is cancelled on shutdown, but a running item finishes or times out.
  No pool-kill was added because it is not trivial.
- A start failure returns a generic 500 and logs the exception class only.

## Open questions
- G: is "caused" judged over every S8 repeat, and must it be the same wrong block? The helper counts any
  wrong answer on any repeat.
