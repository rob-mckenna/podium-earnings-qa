# Synthetic demo data — Contoso Health 4Q FY2026 earnings call

All companies, people, analysts, analyst firms and figures are **fictional**. Regenerate everything with
`python scripts/generate_synthetic_data.py` (deterministic, seeded; Python stdlib + reportlab). Agents treat
`data/` as read-only unless asked.

## Files

| File | Records | What it is | Used by |
|---|---|---|---|
| `focus_questions.pdf` | 43 pages, landscape | The IR collateral: cover ("Text in grey highlight is internal only"), index with page refs, 5 executive placemats (pp. 3–7), one page per focus question (four topics span "(1 of 2)/(2 of 2)"), "Return to Index" header, `Speaker:` lines, approved-answer bullets, "If pressed on …:" sections, grey-highlighted `[Internal]` lines, footer "©2026 Contoso Health (fictional). Synthetic demo data." | Ingestion (M1/M3); viewer |
| `collateral_layout.json` | 584 paragraphs, 12 grey spans | Document-Intelligence-shaped layout of the PDF (`content`, `pages`, `paragraphs` with `role` + `boundingRegions` polygons in inches, `styles` with grey `backgroundColor`). `podium` / `podium_ground_truth` fields are labels for tests only — the chunker must not rely on them | Mock DI; chunker tests |
| `focus_questions.json` | 32 blocks (26 standard + 6 redirects), 30 if-pressed children, 92 key points, 11 internal notes, 5 placemats | Reference output of ingestion: `id`, `topic`, `section`, `pages`, `speaker`, `canonical_question`, `approved_answer` (bullets), `key_points` [`id`, `text`, `figures[]`, `required`], `if_pressed` [`id`, `trigger`, `answer`], `internal_notes`, `placemat_ref`; plus `placemats[]` | Chunker acceptance; key-point reference; mock store |
| `question_variants.csv` | 225 | `variant_id, focus_question_id, block_id, text, source` — 32 canonical, 128 variants, 7 synonym variants, 30 if-pressed triggers, 28 follow-up phrasings | Search index + pgvector (`doc_type = variant`) |
| `synonyms.json` | 18 groups | Azure AI Search synonym map body (`name`, `format: solr`, `synonyms`) + readable `groups` (MLR/MBR/MCR/medical cost ratio/loss ratio, AOI, PBM, MA, stars, GLP-1, 340B, DCP, EPS, OCF, PDP, …) | Search synonym map; pgvector/mock query expansion; speech phrase list |
| `ir_rules.json` | 6 | Deterministic redirect rules (keywords, priority, `redirect_to`). Evaluated before retrieval, per sub-question | Retrieval core |
| `reminders.json` | 10 | Keyword-triggered approved reminder cards (Medicaid, 340B, GLP-1, stars, guidance discipline, PBM reform, store closures, quiet period, client confidentiality, medical cost ratio) with `cooldown_seconds` | Live mode |
| `analyst_personas.json` | 5 | Fictional analysts and firms with style, focus sections, follow-up / multi-part propensity, interrupt flag, voice hint | Rehearsal; live script |
| `live_simulation_script.json` | 2 sessions, 51 segments, 17 questions, 20 sub-questions | Multi-speaker call (operator, analysts, executives) with timing offsets, crosstalk/noise markers, multi-part questions, nested follow-ups, expected matches and reminders | Live scripted mode; live eval |
| `eval_set.jsonl` | 123 | Held-out retrieval set: 52 paraphrase, 12 synonym, 28 follow-up (→ if-pressed child, with `context_id`), 12 redirect, 10 out-of-scope (`ABSTAIN`), 9 multi-part (with labelled `parts`) | Retrieval eval + A/B |
| `practice_answers.jsonl` | 60 (15 focus questions × 4) | Executive answers labelled per key point (`covered`/`partial`/`missing`/`incorrect`): 15 correct paraphrases (incl. a spoken-number transcript), 15 wrong figures, 15 omissions, 15 mixed (vague → partial, contradiction → incorrect). 14 voice-style, 46 text | Grading eval |
| `executives.json` | 6 | Jordan Avery (CEO), Morgan Lee (CFO), Elena Ortiz (President, Health Benefits), Priya Raman (President, Pharmacy Services), Dr. Nia Okafor (President, Care Delivery), Sam Whitaker (VP, IR) | Speaker attribution; placemats |
| `company_facts.json` | — | Fictional headline metrics referenced by the answers | Display, sanity checks |

**IDs:** focus questions `FQ-001`…`FQ-026`, redirects `FQ-R01`…`FQ-R06`, if-pressed children `<parent>-P<n>`,
key points `<block>-KP<n>`, placemats `PM-CEO|PM-CFO|PM-HB|PM-PS|PM-CD`, eval items `E-nnn`, practice answers
`PA-nnn`, reminders `REM-nn`, analysts `AN-n`.

**Internal-only text:** every internal line has a grey background rectangle behind it *and* starts with
`[Internal]`, so both detection paths (DI style background colour; marker fallback) can be tested. It must never
appear in the index, embeddings, prompts, Executive API responses or Executive page images.

## Behaviours the demo must prove

| Area | Input | Expected |
|---|---|---|
| Retrieval — exact | Canonical question (e.g. FQ-001's) | That block, confidence ≥ threshold, approved bullets verbatim, page highlighted |
| Retrieval — synonym | "Was the fourth-quarter MCR in line …?", "Where did DCP end the year?" | FQ-003 / FQ-003-P2 via the synonym map |
| Retrieval — redirect | "Are you looking to sell the retail business?" | Rule fires first → FQ-R01, `deterministic: true`, `rule_id` shown |
| Retrieval — abstain | "What is your international expansion strategy in Europe?" | "No approved answer — route to IR"; nothing generated |
| Retrieval — multi-part | E-115…E-123 | Every labelled part matched (redirect parts deterministic) |
| Retrieval — follow-up | "What would put you at the low end of the EPS guide?" after FQ-001 | FQ-001-P1 (if-pressed child) |
| Grading — wrong figure | PA-006 ("88.6%") | KP1 `incorrect` via the deterministic figure check |
| Grading — omission | PA-007 | KP4 `missing` |
| Grading — paraphrase | PA-005 (spoken numbers), every `paraphrase_correct` | All `covered`; never penalised |
| Grading — approximation | PA-016 ("a little over 26 million") | `partial`, not `incorrect` |
| Live — multi-part split | SIM-A Taylor Brooks | FQ-003 + FQ-003-P1 |
| Live — follow-up → if pressed | SIM-A Avery Chen | FQ-001-P1, then nested FQ-001-P2 |
| Live — crosstalk / noise | SIM-A "Sorry - go ahead", Jamie Rivera `[line noise]` | Not a question / FQ-019-P1, then FQ-019 or abstain (never another block) |
| Live — reminder card | 340B, Medicaid, GLP-1 segments | REM-02, REM-01, REM-03 shown to IR and executive |
| Live — redirect + abstain | SIM-B | FQ-R01, FQ-R05, FQ-R02, FQ-R04 deterministic; Europe → abstain → "Take offline" |

## Demo targets (Azure mode)

| Metric | Target | Data |
|---|---|---|
| Top-1 accuracy, in-scope (paraphrase, synonym, follow-up incl. acceptable parent, redirect) | ≥ 90% | `eval_set.jsonl` |
| Abstain precision (abstentions that were correct) and no answer on `ABSTAIN` items | ≥ 95% | `eval_set.jsonl` |
| Redirect recall | 100% | `eval_set.jsonl` |
| Multi-part coverage (all parts correct) | ≥ 80% | `eval_set.jsonl` |
| Grading: `missing` recall | ≥ 90% | `practice_answers.jsonl` |
| Grading: false-incorrect rate (points labelled covered/partial judged incorrect) | ≤ 5% | `practice_answers.jsonl` |
| Grading: wrong-figure detection | 100% | `practice_answers.jsonl` (`wrong_figure`) |
| Live gate: question close → first candidate (p95, max reported beside it; last-word latency also reported; see `SQUAD_BOOTSTRAP.md` §3.7) | single-part ≤ 2500 ms (n ≥ 100); multi-part ≤ 3500 ms (PROVISIONAL while n < 30; n = 0 not valid) | `live_simulation_script.json` |

Mock mode reports the same metrics but is not held to the Azure targets, except: redirect recall 100%,
wrong-figure detection 100% and false-incorrect ≤ 5% (all deterministic).
