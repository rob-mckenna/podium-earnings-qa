### 2026-11-25: Speculative part-0 pick during the model split (M6 latency option D, PR I)
**By:** Retrieval (requested by Rob McKenna; plan "J + D + warm-up/Searching" approved by Rob)
**What:**
- In live mode only, when `_split` falls through to the chat model splitter, part 0 is answered on daemon
  threads in parallel with the split. There are at most two guesses of its text: the question body (from the
  first sentence ending in "?") and the body's first clause (up to the first `QUESTION_JOIN`). Each guess has
  any leading "And", "So,/Also,/Then," or "First,/Second,/Firstly,/Secondly,/Finally,/Lastly," removed (every
  marker but a bare "And" needs a following comma, so "So far this year, …" keeps "So"; Rai). A guess that
  hits an IR rule is not run.
- **Match rule (conservative; a deviation from Lead's D2, logged here before the PR).** A guess's answer is used
  only if the split's part 0 has *exactly the same words*: equal after lowercasing, keeping letters and digits
  only, and removing the leading words listed above. It must also take no IR rule and no topic carry
  (retrieval text = part text). Lead's D2 allowed a preamble ("Two on medical cost.") in the picker input. This
  rule does not: a preamble, a greeting the normaliser left in, or an addressed name ("Priya,") must be in both
  texts or the guess is discarded. The picker input on a used guess therefore differs from the real part only
  in case, punctuation, spacing and those leading words.
- Otherwise part 0 is answered on its own text as before. A discarded guess is never waited for and never
  published, and it writes no `match_log` row (its rows sit in a private sink). It does still emit its trace
  spans (embed, search, pick under `retrieval.speculative_part0`) and the DEBUG "pick rationale" line; neither
  contains internal-only text (spoken question text and redacted candidates only). To leave discarded picks out
  of trace analysis, filter on the part span's `podium.speculative=discarded`. A guess whose picker call
  failed (AzurePicker's `abstain(PICK_CALL_FAILED)` after a 429, timeout or error) counts as a failed guess,
  so part 0 reruns on the real text; a genuine model abstain is still the guess's answer. A guess whose
  thread cannot start is skipped (span event `speculative_part0_not_started`) and the question goes on as
  before (Lead, Security, Rai review). A used guess writes its one `match_log` row with
  the live timings (`split_ms` = the split; `total_ms` = split start to part 0 ready), into J's deferred sink
  when one is active. Nothing is published before close (J holds the events). Span
  `retrieval.speculative_part0` has `podium.speculative_guess` = clause|body; `podium.speculative` =
  used|discarded.
- **Call budget (#106):** it does not need to count speculative calls. `LIVE_BUDGET` is per attempt (timeouts,
  1 retry, retry-after cap), not a call count. Guesses inherit it through `contextvars.copy_context`, which a
  test pins. Worst-case latency is unchanged: a rejected guess is never awaited, and a used guess gives
  max(split, part 0) instead of their sum. The cost is up to 2 extra embed + search + pick per model-split
  question (28/119 live samples, about 24%). Chat TPM/429 pressure rises; the existing retry handles it.
  Recommend checking the chat deployment's TPM quota before the Azure rerun.
- New §8 switch `LIVE_SPECULATIVE_PART0` (default `true`; `.env.example`, `infra/app.tf`, §3.4 text). Settings
  name follows the `LIVE_*` pattern; a test pins the four places. No plan or apply.
**Evidence:**
- Mock: on 123 eval_set rows in live mode, D on vs off gives identical per-part decisions (0 rows differ). D
  adds 0 confident wrong answers; the 6 mock-picker baseline misses (E-032/049/059/094/095/101, all single
  part, where D never runs) are the same both ways. 15/15 guessed rows used the guess. Mock live eval (both
  retrievers, virtual clock): identical behaviours and metrics on vs off.
- Guess-match rate (proxy; the Azure re-run logs no split texts): 20/20 model-split utterances match their
  labelled part 0 (live S-11, S-16, S-19, S-22; eval E-004, 007, 013, 020, 021, 027, 070, 115–123). That is
  28/28 live model-split samples.
- Replay of `latency-info.json` (read-only): J alone 3260; **J + D 2258** (Lead's figure reproduced); S-22
  guesses all rejected 2782; +15% on every pick 2506; both 2956; only S-11 used 2963. **The pass depends on
  the real Azure spans matching.** The Azure rerun must read `podium.speculative`.
**Fallback (Rob):** J + whole-question pick + single-part gate, or `LIVE_SPECULATIVE_PART0=false`.
**Adjacent (not fixed):**
- Static E-101 search confident wrong (family_margin_search 0) and E-114 in the A/B method.
- The picker null/0.0 pattern.
- Split collapse on E-118/E-120/E-122.
- Mic-mode early-run cost (Backend, #111).
- The mock live eval's behaviours FAIL (S-11 part 1, S-8 part 1 abstain) predates D: same on the J baseline.
**Why:** Gate p95 needs ≈1463 ms cut. D removes the split from part 0's critical path when the guess is right
and costs nothing in latency when it is wrong. Rai reviews the lead-in cases (PR body).
