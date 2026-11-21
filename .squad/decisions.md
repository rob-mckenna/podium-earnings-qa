# Squad Decisions

## Active Decisions

### 2026-11-20: HR-01 — Approved collateral is the only answer source
**By:** Rob McKenna (kickoff, via Copilot)
**What:** Answer text shown to users is always read from PostgreSQL by block ID. Models only (a) pick among candidate IDs, (b) split multi-part questions, (c) grade/coach in Practice (and decompose key points at ingestion), (d) voice the analyst persona. Model output is schema-validated JSON; an ID outside the candidate set = abstain.
**Why:** Hard rule from SQUAD_BOOTSTRAP.md §2.1. Non-negotiable; deviations need a logged decision and human approval first.

### 2026-11-20: HR-02 — Live mode never generates
**By:** Rob McKenna (kickoff, via Copilot)
**What:** Live shows approved text verbatim, only after a human (IR, or the executive when gate=exec) confirms. No generated prose, grading or coaching in Live.
**Why:** Hard rule from SQUAD_BOOTSTRAP.md §2.2. Non-negotiable; deviations need a logged decision and human approval first.

### 2026-11-20: HR-03 — IR rules first; abstain; never guess
**By:** Rob McKenna (kickoff, via Copilot)
**What:** `ir_rules.json` keyword rules are deterministic and run before retrieval (per sub-question); a hit returns the redirect block with `rule_id`, `deterministic: true`, no model call. Below `MATCH_CONFIDENCE_THRESHOLD` (0.70) or model `null` → `abstained: true`.
**Why:** Hard rule from SQUAD_BOOTSTRAP.md §2.3–2.4. Non-negotiable; deviations need a logged decision and human approval first.

### 2026-11-20: HR-04 — Internal-only text never leaks
**By:** Rob McKenna (kickoff, via Copilot)
**What:** Grey-highlighted / `[Internal]` text is stored only in `block_internal`; never in the search index, embeddings, prompts, Executive API responses or Executive page images (redacted variant only). IR/Admin may see it, clearly marked.
**Why:** Hard rule from SQUAD_BOOTSTRAP.md §2.5. Non-negotiable; deviations need a logged decision and human approval first.

### 2026-11-20: HR-05 — Figures come from the screen
**By:** Rob McKenna (kickoff, via Copilot)
**What:** Figures needed by the executive in Rehearsal and Live are displayed from the approved block; figures spoken by a voice model are never trusted.
**Why:** Hard rule from SQUAD_BOOTSTRAP.md §2.6. Non-negotiable; deviations need a logged decision and human approval first.

### 2026-11-20: HR-06 — Keyless and private
**By:** Rob McKenna (kickoff, via Copilot)
**What:** `DefaultAzureCredential` with the App Service system-assigned identity; local/key auth disabled on every service; no keys/SAS/passwords/secret connection strings; private endpoints for every data plane; only the web app is public, behind Entra sign-in (roles Executive, IR, Admin enforced server side).
**Why:** Hard rule from SQUAD_BOOTSTRAP.md §2.7. Non-negotiable; deviations need a logged decision and human approval first.

### 2026-11-20: HR-07 — No storage accounts; no Agent Service; no multi-agent runtime
**By:** Rob McKenna (kickoff, via Copilot)
**What:** No Azure Storage accounts anywhere (PDF + page images in PostgreSQL `bytea`; no blob backend for state). No Foundry Agent Service and no multi-agent runtime in the app — a fixed, testable pipeline of explicit calls.
**Why:** Hard rule from SQUAD_BOOTSTRAP.md §2.8, §2.10. Non-negotiable; deviations need a logged decision and human approval first.

### 2026-11-20: HR-08 — Foundry resource + project only — never hubs
**By:** Rob McKenna (kickoff, via Copilot)
**What:** `Microsoft.CognitiveServices/accounts` kind `AIServices` (project management enabled) + `accounts/projects`. No `Microsoft.MachineLearningServices/*`, no azurerm hub resources, no `azure-ai-ml`, no connection strings.
**Why:** Hard rule from SQUAD_BOOTSTRAP.md §2.9, §3.1. Non-negotiable; deviations need a logged decision and human approval first.

### 2026-11-20: HR-09 — Real time = native FastAPI WebSockets
**By:** Rob McKenna (kickoff, via Copilot)
**What:** No SignalR/Web PubSub or other relay service. Single instance; Azure Managed Redis is the documented (not deployed) scale-out path.
**Why:** Hard rule from SQUAD_BOOTSTRAP.md §3.7. Non-negotiable; deviations need a logged decision and human approval first.

### 2026-11-20: HR-10 — No npm in the app; exact Python pins
**By:** Rob McKenna (kickoff, via Copilot)
**What:** No `package.json`, `node_modules`, `npm`/`npx`, CDN `<script>` tags, or PDF.js in the app; vanilla HTML/CSS/JS with no build step. Python packages pinned `==` and installed only from `<approved-python-index-url>`.
**Why:** Hard rule from SQUAD_BOOTSTRAP.md §2.11. Non-negotiable; deviations need a logged decision and human approval first.

### 2026-11-20: HR-11 — Squad deploys Terraform under guardrail 12
**By:** Rob McKenna (kickoff, via Copilot)
**What:** Confirm `az account show` is the demo subscription before any Azure/Entra change; apply only a saved plan after posting its summary; stop and ask on any destroy/replace, change outside the demo RG, or change to names/SKUs/network posture. Infra changes through Terraform only. `terraform destroy` and `az group delete` are human-only.
**Why:** Hard rule from SQUAD_BOOTSTRAP.md §2.12. Non-negotiable; deviations need a logged decision and human approval first.

### 2026-11-20: HR-12 — Offline-first, synthetic only
**By:** Rob McKenna (kickoff, via Copilot)
**What:** Everything runs offline with `MOCK_AZURE=true`; all tests run in mock mode. Synthetic data only (Contoso Health, fictional).
**Why:** Hard rule from SQUAD_BOOTSTRAP.md §2.13–2.14. Non-negotiable; deviations need a logged decision and human approval first.

### 2026-11-20: Team cast (descriptive names)
**By:** Rob McKenna (confirmed)
**What:** Lead, Backend, Frontend, Infra, Tester, Security + Scribe, Ralph, Rai, Fact Checker. Models per §11 in each charter and `.squad/config.json`.
**Why:** Matches SQUAD_BOOTSTRAP.md §11.

### 2026-11-20: Parallel streams use separate git worktrees
**By:** Squad (Coordinator)
**What:** M0 runs in `../podium-earnings-qa-m0` (branch `squad/m0-scaffold`), M2 in `../podium-earnings-qa-m2` (branch `squad/m2-infra`). Team state stays in the main checkout.
**Why:** Two agents on different branches in one checkout would clobber each other's files.

#### 2026-11-20: M2 Terraform choices (azurerm version, Easy Auth, egress, extras)
**Superseded by:** `lead-m2-revision` (2026-11-20 entry below). `pip_index_url` is now required with no default; the "optional, default empty" note in this entry no longer applies.
**By:** Infra
**What:**
- **azurerm pinned `= 5.14.0`** (latest stable via terraform MCP; includes `azurerm_cognitive_account_project`); random `= 3.9.1`; azapi not needed. `resource_provider_registrations = "none"` (preflight registers providers).
- **Easy Auth v2 without a secret:** Entra provider with `entra_auth_client_id`, no `client_secret_setting_name` => App Service uses the ID-token (implicit) flow; app registration needs ID-token issuance (lab already sets it). Federated-credential alternative documented in `infra/README.md`. Needs Rob's OK if the tenant forbids implicit flow.
- **Egress (§9.6):** *(Superseded: route-all stays `true`; NAT gateway only if needed. See "Monitoring query access and route-all (demo)".)* NO NAT gateway/firewall added. With `route_all_outbound_through_vnet = true` a new snet-app may lack egress for Entra metadata and the pip build. Human chooses: BYO VNet with egress, approve a NAT gateway separately, or set the variable to `false` for the demo.
- **Foundry role:** assigned by definition ID `53ca6127-db72-4b80-b1b0-d745d6d5456d` ("Foundry User", formerly "Azure AI User"; confirmed in Learn built-in roles).
- **Deviation (additive, flagged):** extra optional variable `pip_index_url` (default empty) so Terraform can set the §8 `PIP_INDEX_URL` app setting; also `WEBSITES_PORT=8000` app setting for the custom startup port. No §9.3 variable or §9.4 output names changed.
- `voice_model` / `transcribe_model` keep the `<verify ...>` defaults and fail variable validation until real values are set.
- `semantic_search_sku = "free"` (semantic ranker enabled, no extra cost); `standard` needs approval.
- Foundry and PostgreSQL private endpoints are chained after the account/server child writes to avoid concurrent-write conflicts.
**Why:** Meets §9 with no resources outside the listed set; keeps secrets out of Terraform and state.

#### 2026-11-20: M2 revision — `pip_index_url` is required (supersedes "optional, default empty")
**By:** Lead (revising PR #10 after Security REJECT; Infra locked out)
**What:**
- `pip_index_url` (the additive, non-§9.3 variable) now has **no default**. Validation requires an `https://` URL with no userinfo (`user:pass@` / `token@`) and no whitespace. `PIP_INDEX_URL` is always set on the web app. `terraform.tfvars.example` sets the placeholder `"<approved-python-index-url>"`, which fails validation until it is replaced.
- `infra/README.md` is now the real infra README (§9.5.4). It documents the Easy Auth ID-token flow, the federated-credential alternative (not deployed: it needs a UAMI, which conflicts with guardrail 7), the egress options (OQ-07, still open), remote-state options and human-only destroy.
**Why:** Security B2. An empty default let the App Service build fall back to public PyPI (guardrail 12 / HR-10), and a credentialed URL would leak into app settings and state (guardrails 7, 19). Security B1 required the README.
**No change to:** §9.3/§9.4 names, SKUs or network posture.

#### 2026-11-20: M0 — mock role switch, auth semantics and pins
**By:** Backend (M0, PR from `squad/m0-scaffold`)
**What:**
- Mock role: `MOCK_ROLE` default, overridable per browser by cookie `podium_mock_role` (set via `POST /api/mock/role {"role"}`) or header `X-Mock-Role`. `GET/POST /api/mock/role` are registered only when `AUTH_MODE=mock` and `MOCK_AZURE=true`; `Settings` refuses `AUTH_MODE=mock` with `MOCK_AZURE=false` (fail fast at import/startup). In easyauth mode the mock header/cookie are ignored.
- Easy Auth: missing/invalid `X-MS-CLIENT-PRINCIPAL` -> 401; valid principal without a known role -> `/api/me` works (empty roles), role-gated routes 403; WebSockets close with 1008. No role hierarchy: routes list allowed roles explicitly (`require_roles("IR", "Admin")`).
- Added non-§8 setting `DATA_DIR` (default `data`) for the mock adapters. `/api/admin/ping` is a smoke route for role enforcement only.
- Pins (verified with `pip index versions`, 2026-11-20): `openai==3.50.0` (major 3, not 1.x; the app targets the `/openai/v1/` endpoint — re-verify the client API in M3 before coding against it), `azure-ai-projects==2.11.0`, others latest stable. Transitive deps are not pinned (no lock file); Tester/Lead to decide on a constraints file.
**Why:** Keeps guardrails 7/13 enforceable server side; pins must be confirmed resolvable on `<approved-python-index-url>`.

### 2026-11-20: Rob's answers to open questions (deployment scope)
**By:** Rob McKenna (via Squad Coordinator)
**What:**
- OQ-10: demo subscription `bcf6ee84-d4fe-4186-9f0f-24f7407da08d` (tenant `ecf423e6-…`), resource group `rg-podium-demo`, region **westus3**. Rob's account can create the Podium app registration and assign users.
- OQ-07: ~~egress for the demo = `route_all_outbound_through_vnet = false`~~ **Superseded** by "Monitoring query access and route-all (demo)": route-all stays `true`; NAT gateway only if needed.
- OQ-02: approved gpt-realtime-2.1 (voice) and gpt-realtime-whisper (transcription), subject to westus3 availability (Infra verifies before plan).
- OQ-06 (partial): approved Python index `https://packagefeedproxy.microsoft.io/pypi/simple/`. npm registry, CLI versions and container registry still open.
- PRs #12, #11, #10 reviewed and merged by Rob.
**Why:** Unblocks M2 `terraform plan`; apply still requires Rob's approval of the posted plan summary (HR-11).

### 2026-11-20: M2 plan review decisions
**By:** Rob McKenna (via Squad Coordinator)
**What:**
- Resource group: accept the Terraform-generated `rg-podium-demo-<suffix>` (no naming change).
- Monitoring: disable local auth on Log Analytics and Application Insights (Entra-only ingestion) **and** add Azure Monitor Private Link Scope (AMPLS) with private endpoint/DNS — approved network posture change.
- Easy Auth client ID: Rob creates the Podium app registration; apply waits for its appId.
**Why:** Aligns monitoring with guardrail 7 / HR-06 (keyless, private endpoints).

#### Implementation (PR #14)
**By:** Infra
- Log Analytics and Application Insights: local auth off, public ingestion and query off (azurerm 5.14.0 names: LAW `local_authentication_enabled` / `internet_ingestion_access_type` / `internet_query_access_type`; App Insights `local_authentication_enabled` / `internet_ingestion_enabled` / `internet_query_enabled`).
- AMPLS `<base>-ampls` (ingestion `PrivateOnly`; query `PrivateOnly` at PR #14, changed to `Open` for the demo, see "Monitoring query access and route-all (demo)"), both resources scoped; private endpoint `<base>-pe-monitor` (`azuremonitor`) in `snet-private-endpoints`; five Azure Monitor private DNS zones linked to the VNet. `existing_private_dns_zone_ids` gains keys `monitor`, `oms`, `ods`, `agentsvc`, `blob` (variable name unchanged).
- App identity gets `Monitoring Metrics Publisher` on App Insights; app setting `APPLICATIONINSIGHTS_AUTHENTICATION_STRING = Authorization=AAD`.
- No NAT gateway, no `WEBSITE_DNS_SERVER`, no route-all change. Private-endpoint IPs are RFC1918 and resolve through the linked private zones.
- **Resolved** by "Monitoring query access and route-all (demo)":
  - *Route-all:* `route_all_outbound_through_vnet = true` stays. No route-all change; NAT gateway only if the app cannot reach Entra or the package feed.
  - *Query access:* AMPLS query access is `Open` for the demo, with public query enabled on the workspace and App Insights. Ingestion stays private.
- M3 must wire `azure-monitor-opentelemetry` with `DefaultAzureCredential`.

### 2026-11-20: Monitoring query access + Podium app registration
**By:** Rob McKenna (via Squad Coordinator); app registration created by Infra
**What:**
- ~~Monitoring query access stays **PrivateOnly** (AMPLS).~~ **Superseded** by "Monitoring query access and route-all (demo)": AMPLS query access is `Open` for the demo.
- Entra app registration `podium-earnings-qa` (name per HANDS_ON_LAB Module 1): appId `573be18e-be75-4236-979a-2b45e4ac967d`, single tenant, ID tokens only, no secret/certificate/federated credential, app roles Executive/IR/Admin, `appRoleAssignmentRequired = true`; Rob assigned all three roles.
- Redirect URI is added after apply (web app name has an apply-time suffix): `az ad app update --id <appId> --web-redirect-uris "<app_url>/.auth/login/aad/callback"`.
- Lab test users (exec-demo, ir-demo) not yet assigned.
**Why:** Completes OQ-07/OQ-10 inputs for the M2 apply.
### 2026-11-20: A single bash shell on Windows (Git Bash or MSYS2)
**By:** Infra (requested by Rob McKenna)
**Revised:** 2026-11-20 per Rob's PR #15 review.

#### What
- On Windows, `az`, `terraform`, `gh`, `git`, the `.sh` scripts and `copilot --agent squad` all run from one bash shell: Git Bash or MSYS2 (MINGW64/UCRT64), not WSL bash. The tested setup is MSYS2 UCRT64.
- PowerShell is used only via `pwsh -File` run from that bash shell (for example `pwsh -File ./Reconcile-PodiumRepo.ps1 ...`). PowerShell 7 stays installed because Copilot CLI uses it internally on Windows.
- One bash window per tenant/project, each with its own `AZURE_CONFIG_DIR` as a drive-letter path (`C:/azconfig/<name>`, never `/c/...`).
- Tool folders (`squad.exe`, Python 3.12 and its `Scripts` folder) go on the Windows user PATH, not into `~/.bashrc`. A raw `$LOCALAPPDATA` in `~/.bashrc` expands to `C:\...`, which puts a drive-letter colon into PATH and breaks it.
- In MSYS2, set the Windows user environment variable `MSYS2_PATH_TYPE=inherit` so the shell sees the Windows PATH (Git Bash does this by default).
- After any PATH change, open a new terminal and restart Copilot.
- `MSYS_NO_PATHCONV=1` is no longer exported script-wide in `preflight.sh`, `package-app.sh` or `run-local.sh`. It is applied as a per-command prefix only on `az` calls that pass `/subscriptions/...` IDs (none today).

#### Why
- Mixing PowerShell and bash caused an Azure CLI profile mismatch: azure-mcp and Terraform read a different `AZURE_CONFIG_DIR` than the scripts.
- A script-wide `MSYS_NO_PATHCONV` breaks MSYS-to-Windows path conversion for other arguments (for example `az webapp deploy --src-path`).

### 2026-11-20: M2 PostgreSQL SKU — B2s and B1ms rejected in westus3; GP_Standard_D2ds_v5 applied
**By:** Infra (approved by Rob McKenna)
**What:** The PostgreSQL Flexible Server SKU for the M2 apply in westus3 is `GP_Standard_D2ds_v5` (General Purpose, v16, 32 GB). The planned `B_Standard_B2s` and the override `B_Standard_B1ms` both failed with `SkuNotAvailable`, even though `az postgres flexible-server list-skus -l westus3` showed no restriction. The `variables.tf` default (`B_Standard_B2s`) is unchanged; the override lives in the gitignored `infra/terraform.tfvars` in both local checkouts.

#### Attempts
- **Attempt 1, B_Standard_B2s:** 46 resources were created in `rg-podium-demo-ciy9j`, then the server failed with `SkuNotAvailable`. The server was never created and nothing was destroyed.
- **Attempt 2, B_Standard_B1ms (approved by Rob):** the 12 planned resources failed on the server with the same error after about 1 minute. Azure left the server in `Dropping` and it has since disappeared; it is not in Terraform state. Post-apply steps (state copy, redirect URI, deploy, verification) were not run.
- **Attempt 3, GP_Standard_D2ds_v5 (approved by Rob):** the server was created and became `Ready` (public network access disabled, Entra auth on, password auth off). Eight resources were created, including the web app and its 6 app role assignments. The Entra administrator step failed with `AadAuthOperationCannotBePerformedWhenServerIsNotAccessible`, probably because the server was not yet accessible. There was no retry, and tfvars were left on GP so the next plan does not resize a live server.
- **Attempt 4, GP_Standard_D2ds_v5 (approved by Rob): SUCCESS.** Plan was 4 to add, 0 to change, 0 to destroy (Entra admin, `azure.extensions`, `podium` database, Postgres private endpoint). The apply succeeded and the state was copied to the local checkout (gitignored). The Entra redirect URI was set and confirmed, and `terraform plan -detailed-exitcode` returned 0. The resource group has no storage accounts and no MachineLearningServices resources.

#### Deploy notes
- `scripts/package-app.sh` ran under Git Bash, not WSL. WSL bash had no terraform or zip, and its az was signed into a different subscription. The Oryx build succeeded. `az webapp deploy` printed "site failed to start within 10 mins", a false negative caused by earlier startup failures.
- `/healthz` returns 302 to the Entra login for a browser User-Agent. Plain curl gets `401 WWW-Authenticate: Bearer`, which is expected with `RedirectToLoginPage`.

#### Cost
GP D2ds_v5 costs noticeably more than Burstable B2s. Scale down or delete after the demo (human-only, guardrail 15).

#### Follow-ups and flagged items
- **Drift (flagged):** the repo default is still `B_Standard_B2s`, but the deployed server is GP_Standard_D2ds_v5 through gitignored tfvars. Either change the default to GP or document the override. A plan from a fresh checkout without the tfvars would select a different SKU.
- **Stale docs:** `infra/README.md` (around line 190) and `SQUAD_BOOTSTRAP.md` (around line 601) still say B2s.
- **Docs to add:** `infra/README.md` should note that the healthz check needs a browser User-Agent, and that `package-app.sh` needs a bash with az, terraform and zip signed into the demo subscription (Git Bash works).
- **Superseded:** the earlier advice to revert tfvars to B2s if B1ms was not kept is superseded by the attempt 3 decision not to revert.

### 2026-11-20: Monitoring query access and route-all (demo)
**By:** Rob McKenna
**Supersedes:** "Monitoring query access + Podium app registration" (query PrivateOnly), "Rob's answers" OQ-07 (route-all `false`), and the flagged items in "Implementation (PR #14)".
**Implemented in:** PR #20

#### What
- **AMPLS:** ingestion access mode `PrivateOnly`, query access mode `Open`. Demo only, so logs can be read from the portal; access still requires Entra RBAC.
- **Log Analytics workspace:** `internet_query_access_type = Enabled`. **Application Insights:** `internet_query_enabled = true`. Ingestion stays private on both; local auth stays disabled.
- **Route-all:** `route_all_outbound_through_vnet` stays `true`. If the app cannot reach Entra or the package feed, add a NAT gateway to the integration subnet. Do not turn route-all off. A NAT gateway is a new resource, so it needs a Terraform change and plan review when needed.
- **Production (CVS):** use query `PrivateOnly` and disable public query on the workspace and App Insights. Reach them through a private network path or jumpbox.

#### Why
- Portal Logs, Transaction search and Live Metrics need query access for the demo. Keeping route-all on preserves the §9.3 default and the private-endpoint posture. The NAT fallback covers the case where Entra or the package feed is unreachable.

### 2026-11-20: M1 ingestion — collateral parsing, redaction and viewer (PR #21)
**By:** Backend (implementation); Security (redaction review: approve, non-blocking items); Lead (review rulings on PR #21)
**What:**
- Role comes only from the server-side principal. Executive `?variant=full` → 403; an invalid variant → 422. Default variant is `full` for IR/Admin and `redacted` for Executive.
- **Internal detection (OQ-01):** a paragraph is internal if ≥ 90% of its span lies under a grey DI background style, or it starts with `[Internal]` (union of both). `internal_detection` is `style` when the style path found anything, else `marker`. Stored text has the marker stripped. Validation against real Document Intelligence is still open for M3.
- **Block `regions`** are per-page bounding boxes of non-internal paragraphs. No internal polygons are exposed through the API. The IR toggle switches the page to the `full` variant and shows `internal_notes` strings only.
- **Page images:** rendered with pypdfium2 and redacted on the raster (Pillow), never as a client overlay.
- **Thumbnails** reuse the role-gated full-size page PNGs in M1. A size parameter or thumbnail variant changes §7, so it needs Rob's approval first (#26).
- **Placemats** key messages are stored as `answer_bullets`. Placemats are never search docs or answer candidates.
- **Versions:** document version is per filename (a new sha256 gives n+1 and replaces blocks); block version moves only when `content_hash` changes.
- **Persistence:** M1 has the `Store` Protocol plus an in-memory mock. No PostgreSQL DDL until M3 (`PostgresStore` methods are stubs).
- **`AUTH_MODE=mock` is required for local mock runs.** Without it the app fails closed (401). `Settings` rejects `mock` unless `MOCK_AZURE=true`. `scripts/run-local.sh` sets `INGEST_ON_STARTUP` to `true` unless overridden.
- **Deferred:** `python -m app.ingest` (lab Module 3) is not implemented; it lands in M3 as a thin CLI over `ingest_collateral` (#25). Key-point decomposition (`key_point`) is not in issue #2 and moves to M4.
- The viewer has not yet been checked in a browser. Frontend owes screenshots (navigation, thumbnails, highlights, placemat jump, IR toggle, page 20 as Executive) before issue #2 closes.

**Follow-ups (open):**
- #22: internal paragraphs spanning pages redact only the first region. Must be fixed before real DI.
- #23: redaction hardening: fail closed on partly grey paragraphs, lightest greys and mid-paragraph `[Internal]` markers.
- #24: `Cache-Control: private, no-store` on block JSON that can carry `internal_notes`; decide behaviour for an empty `variant`.
- #25 (M3): `python -m app.ingest`; Postgres bytea DDL and `PostgresStore` methods; "current document" rule; admin ingest on Azure; placemat `KeyError` message.
- #26 (M8): thumbnail images (§7 approval) and README note on `AUTH_MODE=mock`.

**Why:** Redaction is done at ingest on the rendered raster, and no internal text reaches search, embeddings, prompts or Executive responses (verified by tests and Security's pixel check). Deferring Postgres and the CLI to M3 keeps M1 offline and matches §10.

## Open Questions

### 2026-11-20: OQ-01 — Document Intelligence grey-highlight detection (internal-only text)
**Status: Resolved for M1** — style detection with marker union fallback, per "M1 ingestion — collateral parsing, redaction and viewer (PR #21)". Live validation against real DI remains open for M3.
**By:** Lead
**Question:** Which DI API version / feature returns text background colour for `prebuilt-layout`, and how does the `[Internal]` marker fallback combine with it?
**Proposed answer:**
- Call `prebuilt-layout` with the **`styleFont` add-on** (`features=styleFont`; in the Python SDK `azure-ai-documentintelligence`, `features=[DocumentAnalysisFeature.STYLE_FONT]`) on GA API version **`2024-11-30`** (v4.0). With `styleFont`, `analyzeResult.styles[]` carries `backgroundColor` (`#rrggbb`) plus `spans[]` (offset/length into `content`) and `confidence`.
- Chunker rule: a paragraph is internal when ≥ 90% of its span is covered by a style whose `backgroundColor` is grey (R≈G≈B, each channel within ±8 of each other, luminance 0xB0–0xEE; `#D9D9D9` is the synthetic value) **or** its content starts with `[Internal]`. Record `document.internal_detection = style` when at least one style hit was found, else `marker`. Detected-by-marker-only paragraphs are still redacted (union, never intersection).
- Inspection of `data/collateral_layout.json`: `apiVersion: "synthetic"`, `modelId: "prebuilt-layout"`, **12 `styles` entries, all `backgroundColor: "#D9D9D9"`, `confidence: 1.0`**, each with one `spans` entry — the same shape as the real v4.0 `DocumentStyle`, so the mock DI path needs no translation. (`data/README.md`: 12 grey spans, 11 internal notes in `focus_questions.json` — the 12th span, offset 158, is the cover example "[Internal] Example: internal-only text looks like this…", which belongs to no block — it must still be redacted from the cover page image and never indexed.)
- `styleFont` is a billable add-on; it is requested once per ingestion (idempotent by sha256).
**Evidence:** https://learn.microsoft.com/azure/ai-services/document-intelligence/concept/add-on-capabilities?view=doc-intel-4.0.0#font-property-extraction (REST example `...prebuilt-layout:analyze?api-version=2024-11-30&features=styleFont`; `backgroundColor` "for color of the text bounding box"); https://learn.microsoft.com/dotnet/api/azure.ai.documentintelligence.documentstyle.backgroundcolor (`#rrggbb`). Python SDK latest on public PyPI today: `azure-ai-documentintelligence 1.0.2` (verify on approved index).
**How it will be verified:** M1 unit tests on the mock layout (style path, marker path, both, neither; Executive API + redacted-image tests). M3: one real `prebuilt-layout` + `styleFont` call on `data/focus_questions.pdf` from inside the VNet (Admin ingest); assert ≥ 1 grey style span overlaps each `[Internal]` paragraph; log result (`internal_detection = style|marker`) as a decision. If the live service returns no `backgroundColor` for the reportlab-drawn rectangles, the marker fallback carries M3 and we log it.
**Owner:** Backend (Security reviews redaction).
**Needs human input?** No.

### 2026-11-20: OQ-02 — Realtime voice and transcription models in eastus2; realtime endpoint and events
**By:** Lead
**Question:** Which `voice_model` / `transcribe_model` (name + version) to deploy in eastus2, the realtime endpoint/query parameters on `/openai/v1/realtime`, and the key event names.
**Proposed answer:**
- **`voice_model = { name = "gpt-realtime-2.1", version = "2026-07-07", sku = "GlobalStandard", capacity = 1 }`** — GA, GlobalStandard in eastus2. Fallback: `gpt-realtime-1.5` (`2026-02-23`, GA). Do **not** use `gpt-realtime-2` (`2026-05-06`) — it is listed as *Preview* in eastus2 and §11 forbids preview models.
- **`transcribe_model = { name = "gpt-realtime-whisper", version = "2026-05-06", sku = "GlobalStandard", capacity = 1 }`** — GA, GlobalStandard, documented for streaming transcription on `/openai/v1/realtime?intent=transcription`. Alternatives (GA, eastus2): `gpt-4o-transcribe` (`2025-03-20`), `gpt-transcribe` / `gpt-live-transcribe` (`2026-07-28`). `gpt-4o-transcribe-diarize` (`2025-10-15`) is a candidate if we want diarization without Speech.
- Other models confirmed GA in eastus2: `gpt-5.6-luna 2026-07-09`, `text-embedding-3-small 1`, `gpt-live-1 2026-09-10` (all GlobalStandard).
- **Endpoint:** voice `wss://<resource>.openai.azure.com/openai/v1/realtime?model=<deployment>`; transcription `wss://<resource>.openai.azure.com/openai/v1/realtime?intent=transcription` with the deployment in `session.audio.input.transcription.model`. **No `api-version` parameter.** Auth: `Authorization: Bearer <Entra token>`. Python: `openai` `AsyncOpenAI(websocket_base_url=..., api_key=token).realtime.connect(model=...)`, or raw `websockets`.
- **Token scope discrepancy:** current Learn samples use `https://ai.azure.com/.default`; §3.1 says `https://cognitiveservices.azure.com/.default`. Proposal: make the scope a config constant, default to the documented `https://ai.azure.com/.default` for realtime, and test both at M3/M5 `/readyz`; log the result.
- **Events (GA shape):** client `session.update` (`session.type = "realtime"` or `"transcription"`, `audio.input.format {type: "audio/pcm", rate: 24000}`, `audio.input.turn_detection {type: "server_vad", threshold, prefix_padding_ms, silence_duration_ms, create_response}`, `audio.input.transcription {model}`, `audio.output.voice`), `input_audio_buffer.append` (base64 PCM16), `input_audio_buffer.commit`, `response.create`; server `session.updated`, `response.output_audio.delta`, `response.output_audio_transcript.delta`, `response.done`, `conversation.item.input_audio_transcription.completed` / `.failed` (and `.delta` where supported), plus function-call items in `response.done` for `doc_search` / `grade_answer`.
- Note: the learn transcription sample uses `turn_detection: null` + client commits every 3 s; §3.7 requires server VAD ("segments close on silence, not a fixed cap") — verify `server_vad` is accepted in a `transcription` session for `gpt-realtime-whisper`; else the adapter does client-side VAD commits on ≥ 700 ms silence.
**Evidence:** https://learn.microsoft.com/azure/foundry/openai/how-to/realtime-audio-websockets (connection section: "Use the `/openai/v1/realtime` path with `model=`… Don't include an `api-version` parameter"; "Transcribe audio in real-time" sample `?intent=transcription`, `session.type: "transcription"`); https://learn.microsoft.com/azure/foundry/foundry-models/concepts/models-sold-directly-by-azure-region-availability?pivots=standard#global-standard (eastus2 ✅ for all names above). `az cognitiveservices model list -l eastus2` (read-only, run 2026-11-20 against the currently selected subscription) confirms lifecycle `GenerallyAvailable` for all proposed models and `Preview` for `gpt-realtime-2`. Note: docs disagree on two versions (`gpt-realtime-2` 05-06 vs 05-07; `gpt-live-transcribe` 07-28 vs 07-29) — the model list API is authoritative.
**How it will be verified:** `scripts/preflight.sh` and the M2 plan re-run `az cognitiveservices model list -l <location>` in the demo subscription for each `*_model` name/version/SKU; `terraform apply` succeeds for the deployment chain; M5/M6 smoke test: open both sockets keyless from App Service, send `session.update`, receive `session.updated`, push 2 s of synthetic PCM, receive a transcription event.
**Owner:** Backend (adapters), Infra (Terraform `voice_model` / `transcribe_model`).
**Needs human input?** Yes — approve `gpt-realtime-2.1` + `gpt-realtime-whisper` as the §9.3 values (replacing the `<verify>` placeholders).

### 2026-11-20: OQ-03 — gpt-live adapter design
**By:** Lead
**Question:** How the `gpt-live` `VoiceSession` adapter infers turn end, uses client delegation, and uses `thinking` vs `commentary` without breaking guardrails 1, 5 and 6.
**Proposed answer:**
- **Direct API only:** `wss://<resource>.openai.azure.com/openai/v1/live/sessions`, `session.start` with `model`, `instructions`, `audio.output.voice`, `delegation: {type: "client"}` (also the default when omitted). Do **not** use the "GPT-Live in a voice agent" path — it is Foundry Agent Service (preview) and violates guardrail 10.
- **Audio:** raw PCM16 mono 24 kHz base64 via `session.input_audio.append`; the server proxy must **send continuous audio, padding with silence** when the browser sends none (docs: without continuous input GPT-Live doesn't speak or finish adding delegation results). Sessions last ≤ 30 min → the adapter ends/rotates rehearsal sessions before 30 min and handles `session.closed.reason` (`expired`, `connection_lost`, …) with reconnect/backoff.
- **Turn inference (no turn-completed event):** accumulate `session.input_transcript.delta` by `start_ms/end_ms`; declare "user turn ended" when (a) no new input delta for **600 ms** after at least one delta, with a hard cap of **3 s** after a `session.delegation.created` (the documented sample values), or (b) no input delta for **1 200 ms** with no delegation (debounce, tunable), and the assistant is not mid-output (`session.output_transcript.delta` quiet ≥ 300 ms). Treat fragment boundaries as non-semantic (docs). Unit-test with scripted delta timelines.
- **Client delegation:** on `session.delegation.created` (`target: "client"`), collect the turn transcript, run `doc_search` / `grade_answer` server side, and reply with the delegation `id` as `delegation_id`.
- **thinking vs commentary:** `session.thinking.append` (quiet context, ≤ 500 tokens) carries block IDs, topic and redacted approved bullets for the model's next question/feedback; `session.commentary.append` (spoken, ≤ 500 tokens, may be paraphrased) carries only short coaching phrasing. **Figures are never sent only in commentary** — every figure the executive needs is pushed to the browser as `figures.panel` from PostgreSQL in the same turn (guardrail 6); the spoken figure is decorative. Internal text never goes into either event (docs: quiet context "isn't a place for secrets" and "is not a secrecy boundary").
- `*.appended` acks only confirm injection, not consumption — the UI never shows "coach said X" based on an ack; only output transcripts and our own scorecard.
**Evidence:** https://learn.microsoft.com/azure/foundry/openai/how-to/gpt-live (append events, sideband attach); https://learn.microsoft.com/azure/foundry/openai/how-to/gpt-live-delegation#handle-client-delegation; https://learn.microsoft.com/azure/foundry/openai/gpt-live-reference (client/server events, audio format, `session.closed` reasons); https://learn.microsoft.com/azure/foundry/agents/how-to/gpt-live-integration (0.6 s / 3 s debounce sample — Agent Service page, used only for the timing pattern). Turn-end thresholds other than 0.6 s / 3 s are **unverified** design choices.
**How it will be verified:** M5 unit tests with a fake gpt-live server (scripted delta timelines → expected turn ends; delegation round-trip; silence padding; 30-min rotation); guard test that no outbound `*.append` content contains a `block_internal` string or a figure absent from `figures.panel`; Azure smoke test when `enable_gpt_live = true`.
**Owner:** Backend (Security reviews the audio proxy; Rai reviews persona/coach prompts).
**Needs human input?** No (only if `enable_gpt_live` should default on — it stays `false`).

### 2026-11-20: OQ-04 — PostgreSQL Entra auth from App Service
**By:** Lead
**Question:** How the app's system-assigned identity authenticates to PostgreSQL Flexible Server, and how tokens are refreshed per new pooled connection.
**Proposed answer:**
- Terraform: `authentication { active_directory_auth_enabled = true, password_auth_enabled = false, tenant_id = ... }` and `azurerm_postgresql_flexible_server_active_directory_administrator { object_id = <app identity principal_id>, principal_name = <app name>, principal_type = "ServicePrincipal", tenant_id }` (all ForceNew — names must be final before apply).
- App env: `PGUSER = <app name>` (must equal `principal_name`), `PGHOST`, `PGDATABASE=podium`, `PGPORT=5432`, `PGSSLMODE=require`.
- Token: `DefaultAzureCredential().get_token("https://ossrdbms-aad.database.windows.net/.default")`, used as the password.
- Refresh: **`psycopg_pool.ConnectionPool` / `AsyncConnectionPool` with `kwargs` as a callable** (supported since psycopg_pool 3.3: "If it is a callable it will be called at every connection attempt"), returning `{"password": token, "user": PGUSER, ...}` from a small token cache that refreshes when < 5 min remain. Set `max_lifetime` ≤ 3 000 s so pooled connections recycle well within token life. For the async pool, verify whether the `kwargs` callable may be a coroutine; if not, use a sync cached getter refreshed by a background task.
- Schema creation: the app (Entra admin) runs `CREATE EXTENSION IF NOT EXISTS vector` + migrations at startup/seed; `azure.extensions` allow-list includes `VECTOR`.
**Evidence:** https://learn.microsoft.com/azure/postgresql/security/security-entra-configure#authenticate-with-microsoft-entra-id (scope `https://ossrdbms-aad.database.windows.net/.default`); https://learn.microsoft.com/azure/app-service/tutorial-connect-msi-azure-database#3-modify-your-code; Terraform MCP `azurerm_postgresql_flexible_server_active_directory_administrator` (azurerm 5.14.0; `principal_type` ∈ Group/ServicePrincipal/User); https://www.psycopg.org/psycopg3/docs/api/pool.html (callable `conninfo`/`kwargs`, 3.3). Public PyPI today: `psycopg 3.3.9`, `psycopg-pool 3.3.3` (verify on approved index).
**How it will be verified:** M0/M3 unit test: pool `kwargs` callable invoked per connection and returns a fresh token after simulated expiry (mock credential); M3 `/readyz` PostgreSQL check from App Service; `/api/diag/network` shows the PG FQDN resolving to a private IP.
**Owner:** Backend (app), Infra (Terraform admin + env vars).
**Needs human input?** No.

### 2026-11-20: OQ-05 — Page-image rendering and redaction
**Status: Partly addressed (M1)** — raster redaction implemented as proposed; see "M1 ingestion — collateral parsing, redaction and viewer (PR #21)". Pin availability on the approved index is still open.
**By:** Lead
**Question:** pypdfium2 + Pillow pins, DPI, and redaction approach.
**Proposed answer:**
- Pins (latest on **public** PyPI today — must be confirmed on the approved index): `pypdfium2==5.15.2`, `Pillow==13.0.0` (requires Python ≥ 3.11; we use 3.12). Both ship wheels; no Node.js.
- Render each page at `PAGE_IMAGE_DPI` (default **110**; scale = DPI/72) with pypdfium2 → PIL image → PNG (`optimize=True`). Store `width_in`, `height_in` from the PDF page size.
- `variant=redacted`: for every `block_internal` polygon (DI inches, top-left origin) convert to pixels (× DPI), pad 4 px, paint an opaque solid rectangle (neutral grey `#5A5A5A`) and draw the label **"Internal — hidden"** in white with Pillow's built-in default font (no font files from npm/CDN). Redaction is applied to the rendered raster, never as an overlay the client could remove.
- `variant=full` only for IR/Admin. API picks the variant from the server-side role; an Executive requesting `?variant=full` gets the redacted image (or 403) — never full. PDF download IR/Admin only.
**Evidence:** unverified against approved index (public PyPI JSON `https://pypi.org/pypi/<pkg>/json` queried 2026-11-20). pypdfium2/Pillow APIs (`PdfDocument`, `page.render(scale=...).to_pil()`, `ImageDraw.rectangle`/`text`) — verify against the pinned versions' docs at build time.
**How it will be verified:** `pip download --index-url <approved-python-index-url> pypdfium2==5.15.2 Pillow==13.0.0 --no-deps` (or pip index versions); M1 image test: for each internal polygon, pixels in the redacted PNG are the solid colour and OCR-free pixel diff vs the full PNG is non-zero only inside padded polygons; API test: Executive cannot obtain `full`.
**Owner:** Backend (Security reviews).
**Needs human input?** Yes — confirm both pins are available on the approved index (or give the nearest approved versions).

### 2026-11-20: OQ-06 — Approved feeds and tool versions
**By:** Lead
**Question:** Values for `<approved-python-index-url>`, `<approved-npm-registry-url>` (dev tooling only), approved Copilot CLI and Squad CLI versions, and `<approved-container-registry>` for the Dockerfile.
**Proposed answer:** Keep the placeholders in the repo until Rob supplies values; never substitute public PyPI/npm/Docker Hub. Locally installed today: **Squad CLI `1.1.0`**, **Copilot CLI `1.0.115-1`** (`copilot --version`) — reported, not assumed approved. Dockerfile keeps `FROM <approved-container-registry>/python:3.12-slim` and `ARG PIP_INDEX_URL`. App Service build uses `PIP_INDEX_URL` app setting.
**Evidence:** unverified (org-internal values; no MCP source). Local versions from `copilot --version` and `squad --version` on 2026-11-20.
**How it will be verified:** `scripts/preflight.sh` reports `npm config get registry`, `copilot --version`, `squad --version`, `pip config get global.index-url` and fails if they differ from the approved values recorded in decisions; M0 `pip install --index-url <approved> -r requirements.txt` succeeds.
**Owner:** Lead (record), Infra/Backend (wire in).
**Needs human input?** Yes — all four values, and whether Copilot CLI 1.0.115-1 / Squad CLI 1.1.0 are the approved versions.

### 2026-11-20: OQ-07 — Egress with route-all, and Easy Auth without a client secret (egress resolved)
**Resolution (egress):** Rob McKenna decided route-all stays `true`; a NAT gateway is added to the integration subnet only if needed, via a Terraform change and plan review. See "Monitoring query access and route-all (demo)". Easy Auth ID-token flow is still open.
**By:** Lead
**Question:** What egress path serves Entra sign-in metadata (Easy Auth) and build-time `pip` when `vnet_route_all_enabled = true`, and how to run Easy Auth with no client secret.
**Proposed answer:**
- **Egress:** with route-all, all outbound from `snet-app` follows VNet routes; new subnets may lack default outbound access. Options in order: (1) landing-zone hub firewall via UDR/peering (`existing_vnet_id`) — preferred if the demo subscription has one; (2) a NAT gateway on `snet-app` (**new resource not in §9 → needs human approval + decision before adding**); (3) for a quick demo set `route_all_outbound_through_vnet = false` (private-endpoint traffic still uses the VNet because private DNS zones resolve to private IPs). Proposal: default stays `true` per §9.3; Infra detects the absence of an egress path at plan review and asks Rob to choose 1/2/3.
- **Easy Auth, no secret:** auth v2 with Entra provider, `client_id = entra_auth_client_id`, **no `client_secret_setting_name`** → Easy Auth uses the **implicit ID-token flow** (`response_type=id_token`); the app registration must have **ID tokens (implicit) enabled** and the redirect URI `https://<app>.azurewebsites.net/.auth/login/aad/callback`. Sufficient because the app only needs the ID token's `roles` claim via `X-MS-CLIENT-PRINCIPAL`; it never calls downstream APIs as the user.
- Documented secretless confidential alternative: **managed identity as a federated identity credential** (`OVERRIDE_USE_MI_FIC_ASSERTION_CLIENTID`) — but it requires a **user-assigned** managed identity (a new resource; workforce tenants only). Not proposed for the demo unless Security requires the code flow.
**Evidence:** https://learn.microsoft.com/azure/app-service/overview-authentication-authorization (client type: without a secret Easy Auth "falls back to the implicit flow (`response_type=id_token`)"); https://learn.microsoft.com/azure/app-service/configure-authentication-provider-aad#use-a-managed-identity-instead-of-a-secret (UAMI FIC); https://learn.microsoft.com/azure/app-service/overview-vnet-integration#routes; https://learn.microsoft.com/azure/app-service/overview-nat-gateway-integration; https://learn.microsoft.com/azure/app-service/network-secure-outbound-traffic-azure-firewall.
**How it will be verified:** M2 plan review (Security) checks no secret in tfvars/state; post-apply: browse `app_url` → Entra sign-in → `/api/me` shows roles; `az webapp deploy` build log shows pip install from the approved index; if either fails with route-all, record the chosen option.
**Owner:** Infra (Security blocking review).
**Needs human input?** Egress: no (resolved, route-all `true`). Still open: confirm the ID-token (implicit) flow is acceptable under tenant policy.

### 2026-11-20: OQ-08 — azurerm version and Foundry role names/IDs
**By:** Lead
**Question:** Which azurerm release to pin, and which Foundry role names/IDs to assign.
**Proposed answer:**
- **`hashicorp/azurerm` `~> 5.14`** (latest stable on the registry today: **5.14.0**); `azurerm_cognitive_account_project` is present (`Microsoft.CognitiveServices` API 2026-03-01). Note for Infra: in 5.14.0 the project **requires an `identity` block** (`SystemAssigned`), and the parent account needs `kind = "AIServices"`, `project_management_enabled = true`, a managed identity and `custom_subdomain_name`. Pin `Azure/azapi` and `hashicorp/random` from `get_latest_provider_version` at M2 time; commit `.terraform.lock.hcl`.
- Roles (IDs read from this tenant with `az role definition list`):
  - `Cognitive Services OpenAI User` — `5e0bd9bd-7b93-4f28-af87-19fc36ad61bd` (Foundry resource)
  - `Cognitive Services User` — `a97b65f3-24c7-4388-baec-2e87135dc908` (Foundry resource; DI, Speech)
  - **`Foundry User` — `53ca6127-db72-4b80-b1b0-d745d6d5456d`** (project; app identity and deployer). The old name `Azure AI User` no longer resolves in this tenant → use `role_definition_id` with this GUID to be name-change-proof.
  - `Search Index Data Contributor` — `8ebe5a00-799e-43f5-93ac-243d3dce84a7`; `Search Service Contributor` — `7ca78c08-252a-4471-8644-bb5ff32d4ba0`
  - `Key Vault Secrets User` — `4633458b-17de-408a-b874-0445c86b69e6`; `Key Vault Administrator` — `00482a5a-887f-4fb3-b363-3b7fe8e74483` (only when `enable_key_vault`)
**Evidence:** Terraform MCP `get_latest_provider_version(hashicorp/azurerm)` = 5.14.0; Terraform MCP provider doc `azurerm_cognitive_account_project` (v5.14.0); https://learn.microsoft.com/azure/role-based-access-control/built-in-roles/ai-machine-learning#foundry-user (ID 53ca6127-…); read-only `az role definition list` in the tenant currently selected by `az`.
**How it will be verified:** M2 `terraform init` with the pin, `validate`, `plan` (no deprecation warnings for the project resource); post-apply `az role assignment list --assignee <app principal>` shows the 5–6 assignments; M3 `/readyz` proves each data-plane call.
**Owner:** Infra (Security reviews).
**Needs human input?** No (unless org mirrors a different azurerm version).

### 2026-11-20: OQ-09 — MCP servers: connected and versions to pin
**By:** Lead
**Question:** Which of `mslearn`, `azure-mcp`, `terraform` are connected, and which versions to pin in `.github/mcp.json`.
**Proposed answer:**
- Connected and called successfully this session: **mslearn** (`microsoft_docs_search`, `microsoft_docs_fetch`), **terraform** (`get_latest_provider_version`, `search_provider_docs`, `get_provider_details`), **azure-mcp** (`subscription_list`, read-only). A Playwright MCP server is loaded in the session but is **not approved** and was not used.
- **Finding:** `azure-mcp subscription_list` returned subscription `c81fda52-…` (tenant `e500988a-…`), while `az account show` returns `bcf6ee84-…` (tenant `ecf423e6-…`). Azure MCP is therefore **not** using the same sign-in/tenant as the `az` CLI → it must not be trusted for demo-subscription inspection until aligned (e.g. `AZURE_TENANT_ID`/`AZURE_SUBSCRIPTION_ID` for the server, or re-login).
- `.github/mcp.json` today: `Azure.Mcp` unpinned via `dotnet dnx`, `hashicorp/terraform-mcp-server` image untagged from Docker Hub, `mslearn` remote HTTP. Proposal: pin `Azure.Mcp@<approved-azure-mcp-version>` and add `--read-only` (inspection-only, per §12.2 rule 2); image `<approved-container-registry>/hashicorp/terraform-mcp-server:<approved-tag>`. No tokens in config.
**Evidence:** tool calls in this session (2026-11-20); `.github/mcp.json` contents; §12.
**How it will be verified:** `/mcp list` and `copilot mcp list` show three servers healthy; `azure-mcp subscription_list` `isDefault` subscription equals `subscription_id` in `infra/terraform.tfvars`.
**Owner:** Lead (record), Infra (config edit once approved).
**Needs human input?** Yes — approved `Azure.Mcp` version and terraform-mcp-server image/tag; agreement to add `--read-only`; fix the azure-mcp tenant/subscription mismatch.

### 2026-11-20: OQ-10 — Deployment scope (subscription, resource group, region, Entra rights)
**By:** Lead
**Question:** Demo subscription ID, resource group name, region, and whether Rob can create the Podium app registration and assign users.
**Proposed answer:**
- Currently selected by `az account show` (read-only): name `ME-MngEnvMCAP825973-romcken-1`, id `bcf6ee84-d4fe-4186-9f0f-24f7407da08d`, tenant `ecf423e6-0b5c-4efe-979d-7259606b7545`, user `romcken@MngEnvMCAP825973.onmicrosoft.com`. Proposed `subscription_id` = this value **if Rob confirms it is the demo subscription**.
- Resource group: Terraform-created `rg-podium-demo-<suffix>` (`<name_prefix>-<environment>-<suffix>` convention) — **verify naming with Rob** (§9.1 does not fix the RG name).
- Region: `eastus2` (all proposed models GA there — OQ-02).
- App registration "Podium" with app roles `Executive`, `IR`, `Admin`, ID tokens enabled (OQ-07), redirect URI added after apply, users assigned — Rob (or the squad with Rob's rights) per `HANDS_ON_LAB.md` steps 1 and 4.
**Evidence:** `az account show` output 2026-11-20; `HANDS_ON_LAB.md` prerequisites (Owner or Contributor + User Access Administrator; rights to create app registrations).
**How it will be verified:** `scripts/preflight.sh <subscription-id> eastus2` passes; `az ad app create --display-name Podium …` dry-run decision by Rob; M2 plan shows every resource inside the single demo RG.
**Owner:** Infra (Lead records).
**Needs human input?** Yes — confirm subscription, RG naming, region, Rob's Entra rights (app registration + role assignment), and the list of demo users per role.


## Governance

- All meaningful changes require team consensus
- Document architectural decisions here
- Keep history focused on work, decisions focused on direction
