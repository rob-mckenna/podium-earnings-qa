# Retrieval — M6 live latency, pipeline-only (PR D)

- **Date:** 2026-11-26
- **Owner:** Retrieval
- **Context:** M6 Azure eval D2 gate failed (search p95 6941 ms vs ≤ 2500 ms). Rob approved the pipeline-only
  options (m6-eval-diagnosis §1.3 options 2, 3, 5) with no §7/§8 change. reasoning_effort A/B (option 4) is
  separate and not started.

## Decisions
1. **Heuristic split first; model splitter only when ambiguous** (§3.4 as written: "heuristics; chat model
   JSON splitter when ambiguous"). `app/retrieval/split_rules.single_question` takes the plainly-one-question
   case: exactly one "?", it ends the utterance, one interrogative at most, no clause-joining conjunction
   (", and", "and is", "or does", "and any", ...), no ";" and no multi-question cue ("two", "first,",
   "separately", "also", ...). Everything else still goes to the model (and falls back to the whole question
   as before).
   - **Never drops content (#106 review B1 / Security N1–N2, Backend fix):** a sentence before the question is
     dropped only when it is a content-free acknowledgement on the explicit allowlist
     `split_rules.ACKNOWLEDGEMENTS` ("Thanks.", "Okay.", "Fair enough.", "That's helpful.", "Understood.", ...).
     Any other earlier sentence (a topic or imperative lead-in such as "Talk about Medicaid." or "On Europe.", or
     a question that speech-to-text ended with ".", e.g. "What is the MBR. How is trend?") sends the utterance
     to the model. So do comma-joined questions that start with an auxiliary ("Is MBR improving, is utilization
     slowing?"); vocatives ("Morgan, could you…") still take the heuristic.
   - The part is the question sentence without those acknowledgements and without a leading "And",
     i.e. exactly `MockSplitter`'s part, so **mock results do not move** (test over every labelled question).
   - No labelled multi-part question in `data/` takes the heuristic path (test). Live script: 13 of 17
     questions skip the model call (S-11, S-16, S-19, S-22 still use it). eval_set: 107 of 123. Measured
          after the B1 fix both on `normalise()`d text (the `RetrievalCore.ask` path) and on raw text. The B1 fix
          alone dropped raw-text live to 12 of 17: S-01's opener "Thanks for taking my question." was not on the
          allowlist (on the `ask` path `normalise()` already strips it, so that path stayed 13 of 17). "thanks for
          taking my question" / "thanks for taking the question" are now on the allowlist, so both measure
          107/123 and 13/17.
   - IR rules still also run on the full question afterwards (`_rule_on_full_question`), unchanged.
   - Span flag `podium.split_heuristic` (no text).
2. **One shared OpenAI client per endpoint** for embed, split, pick (and grade/coach/key points), with
   `keepalive_expiry` 60 s instead of httpx's 5 s, so live calls reuse a warm TLS connection. Transcription
   keeps its own deployment-route client. No warm-up ping at session start (optional in the brief; the pool
   stays warm between questions, and a ping would add a model call per session) — revisit if the Azure re-run
   shows a cold first question.
3. **Live call budget** (`app.resilience.LIVE_BUDGET`, set by `RetrievalCore.ask(mode="live")` via a
   contextvar; other modes unchanged): per-attempt timeout embed 2.5 s, search 2.5 s, chat 6 s; **1 retry**
   (within guardrail 19's max 2) with jitter; Retry-After capped at 1 s. Each limit is ≥ 2.5× the stage's
   measured p95. Worst case per call ≈ 2 × limit + backoff instead of ≈ 3 × 30 s + 2 × 10 s. A call that
   runs out raises; the live session abstains that part and the rest (Rob: search failure mid-call = abstain
   only, #104 behaviour); a picker failure abstains; a splitter failure keeps the whole question.
   These are code constants like `CALL_TIMEOUT_S`, not §8 settings: tunable only by a code change, and picked
   from one Azure run. If the re-run shows abstains from budget timeouts, propose a §8 setting then (Rob).
   - **Search bounds the read (#106 B2, Backend fix):** `client.search(timeout=t)` alone is azure-core's
     RetryPolicy absolute timeout, which only lowers `connection_timeout`; the transport kept the 30 s
     `read_timeout`. The search op now also passes `read_timeout=t` and `connection_timeout=min(10, t)`
     per request (azure-search-documents 12.1.0 forwards call kwargs to `_search_post` → pipeline →
     `RequestsTransport.send`, azure-core 1.41.0 `_requests_basic.py`). Test: a 45 s response through the
     real SDK pipeline is cut at 2 × 2.5 s and the live part abstains.
   - **Retry-After in live (Security N3):** capped at 1 s, so the one retry may reach a throttled (429)
     endpoint before the server asked. Accepted: bounded at 2 requests per call; honouring a longer
     Retry-After would break the live budget and abstain anyway.

## Expected effect (estimate from the §1.3 model, not measured)
Modelled gate p95 ≈ 3.8 s with #104 (part publishing) plus this PR (the model underestimated the measured p95 by
~1.2 s, so realistically ≈ 4–4.5 s); max ≈ 22 s → ≈ 6–8 s. **D2 (2.5 s)
still needs option 4** (reasoning_effort A/B, approved, not started) per §1.4. Azure re-run needed to measure.

## Not done / revisit
- **IR-rule pre-check before the split** (diagnosis plan) was deliberately not done: all four SIM-B redirects
  now take the heuristic path, so it would save no model call on the script. IR rules still run per part and on
  the full question.
- **Managed-identity token fetch is not bounded by the live budget** (Lead N2): the first call of a process
  fetches a token in `BearerTokenCredentialPolicy` / `get_bearer_token_provider` before the transport, so
  neither per-attempt limit covers it. If the Azure re-run still shows a slow first question, prefetch a token
  at session start (no model call) rather than a warm-up ping.

## Not changed
§7 events/order, §8 settings, thresholds, models, SKUs, data/.
