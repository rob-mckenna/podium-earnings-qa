# Retrieval: PICK_REASONING_EFFORT back to empty; `low` suspended (M6)

- **Decision (Rob):** `PICK_REASONING_EFFORT` is set to empty in `infra/app.tf` and `.env.example`, and the §8
  default is now `""`. Empty sends no `reasoning_effort` on the pick call (the deployment default, as before #108).
  The setting, its validation and the adapter code stay; `low` is **suspended pending the 7-run check**.
- **Why:** the Azure re-run of 7f6189c (`low` deployed) failed Rai's #108 condition (a), "0 confident wrong in all
  7 runs". On the search retriever, static runs 3 and 6, E-101 answered FQ-012 at 0.93 and 0.96 instead of
  FQ-026: the picker chose FQ-012-P1 (search score 0.459) over FQ-026 (0.645), Guard 1 lifted it to FQ-012, and
  with `FAMILY_MARGIN_SEARCH=0` nothing caught it. (The E-114 answers were an artefact of the A/B method; the
  real ask path abstained 14/14.)
- **Next:** Retrieval runs the 7-run unset vs `low` check on the real ask path (E-101, E-114) and a search
  family-margin replay (analysis only). `low` comes back only if Rob decides so on that evidence.
- **Unchanged:** thresholds, margins, models, prompts, §7, the split call.
- **Infra:** plan/apply at the next redeploy (Infra), with the usual plan summary first. The change should be one
  in-place app-setting update (`"low"` → `""`); if the provider shows a perpetual diff on an empty value, Infra
  reports it and we fall back to removing the setting (unset sends nothing too).
