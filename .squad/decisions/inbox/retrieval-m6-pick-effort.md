# Retrieval: PICK_REASONING_EFFORT=low on the candidate pick call (M6, PR F)

- **Decision (Rob, approved):** new §8 setting `PICK_REASONING_EFFORT`, App Service and `.env.example` value
  `low`. It applies to the candidate **pick** call only. The splitter (and grader, coach, key points) never
  send `reasoning_effort`; they keep the deployment default.
- **Allowed values:** `low`, `medium`, `high`, or empty. Empty or unset in the app sends nothing (pre-PR
  behaviour). `none`, `minimal` and anything else fail at config load: in the M6 A/B `none` gave 4 confident
  wrong picks (guardrail 3).
- **Evidence (M6 A/B, 136 labelled parts, search candidates, deployed guards, 0.70):** unset 130 strict /
  134 lenient / 0 wrong; `low` 130 / 135 / 0 wrong; pick p50 1337 → 1203 ms, p95 1984 → 1848 ms.
  Five picks changed with `low` (E-004, E-059 raw child → parent, same final answer; E-017 FQ-016-P1 →
  FQ-016; E-035 FQ-004-P1 → abstain; E-116 abstain → FQ-003; SIM-A S-19 part 2 FQ-019 0.68 → 0.72). Single
  run, within run-to-run noise; Rai reviews the changed picks, and the 7-run Azure check rides with the
  approved static + live re-run.
- **Unchanged:** thresholds, margins, models, §7, the split call, prompts.
- **Not a D2 fix:** ~0.14 s against a p95 gap of several seconds.
- **Infra:** `PICK_REASONING_EFFORT = "low"` added to `infra/app.tf`; plan/apply at the next redeploy (Infra).
