# Retrieval — History

## Project context

- Podium: earnings-call preparation and live-call assist for Contoso Health (fictional). Approved IR collateral is the only answer source.
- Stack: Python 3.12 / FastAPI; PostgreSQL + pgvector; Azure AI Search (semantic ranker, standard SKU); Foundry resource + project.
- Joined 2026-11-24 to own retrieval work, starting with the #76 revision (M6 S7: sibling-part topic carry #66 and `low_retrieval_support` #65) after Backend and Tester were locked out.

## Learnings
- 2026-11-25 (PR I, option D): The Azure re-run logs no split texts, only part counts, so a speculative guess-match rate can only be proxied from labelled parts. Log `podium.speculative` on spans so the next rerun measures it directly. The J + D pass (2258) depends on S-22's guesses matching; with them rejected, p95 is 2782.
