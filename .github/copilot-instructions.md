# Copilot instructions — Podium (earnings-call preparation and live-call assist)

These instructions apply to every agent working in this repository: GitHub Squad members in Copilot CLI and
the GitHub Copilot coding agent. `SQUAD_BOOTSTRAP.md` is the source of truth; read it before planning. Log
any deviation in `.squad/decisions.md` (or the PR description when using the coding agent) **before** acting.

## Product guardrails
1. **Approved collateral is the only answer source.** Answer text shown to users is read from PostgreSQL by
   block ID. Models may only pick among candidate IDs, split multi-part questions, decompose key points,
   grade/coach in Practice, and voice the analyst persona. Model output is schema-validated JSON; an ID outside
   the candidate set means abstain.
2. **Live mode never generates.** Approved text verbatim, shown only after a human (IR or executive) confirms.
3. **IR rules first, abstain below `MATCH_CONFIDENCE_THRESHOLD` (0.70).** Never guess.
4. **Internal-only text** (grey highlight or `[Internal]`) never reaches the search index, embeddings, prompts,
   Executive API responses or Executive page images.
5. **Figures on screen come from the approved block**, never from speech.
6. Synthetic data only (Contoso Health, fictional). No real companies, people or financials.

## Platform guardrails
7. **Keyless and private:** `DefaultAzureCredential` with the App Service system-assigned identity; local/key auth
   disabled everywhere; private endpoints for every data plane; only the web app is public, behind Entra sign-in
   (roles `Executive`, `IR`, `Admin`, enforced server side).
8. **No Azure Storage accounts for app data or features** (the PDF and page images live in PostgreSQL). One
   exception (#145): a single Terraform-state-only account from `bootstrap/state/` (never `infra/`): public
   network access disabled, blob private endpoint + `privatelink.blob.core.windows.net` linked to the VNet,
   shared key disabled (Entra only, `use_azuread_auth = true`), versioning + soft delete, `CanNotDelete` lock.
   Until state is migrated: local state, backup before apply, one Terraform process at a time.
9. **Foundry resource + Foundry project only — never hubs** (`Microsoft.CognitiveServices/accounts` kind
   `AIServices` + `accounts/projects`; no `Microsoft.MachineLearningServices/*`, no `azure-ai-ml`, no connection
   strings). **No Foundry Agent Service.**
10. **Real time = native FastAPI WebSockets** (single instance; Azure Managed Redis is the documented scale-out
    path, not deployed). No relay services.

## Package restrictions
11. **No npm in the app:** no `package.json`, `node_modules`, `npm`/`npx` commands, CDN `<script src="http…">`
    tags or files vendored from npm (PDF.js included). Front end = plain HTML/CSS/vanilla JS, no build step.
12. **Python:** exact pins (`==`) in `requirements.txt`; install only from `PIP_INDEX_URL=<approved-python-index-url>`.
    Verify each package's current API before use. Do not add packages that need Node.js.
13. Developer CLIs (Copilot CLI, Squad CLI) come only from `<approved-npm-registry-url>` at approved versions.
    Never suggest "latest" tags, unpinned upgrades, or alternative installers to bypass policy.

## Infrastructure and Azure
14. The squad **writes and deploys** Terraform in `infra/` to `SQUAD_BOOTSTRAP.md` §9 (guardrail 12) and keeps the
    variable/output names. Agents run `init`, `fmt`, `validate`, `tflint`/`checkov`, `plan` and `apply`, and the
    `az` commands needed to deploy and operate the demo (`preflight.sh`, `package-app.sh`, app registration).
15. Before any Azure- or Entra-changing command, confirm `az account show` is the demo subscription. Apply only a
    saved plan after posting its summary; stop and ask if it destroys or replaces anything, leaves the demo
    resource group, or changes names, SKUs or network posture. Infrastructure changes go through Terraform only.
    Agents **never** run `terraform destroy`, `az group delete`, deletions outside Terraform, or anything outside
    the demo subscription; those stay with the human.
16. `infra/` must pass: no storage accounts, no hub resources, no relay service (`scripts/preflight.sh` checks).

## Way of working
17. One PR per milestone (M0–M8, `SQUAD_BOOTSTRAP.md` §10); branch `squad/m<N>-<slug>`; tests first for the
    retrieval core, redaction, figure normalisation and the grader guard.
18. Everything must run offline with `MOCK_AZURE=true`; all tests run in mock mode.
19. Every external call: timeout, max 2 retries with jitter, OpenTelemetry span. Never log tokens, credentials,
    audio or internal text.
20. Keep `HANDS_ON_LAB.md` accurate when behaviour changes. Ask the human before changing scope, API contracts,
    §9 names, SKUs or network posture.

## MCP servers (developer tooling, `.github/mcp.json`, `SQUAD_BOOTSTRAP.md` §12)
21. Verify Azure APIs with `mslearn` and Terraform resources with `terraform` before coding; cite the source in the PR.
22. `azure-mcp` is for inspecting and troubleshooting the demo subscription only; make changes through Terraform,
    never through MCP tools, and never delete anything with it.
23. No tokens or secrets in MCP config; no real data in MCP tool calls. The app itself never calls MCP servers.
