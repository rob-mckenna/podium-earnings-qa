# Synthetic demo data — Contoso Health Q4 FY2026 earnings call

All companies, people, analysts, firms and figures are **fictional**.

| File | Rows | What it is | Loaded into |
|---|---|---|---|
| `focus_questions.json` | 30 | IR-approved focus questions: 24 standard + 6 deterministic redirects (`FQ-R01..R06`). `approved_answer` is the ONLY text ever shown as an answer. | SQL `focus_question` (authoritative) + Search (canonical text) |
| `question_variants.csv` | 150 | Many-to-one phrasings (canonical + 4 variants per focus question). | Search index `focus-questions` (one doc per variant, with vector) + SQL `question_variant` |
| `ir_rules.json` | 6 | Deterministic IR rules (keyword triggers, priority, redirect target). Evaluated BEFORE retrieval. | SQL `ir_rule` |
| `executives.json` | 6 | Executive roster and answer owners. | SQL `executive` |
| `analysts.json` | 6 | Fictional sell-side analysts. | Live simulation |
| `live_simulation_script.json` | 2 sessions / 15 questions | Scripted analyst questions for live mode (`SIM-A` core, `SIM-B` curveballs incl. 1 abstain). | Live simulator |
| `eval_set.jsonl` | 70 | Held-out test set: 60 paraphrases/redirects never seen in the index, 6 out-of-scope (`ABSTAIN`), 4 long multi-part analyst questions. | Evaluation harness |
| `company_facts.json` | — | Fictional headline metrics referenced by the answers. | Display only |

## Expected behaviour (the demo contract)

| Input | Expected |
|---|---|
| Paraphrase of a focus question | Top-1 = that `FQ-xxx`, confidence ≥ threshold, approved answer shown verbatim |
| Question tripping an IR rule | Rule fires first → redirect `FQ-Rxx` shown, with rule ID displayed ("deterministic") |
| Out-of-scope question | **Abstain**: "No approved answer — IR alerted", no text generated |
| Long multi-part question | Primary topic ranked #1, secondary shown in alternatives |

Targets for the POC on `eval_set.jsonl`: top-1 accuracy ≥ 90%, abstain precision 100% (never answer an
`ABSTAIN` item), redirect recall 100%, p95 practice latency < 2.5 s.
