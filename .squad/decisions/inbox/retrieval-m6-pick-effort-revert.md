# Retrieval: PICK_REASONING_EFFORT back to empty; `low` suspended (M6)

- **Decision (Rob):** `PICK_REASONING_EFFORT` is set to empty in `infra/app.tf` and `.env.example`, and the §8
  default is now `""`. Empty sends no `reasoning_effort` on the pick call (the deployment default, as before #108).
  The setting, its validation and the adapter code stay; `low` is **suspended** and comes back only by Rob's
  decision.
- **Why:** the 7-run cause check on the real ask path (`RetrievalCore.ask`, search, 7 runs each of unset and `low`)
  showed that `low` causes confident wrong answers on E-114 (expected abstain): with `low` it answered 4/7
  (FQ-013 at 0.86, 0.93 and 0.93; FQ-R01 at 0.97, all above the 0.70 threshold) and abstained 3/7; unset abstained
  7/7. Every wrong `low` pick used 0 reasoning tokens, so `low` sometimes lets the model skip reasoning and guess,
  as `none` did in the M6 A/B. This fails Rai's #108 condition (a), "0 confident wrong in all 7 runs".
- **E-101:** the Azure re-run of 7f6189c (`low`) answered E-101 with FQ-012 instead of FQ-026 in static runs 3
  and 6, which prompted the check. In the check E-101 was correct 7/7 both unset and with `low`, so those two
  misses are not proven to come from `low`; Rob recorded them as known picker variation.
- **Next:** none for `low` unless Rob reopens it; bringing it back would need a guard against zero-reasoning picks
  (a design question for Rai and Lead). The search family-margin replay is analysis only.
- **Unchanged:** thresholds, margins, models, prompts, §7, the split call.
- **Infra:** plan/apply at the next redeploy (Infra), with the usual plan summary first. The change should be one
  in-place app-setting update (`"low"` → `""`); if the provider shows a perpetual diff on an empty value, Infra
  reports it and we fall back to removing the setting (unset sends nothing too).
