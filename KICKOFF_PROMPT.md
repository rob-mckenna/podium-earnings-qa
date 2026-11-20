# Kickoff prompt (paste into `copilot --agent squad`)

Copy everything between the lines into the Squad session after `squad init`. If Squad or Copilot CLI is not
approved in your organization, use the GitHub Copilot coding agent instead (see `README.md` → "Fallback").

---

I'm starting a new project. Read `SQUAD_BOOTSTRAP.md` end to end first, then `data/README.md`,
`HANDS_ON_LAB.md` and `.github/copilot-instructions.md`. These files are the source of truth.
Use the MCP servers in §12 (`mslearn`, `terraform`, `azure-mcp`) to verify SDKs, API versions and
Terraform resources before coding; confirm with `/mcp list` which ones are connected and tell me if any are missing.

**What we're building:** Podium — a full, demo-ready earnings-call executive preparation and live-call assist
application on Azure. Approved IR collateral is the only source of truth. Capabilities: collateral ingestion
(Document Intelligence layout → structure-aware blocks, "If pressed on …" children, placemats, internal-only
text detection and redaction) with a page viewer that highlights the matched block; a shared retrieval core
(IR rules → Azure AI Search hybrid + semantic + synonym map, with a pgvector retriever behind the same
interface for A/B → model picks among candidate IDs only → verbatim approved block or abstain); Practice
(Ask, Flash cards with point-by-point grading, voice Rehearsal with an analyst persona via a realtime voice
model, optional gpt-live-1); Live call assist (scripted or microphone → transcription → question
segmentation → candidates → IR confirms/overrides → executive iPad view over WebSocket, reminder cards,
discussion tracker, audit, latency); Entra sign-in with roles Executive, IR, Admin; an evaluation dashboard;
and a full offline mock mode. Data is synthetic (Contoso Health, fictional) and already in `data/`.
`infra/` is empty: you will write the Terraform to §9.

**Team:** Propose a small team (5–7) matching §11: Lead/Architect, Backend (including voice/realtime work),
Frontend, Infra, Tester/Eval, Security reviewer, plus Scribe. Put each member's model in their charter's
`## Model` section as listed in §11.

**Hard rules (from §2 — record them in `.squad/decisions.md` as the first decisions):**
1. Approved collateral is the only answer source; answer text always comes from PostgreSQL by block ID. Models only pick among candidate IDs, split questions, grade/coach in Practice, and voice the analyst persona.
2. Live mode never generates answers — approved text verbatim, confirmed by a human.
3. IR rules run before retrieval and are deterministic; abstain below threshold; never guess.
4. Internal-only (grey-highlighted / `[Internal]`) text never reaches the index, embeddings, prompts or the Executive role (including page images).
5. Figures are shown on screen from the approved block, never trusted from speech.
6. Keyless (system-assigned managed identity, local auth disabled) and private endpoints only; only the web app is public, behind Entra sign-in.
7. No Azure Storage accounts; the PDF is stored in PostgreSQL. No Foundry Agent Service, no multi-agent runtime in the app.
8. Foundry resource + Foundry project only — never hubs or `MachineLearningServices` resources.
9. Real time uses native WebSockets from FastAPI; no relay service.
10. No npm in the app: no `package.json`, no `node_modules`, no `npm`/`npx`, no CDN `<script>` tags, no PDF.js; vanilla HTML/CSS/JS, no build step. Python packages pinned exactly and installed from `<approved-python-index-url>`.
11. The squad writes and deploys the Terraform under guardrail 12: confirm the demo subscription first, apply only a saved plan after posting its summary, stop and ask on any destroy/replace or change outside the demo resource group; infrastructure changes through Terraform only. `terraform destroy` and `az group delete` are human-only.
12. Everything runs offline with `MOCK_AZURE=true`; synthetic data only.

**First session deliverables (stop after these and wait for my review):**
1. The team roster and routing (who owns which folders and which milestones).
2. Milestones **M0–M8** (§10) as GitHub issues with acceptance criteria, owners and dependencies (M2 parallel
   with M0/M1; M3 needs M1 + applied M2). Create the issues if `gh` is authenticated; otherwise write them to
   `docs/plan.md`.
3. `.squad/decisions.md` seeded with the hard rules and these open questions, each with a proposed answer and
   how it will be verified:
   - Document Intelligence grey-highlight detection: which API version/feature returns background colour; marker fallback.
   - Realtime voice and transcription model names/versions available in the target region (`voice_model`, `transcribe_model`), realtime endpoint/query parameters and event names.
   - gpt-live adapter design: turn inference without a turn-completed event, `delegation: {type: "client"}`, thinking vs commentary use.
   - PostgreSQL Entra auth from App Service (system identity as Entra admin, role name, token refresh in the pool).
   - Page-image rendering library and pins (`pypdfium2`, `Pillow`), DPI, redaction of internal regions.
   - Approved feeds: `<approved-python-index-url>`, `<approved-npm-registry-url>` (developer tooling only), approved Copilot CLI and Squad CLI versions, approved container registry for the `Dockerfile`.
   - Egress path for route-all outbound (Entra metadata, build-time pip) and Easy Auth without a client secret.
   - azurerm version and Foundry role names (`Foundry User` vs `Azure AI User`).
   - MCP servers: which of `mslearn`, `azure-mcp`, `terraform` are connected; approved versions to pin in `.github/mcp.json`.
   - Deployment scope: demo subscription ID, resource group name, region, and whether my account can create the
     Podium app registration and assign users (if not, those two steps stay with me).
4. Then start two streams in parallel, one PR each, and summarise what to review:
   - **M0** (scaffold + mock mode) on branch `squad/m0-scaffold`: layout, config, adapter Protocols with mocks,
     `/healthz`, mock auth + role switcher, pytest + ruff passing, `scripts/run-local.sh`, `Dockerfile`, pinned
     `requirements.txt`.
   - **M2** (infrastructure) on branch `squad/m2-infra`: the Infra member writes `infra/` exactly to §9 (variables
     and outputs named as listed), `infra/README.md` and `scripts/package-app.sh`; runs
     `terraform init`, `fmt`, `validate` and the §9.5 static checks. The Security reviewer reviews it against the
     guardrails. Do not `apply` until I have reviewed the PR; then run `terraform plan -out tfplan`, show me the
     summary and apply when I approve.

Work in parallel where it is safe (Frontend can build pages against the mock API in §7 while Backend builds the
ingestion and retrieval core). Verify current SDK APIs before coding. Keep `HANDS_ON_LAB.md` accurate whenever
behaviour changes. Ask me before changing scope, contracts, the §9 variable/output names, SKUs or network posture.

---

## Follow-up prompts (one per milestone)

| When | Prompt |
|---|---|
| M0 merged | `Team, M0 is merged. Start M1 (collateral ingestion + viewer) per §10. Chunker and redaction tests first, using data/collateral_layout.json and podium_ground_truth. Prove the Executive role never receives internal text or full page images. PR when done.` |
| M2 reviewed | `Team, the M2 PR looks good. Infra: confirm the demo subscription, run preflight and terraform plan -out tfplan, show me the summary, and apply when I approve. Fix any errors or policy denials without changing variable/output names, re-run fmt/validate and the §9.5 checks, and update the PR with what changed and why. Post terraform output when done.` |
| M2 applied | `Team, M2 is applied. Start M3: Azure adapters, ingest + seed from inside the VNet, Ask mode, /readyz and /api/diag/network. Deploy with package-app.sh, run ingest + seed, and verify /readyz and /api/diag/network yourselves. Tell me only the steps that need me (app registration, user assignment, approvals).` |
| M3 merged | `Team, start M4 (flash cards + grading). Run the grading suite on data/practice_answers.jsonl in mock mode, then give me the commands to run it on Azure. Report false-incorrect on paraphrases and missing/incorrect recall before and after tuning.` |
| M4 merged | `Team, start M5 (rehearsal voice). Realtime adapter first behind the VoiceSession Protocol, fake coach in mock mode, then the gpt-live adapter if enable_gpt_live is true. Figures always from PostgreSQL on screen.` |
| M5 merged | `Team, start M6 (live call assist). Scripted session SIM-A then SIM-B end to end (IR console + exec view + reminders + audit + latency), then microphone. Show me the per-stage latency table.` |
| M6 merged | `Team, start M7. Build the evaluation dashboard, run all suites with RETRIEVER=search and pgvector, store results, and summarise the A/B differences with per-item examples.` |
| M7 merged | `Team, start M8. Walk HANDS_ON_LAB.md step by step against the deployed app, fix every mismatch, polish the iPad views, and update README.` |
| Any time | `Team, show me the decisions log changes since the last PR and anything blocked on me.` |
