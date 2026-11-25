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
   - The part is the question sentence without the pleasantries before it and without a leading "And",
     i.e. exactly `MockSplitter`'s part, so **mock results do not move** (test over every labelled question).
   - No labelled multi-part question in `data/` takes the heuristic path (test). Live script: 13 of 17
     questions skip the model call (S-11, S-16, S-19, S-22 still use it). eval_set: 107 of 123.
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
   These are code constants like `CALL_TIMEOUT_S`, not §8 settings.

## Expected effect (estimate from the §1.3 model, not measured)
Modelled gate p95 ≈ 3.8 s with #104 (part publishing) plus this PR (the model underestimated the measured p95 by
~1.2 s, so realistically ≈ 4–4.5 s); max ≈ 22 s → ≈ 6–8 s. **D2 (2.5 s)
still needs option 4** (reasoning_effort A/B, approved, not started) per §1.4. Azure re-run needed to measure.

## Not changed
§7 events/order, §8 settings, thresholds, models, SKUs, data/.
