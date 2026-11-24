# Work Routing

How to decide who handles what.

## Routing Table

| Work Type | Route To | Examples |
|-----------|----------|----------|
| Architecture, contracts (§6/§7), milestone planning, issue triage, PR review gate | Lead | API shape changes, decisions.md open questions, M8 README |
| FastAPI app, adapters, ingestion, grading, voice/realtime + audio proxy, live pipeline | Backend | `app/**` (not `static/`, not `eval/`, not `retrieval/`), `requirements*.txt`, `Dockerfile`, `scripts/run-local.sh`; M0, M1, M3–M6 |
| Retrieval core: splitter, topic carry, candidate retrieval, picker prompts and guards, confidence/support flags | Retrieval | `app/retrieval/**`; retrieval revisions when the author is locked out |
| Vanilla JS/HTML/CSS UI, viewer overlay, AudioWorklet, IR console, exec iPad view, eval dashboard | Frontend | `app/static/**`; UI of M1, M3–M8 |
| Terraform, plan/apply under guardrail 12, app packaging/deploy, preflight | Infra | `infra/**`, `scripts/package-app.sh`, `scripts/preflight.sh`; M2 |
| Tests, evaluation harness, latency and labelled-data analysis | Tester | `tests/**`, `app/eval/**`, `scripts/run-eval.sh`; M7 |
| Guardrail review: infra PRs, every plan before apply, auth/redaction/audio/logging changes | Security | Review-only; blocking gate on M2 and on auth/redaction diffs |
| Durable decision merge | Scribe | `.squad/decisions.md` inbox merge |
| RAI / content safety review | Rai | Coaching prompts, persona prompts, user-facing AI labels |

## Milestone Ownership

| Milestone | Owner | Contributors | Blocking review |
|-----------|-------|--------------|-----------------|
| M0 Scaffold + mock mode | Backend | Frontend (role switcher shell), Tester (pytest/ruff) | Lead |
| M1 Ingestion + viewer | Backend | Frontend (viewer), Tester | Lead + Security (redaction) |
| M2 Infrastructure | Infra | — | Security (PR and plan) |
| M3 Azure adapters + seed + Ask | Backend | Frontend (Ask UI), Infra (deploy) | Lead + Security |
| M4 Flash cards + grading | Backend | Frontend, Tester | Lead |
| M5 Rehearsal voice | Backend | Frontend (AudioWorklet), Rai | Lead + Security (audio proxy) |
| M6 Live call assist | Backend | Frontend (IR console, exec view), Tester | Lead + Security |
| M7 Evaluation + A/B | Tester | Frontend (dashboard), Backend | Lead |
| M8 iPad polish + lab + README | Lead | Frontend, Infra | Security |

Preset installation adds concrete routes for the configured team. Add or edit rows
here only when their agent names also exist in the casting registry.

## Issue Routing

| Label | Action | Who |
|-------|--------|-----|
| `squad` | Triage: analyze issue, assign `squad:{member}` label | Lead |
| `squad:{name}` | Pick up issue and complete the work | Named member |

### How Issue Assignment Works

1. When a GitHub issue gets the `squad` label, the **Lead** triages it — analyzing content, assigning the right `squad:{member}` label, and commenting with triage notes.
2. When a `squad:{member}` label is applied, that member picks up the issue in their next session.
3. Members can reassign by removing their label and adding another member's label.
4. The `squad` label is the "inbox" — untriaged issues waiting for Lead review.

## Rules

1. **One accountable owner per item** — add contributors/reviewers only for concrete bounded needs.
2. **Scribe always runs** after substantial work, always as `mode: "background"`. Never blocks.
3. **Quick facts → coordinator answers directly.** Don't spawn an agent for "what port does the server run on?"
4. **When two agents could handle it**, pick the one whose domain is the primary concern.
5. **"Team, ..." → fan-out.** Spawn all relevant agents in parallel as `mode: "background"`.
6. **Anticipate downstream work.** If a feature is being built, spawn the tester to write test cases from requirements simultaneously.
7. **Issue-labeled work** — when a `squad:{member}` label is applied to an issue, route to that member. The Lead handles all `squad` (base label) triage.
