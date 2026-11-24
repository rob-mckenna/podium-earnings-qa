# Tester: #76 topic carry — single-part skip and generic-word stoplist

- **Date:** 2026-11-24
- **PR:** #76 (S7), revision after Lead R1 (comment 7125258369) and Rai 🟡 (7125004739)
- **Decision:** The #66 topic carry never runs on a question that splits into fewer than 2 parts. Topic-name words in
  `GENERIC_TOPIC_WORDS` (`app/retrieval/topic.py`: quarter, fourth, results, summary, season, guidance, outlook, part,
  share, value, based, care, business, growth, cost, services, program) are never carried; they still count as a
  part's own topic, which only suppresses a carry.
- **Rule for adding words:** call framing/pleasantry vocabulary, or a broad business word that names no single
  collateral topic on its own. No per-question rules.
- **Why:** a carried "results" made "Great results. Is acuity stabilizing, and what about headcount?" answer FQ-022
  (Fourth-quarter results summary) in mock. After the change the carry touches only E-004, SIM-A Q6 part 2 and SIM-A Q7.
- **Open:** out-of-vocabulary topic switches (Europe, M&A, turnover) are still carried; Azure eval (R2) decides. If any
  flips to confident-wrong, fallbacks are: drop the preamble from the carry source, extend the stoplist, then Rai's
  labelled picker hint.