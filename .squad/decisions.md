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
**Superseded in part by:** "2026-11-28: Guardrail 8 revised — one network-isolated state-only storage account (#145)". The storage part is narrowed. No storage accounts for app data or features still holds.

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
  **Superseded (2026-11-23, PR #67):** Rob approved `standard` after the free quota ran out; see "AI Search
  semantic ranker moved to `standard` (PR #67)" below.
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

### 2026-11-20: M3 Phase 1 — retrieval core and Ask API (mock mode)
**By:** Backend

- **Pipeline:** normalise, split (invalid spans fall back to the whole question), IR rules per sub-question
  (lowest priority number wins, ties by id; hit = `deterministic: true` + `rule_id`, no model call), embed,
  retrieve `CANDIDATE_TOP_K * 3`, aggregate by block_id (max score), add children of `context_block_id`, keep
  top K, rebuild every candidate from the store (internal/placemat blocks refused), pick, threshold 0.70.
- **Abstain** returns `alternatives: []` (never guess). A picker ID outside the candidate set abstains.
  `AskResult.abstained` is true only when every part abstained. `match.question` is null for if_pressed children
  (§7 has no trigger key; no keys added).
- **Contract change (additive, internal):** `Retriever.search(query, k, context=None, query_vector=None)`.
  The core embeds once and passes the vector so pgvector can reuse it. Phase 2 Search/pgvector retrievers must
  accept it.
- **Schema validation:** `app/retrieval/schemas.py` (`parse_pick`, `parse_split`, JSON schemas). Phase 2 Azure
  chat adapters must route raw model output through these.
- **Mock calibration:** mock retriever score = IDF-weighted share of query concepts found in the variant
  (synonym groups count as one concept). Mock picker lifts confidence by 0.2 for a clear lexical winner
  (score >= 0.5 and margin >= 0.1). Splitter also splits on "second/separately/then/finally".
  Mock results: redirect 12/12 and out-of-scope 10/10 abstain; paraphrase/follow-up/synonym recall is low
  (lexical only) and not an Azure target. Multi-part items E-115..E-123 all split into the labelled number of
  parts; redirect parts are deterministic; >= 60% of parts match (E-117/E-118/E-119/E-115b still miss).
- **API:** `POST /api/practice/ask` (any role, 422 on bad input/unknown retriever, no-store). `POST
  /api/practice/transcribe` takes a raw `audio/*` body (no multipart, so no `python-multipart`), 10 MB cap,
  415/422/413, no audio logged. **Superseded by #51 (#34 L4):** only `audio/webm`, `audio/mp4`, `audio/ogg`,
  `audio/mpeg`, `audio/wav` and `audio/x-wav` are accepted; anything else is 415.
- **Phase 2 needs:** `block_internal.regions` jsonb (#22), `document.internal_unclassified` int (#23), IR rules
  loaded from the DB, Search + pgvector retrievers, Azure adapters using `parse_pick`/`parse_split`, add #25 to
  the PR body.

### 2026-11-20: M3 Phase 2 — Azure adapters, schema, seed, readiness
**By:** Backend
**Branch:** `squad/m3-azure-ask` (PR #28)

#### Contract changes (approved by Rob 2026-11-20)
Additive only, documented in SQUAD_BOOTSTRAP §6/§7: `block_internal.regions` (jsonb), `document.internal_unclassified`
(int) and `internal_unclassified` in the `POST /api/admin/ingest` response. Also additive, same spirit: `document.is_current`,
`block_internal.document_id/paragraph_index/detected_by`, extra denormalised `retrieval_doc` columns. Reference tables
(`ir_rule`, ...) are `(id, data jsonb)`.

#### Decisions
- **Current-version rule (#25):** latest ingest wins. `document.is_current` marks one document; `unchanged` only when the
  current document has the same sha256. Re-ingesting an older PDF is a new version. Blocks/internal spans/block retrieval
  docs are replaced wholesale in one transaction (block versions keep continuity via `content_hash`).
- **Placemat KeyError:** `IngestError` names the unknown executive label; endpoint returns 422, CLI exits 1.
- **IR rules from the DB** (`ir_rule`); mock mode falls back to `data/` when unseeded, Azure mode returns 503 until seeded.
  `POST /api/admin/seed` invalidates the cached rules.
- **Seed:** idempotent; replaces reference tables, builds `variant` retrieval docs (embeddings) for variants whose block
  exists (run ingest first; `variants_without_block` reports the rest), then syncs the Search index.
- **Search sync:** after ingest and seed the index is created/updated and documents replaced (merge-or-upload + delete
  stale). Documents are built through an allow-list; placemats and internal text cannot be indexed.
- **Postgres auth:** Entra token fetched per new pooled connection (OQ-04), pool max lifetime 45 min.
- **/readyz** caches 30 s (probes call paid deployments); failures expose the exception class only. Voice deployments are
  reported as configured/not_configured (no cheap call exists). `/api/diag/network` is Admin only.
- **DI background colour (#25 §3.2):** docs and SDK model (`DocumentStyle.background_color`, `styleFont` add-on) say it is
  returned; NOT yet confirmed at runtime. Proof = ingest report `internal_detection == "style"` on Azure in Phase 4.
  If it is `marker`, report back; do not loosen redaction.
- Deviation: tests were written together with the SDK-boundary code (fakes pin request shapes); committed tests-first
  in history order but could not be red-first for adapter wiring.

#### Not verifiable here
No PostgreSQL/pgvector or Azure access locally: all SQL and SDK calls are unit-tested against fakes only. First Phase 4
smoke step must run DDL + ingest + seed and an Ask on both retrievers.

#### Follow-up (2026-11-20)
- **Approved by Rob McKenna:** all extra additive items in b39cb90 (document.is_current; block_internal document_id/paragraph_index/detected_by + nullable block_id; retrieval_doc columns; jsonb data tables; ingest response document_id/version, latest-wins rule, 422 naming the label).
- **Security 1/3/4/5 folded into PR #28** (c61ba51 tests, 2a92008 fix). Orphan grey masked (whole-page fallback when layout has no word/line polygons), marker variants, more grey colour forms.
- **Guardrail 21 docs verification (mslearn):** all calls match Learn except reasoning-model token budgets (gpt-5.6-luna): max_completion_tokens raised to 4000 (ping 256). Runtime proof of DI backgroundColor, strict json_schema, semantic+vector query still pending Phase 4.

### 2026-11-20: M3 redaction hardening (#22, #23) and Cache-Control policy (#24)
**By:** Backend

**#22 (multi-region internal paragraphs).** Chosen design: one `internal_spans` entry per paragraph with a single `text` and a `regions: [{page, polygon}]` list (not one row per region), so `internal_notes` is never duplicated. The old `page`/`polygon` span keys are removed (a reader of only those keys would reintroduce the bug). `render_pages` masks every region on every page. Block `pages` and `regions` now include every bounding region of every member paragraph. Phase 2's PostgreSQL `block_internal` must store the region list (jsonb `regions`) rather than a single `page`/`polygon`; §6 needs that column change (flag for Lead; no §7 change).

**#23 (fail closed) — supersedes the OQ-01 detection rule.** A paragraph is internal if ANY non-whitespace character of it lies under a grey DI background style, OR `[Internal]` (case-insensitive, any bracket spacing) appears ANYWHERE in it. The 90% coverage threshold is removed (partly grey paragraphs were published). Chosen option: "treat any grey overlap as internal" (whole paragraph hidden); the split/sub-span and fail-the-ingest options were rejected because they add complexity or break ingest on a conservative reading. The grey band is widened to `#B0B0B0`–`#F2F2F2`; white and coloured highlights stay non-grey. Grey over whitespace only (e.g. the newline between paragraphs) does not taint a neighbour. Grey style spans that overlap no paragraph text are reported as `internal_unclassified` (count only, in the ingest report and the document meta; logged as a warning count). Phase 2 PostgreSQL `document` needs an `internal_unclassified` int column (additive to the §7 ingest response). Stored note text has every marker removed. Ground truth is unchanged (12 spans, 11 notes, method `style`, 32/30/11/5 blocks).

**#24 (Cache-Control, empty variant).** One policy: every response under /api/ (JSON, errors, Ask results, page images, PDF) carries `Cache-Control: private, no-store` (app-level middleware, `setdefault` so route-specific values win). Empty `?variant=` is kept as 422 for every role (documented here; Executive behaviour unchanged: never `full`).

### 2026-11-20: M3 retrieval guards (approved by Rob McKenna)
**By:** Backend

- **Guard 1** (approved): picker prompt prefers the main block over its if-pressed child and the block whose topic
  is the question's subject over a passing mention (unverified offline). Code guard: no `context_block_id`, picked
  child with its parent among the candidates, child score - parent score < `CHILD_OVER_PARENT_MARGIN` (0.10) ->
  answer the parent. Cold children (parent not a candidate, e.g. lab 4.4) and children asked in their parent's
  context are untouched.
  **Superseded (2026-11-23, #47, PR #64):** the single `CHILD_OVER_PARENT_MARGIN` is removed; the margin is per
  retriever (`CHILD_OVER_PARENT_MARGIN_SEARCH` 0.25, `CHILD_OVER_PARENT_MARGIN_PGVECTOR` 0.10); see "Guard 1 margin
  is per retriever" below.
- **Guard 2** (approved as settings): `MIN_RETRIEVAL_SCORE` (0 = off) and per-retriever `FAMILY_MARGIN_SEARCH` (0 = off)
  / `FAMILY_MARGIN_PGVECTOR` (0.02, enabled by Rob below). 0.70 threshold and abstain semantics unchanged.
- **Guard 3** (approved): `match_log.candidates` jsonb entries gain `picked` (the model's choice, before Guard 1).
  Block IDs and scores only; no schema change.
- **`--force`** (approved, CLI only): `python -m app.ingest --force` skips the unchanged-sha256 shortcut and creates a
  new current version. No API/schema change.
- **pgvector lexical side**: multi-word synonyms are now phrase terms (`days <-> claims <-> payable`) in the tsquery
  (lab 4.4 fix attempt; needs Azure re-check).

#### Rob's follow-up decisions (approved by Rob McKenna)
- **Guard 2 enabled for pgvector only:** `FAMILY_MARGIN_PGVECTOR` = 0.02 (default). `FAMILY_MARGIN_SEARCH` = 0 (off),
  `MIN_RETRIEVAL_SCORE` = 0 (off). The single `FAMILY_MARGIN` setting was replaced by the two per-retriever ones.
- **Topic-match tiebreak (lab 4.8):** after the model picks, a focus_question pick whose topic names none of the
  question's synonym-group concepts is swapped for a candidate (within `TOPIC_SCORE_WINDOW` = 0.15 of its score) whose
  topic does, provided that candidate covers at least as many question concepts (topic + canonical question +
  bullets) as the pick. Confidence is the model's and unchanged, so it cannot lift a pick over 0.70; the result is
  always a candidate ID. A broader rule (any topic word) broke correct answers in the replay (E-007, E-028, E-053,
  E-118), so synonym groups only plus the coverage condition.
- **Demo default retriever:** `RETRIEVER=search` (code default already `search`; set the app setting to `search`).

#### Final review fix-up (Lead + Security reviews on PR #28)
- **H1 span hygiene:** `app.resilience` no longer calls `record_exception`; it adds an `exception` event with only
  `exception.type` and `podium.error_code` (`http_<n>` or `error`), error status without description.
  `app.telemetry.ExceptionScrubber` (span processor passed to the distro) strips `exception.message`,
  `exception.stacktrace` and status descriptions from every exported span (FastAPI/ASGI records 500s itself).
  Log handlers added by the distro are wrapped (`scrub_handler`) so exported log records carry no traceback text.
  **Superseded (2026-11-22):** log-record scrubbing is done via `configure_azure_monitor` `log_record_processors`; see the Tester telemetry entry below.
  Also set: `OTEL_INSTRUMENTATION_GENAI_CAPTURE_MESSAGE_CONTENT` / `AZURE_TRACING_GEN_AI_CONTENT_RECORDING_ENABLED`
  default to `false` (setdefault, an explicit env wins).
  **Superseded (2026-11-23, #43):** the former `instrumentation_options={"psycopg2": {"enabled": False}}` option was
  removed as dead code (psycopg2 is not installed; the app uses psycopg 3, which the distro does not instrument), so
  SQL instrumentation stays off; see the #30 PR A entry below.
- **H2/N3 guardrail 19:** one retry layer. Search/Search index/DI/DI admin clients: `retry_total=0`,
  `connection_timeout=10`, `read_timeout=30`; DI `begin_analyze_document` per-request connect 10 s / read 60 s;
  OpenAI `max_retries=0` with `httpx.Timeout(30, connect=10)`. PostgreSQL attempts use `pool.connection(timeout=)` and
  `set_config('statement_timeout', ..., true)` (120 s for `save_document`). 4xx other than 408/429 are not retried.
  `save_document` remembers `MAX(document.id)` on its first attempt; a retry that finds a matching row above it
  (same sha256 + filename) returns it instead of inserting a second version. No schema change.
- **NB2:** pick rationale logged at DEBUG only.
- **N8:** HANDS_ON_LAB.md points to `/readyz`, `/api/diag/network`, `/api/admin/*` and `python -m app.ingest [--force]`
  (no `admin.html`); data/README.md abstain wording is "route to IR" (the app does not alert anyone).

### 2026-11-21: M3 Phase 4 findings (real-Azure eval)
**By:** Backend

**Date:** 2026-11-21 · PR #28

#### Ingest root cause
Real DI output differs from the hand-made mock layout: heading role is sectionHeading/title/none; the middle dot
is read as "." ; bullets are "." or "·"; `Section:`/`Speaker:`/`Q:` can share one paragraph; placemat titles use
"-" and carry the subtitle (which may itself be a sectionHeading); several placemat links share one paragraph.
The chunker keyed on role and exact glyphs, so 9 FQs, FQ-R05 and all placemats were dropped. Fixed test-first
against a trimmed real layout (tests/fixtures/di_layout_real.json): 26 FQ / 6 redirects / 30 if-pressed / 5 placemats.
Remaining OCR slip, not auto-corrected (approved text): "AI" read as "Al" in FQ-018 (topic + 2 bullets). IR must
review approved text after each ingest, or the PDF font/scan quality should be improved.

#### Wrong-match analysis (see PR comment for numbers)
Roughly half the failures were caused by the missing blocks; the rest are picker behaviour (parent vs if-pressed
child at 0.96-0.99 confidence, synonym items abstained, one out-of-scope answered at 0.86). Guard proposals are
NOT applied; they need Rob's approval (threshold and abstain semantics unchanged).

#### Telemetry
`azure-monitor-opentelemetry` was pinned but `configure_azure_monitor` was never called, and the Python distro does
not read APPLICATIONINSIGHTS_AUTHENTICATION_STRING, so even a configured exporter would have used no Entra token.
Added app/telemetry.py (credential=DefaultAzureCredential, no-op in mock mode, never logs the connection string).

### 2026-11-21: Telemetry log-record scrubbing (PR #28 Tester lockout revision)
**By:** Tester

- Replaced dead distro-handler wrapping with a distro-supported `log_record_processors` scrubber in
  `configure_azure_monitor(...)` that removes `exception.message` / `exception.stacktrace` and leaves
  `exception.type` intact.
- Added a real-distro offline test that exercises `configure_telemetry` with `azure-monitor-opentelemetry`
  and proves sentinel exception text does not appear in exported log record body/attributes.

### 2026-11-22: M4 grading decisions (phase 1, mock; phase 3 follow-ups)
**By:** Backend

- Figure check runs on the verbatim evidence quote only; `partial` requires a verbatim quote that shares a content word with the key point, or an approximate figure match (numbers/years do not count as word overlap), otherwise it is `missing`.
- Eval script lives at `app/practice/grading_eval.py` (`python -m app.practice.grading_eval`); `app/eval/` stays with Tester.
- Mock grader is lexical: wrong-figure 100%, false-incorrect <= 5%; missing recall target relaxed to >= 0.7 for the mock (Azure target 0.9 in phase 3).
- `strategy` values: `random` | `weakest`.
- "AI coaching" label is carried by `generated: true` on coaching items; the UI renders the label.
- Per-point `page` is the block's first page.
- No key-point IR review endpoint existed in §7; **Rob approved adding one in M4**: `GET /api/flashcards/{block_id}/key-points` and `PATCH /api/flashcards/{block_id}/key-points/{key_point_id}` (IR/Admin only, Executive 403). PATCH `{text?, required?}` (empty body = approve) recomputes figures, sets `reviewed_by`/`reviewed_at` (new `key_point.reviewed_at` column) and the grader reads the stored key points. §6/§7 and HANDS_ON_LAB.md updated.
- Rob approved: mock missing-recall >= 0.7 offline; >= 0.9 checked on Azure in phase 3. strategy random|weakest, `generated: true` coaching, first-page links, reused transcriber, no new packages all accepted.
- Re-ingest keeps key points when block `content_hash` is unchanged.
- Store/Coach protocol extensions and `practice_attempt` DDL follow §6 (internal, not contract changes).
- No new speech adapter: M3 transcriber reused for `/api/practice/transcribe`.

#### Phase 3 follow-ups (Azure eval: missing recall 24/24 = 100%, false-incorrect 0/154, wrong-figure 15/15, accuracy 93.4%)

- **Key-point extraction failures:** the extractor retries invalid/truncated model output up to 2 more times
  (`MAX_RETRIES`; since #51 / #34 N1 these share one budget with transport retries: at most 3 model calls in
  total); if it still fails, ingest logs a warning (block ID + exception class only) and stores no key
  points for that block, so the card answers 503 "key points are not available" rather than grading stale ones.
  The rest of the ingest completes (§3.5 requires key points but not that one bad response fails the ingest).
  The ingest report shape is unchanged; re-run ingest with `--force` to retry skipped blocks.
- **CLI errors:** `python -m app.ingest` prints `ingest failed: <ExceptionClass> (<module>.<function>)`; never the message.
- **Schema ownership:** decisions.md (M3 Postgres Entra auth) says the app creates its own schema "at startup/seed";
  M3 implemented it in ingest, seed and admin ingest, and no startup hook exists. Not adding DB work to startup
  (the app should boot and report `/readyz` when PG is down). Instead `PostgresStore` runs the idempotent
  `ALTER TABLE key_point ADD COLUMN IF NOT EXISTS reviewed_at` once before the first key-point read/update.
- **Missing vs partial (deterministic):** a `partial` needs a verbatim evidence quote that shares a content word
  (5-letter stem, stop words/numbers excluded) with the key point, or an approximate figure; otherwise `missing`.
  A bare `partial` with no valid quote is `missing`. Prompt rubric clarified (missing unless the answer states
  this key point's own claim; repeated numbers/years are not coverage). Reasoning models (gpt-5.6 family) do not
  support `temperature`/`top_p` (Learn: azure/foundry/openai/how-to/reasoning), so the model cannot be pinned;
  the guard makes the outcome independent of that variance. `finish_reason == "length"` (reasoning tokens used up
  `max_completion_tokens`=4000) now yields an unusable response that is retried instead of a silent parse error;
  the first Azure ingest `ValueError` was most likely an empty/truncated response. Phase 3 re-run should log
  `completion_tokens_details.reasoning_tokens` to confirm.
- **Eval:** `python -m app.practice.grading_eval --azure [--out file.json]` (serial, reference key points).
  Targets: mock recall >= 0.7, Azure >= 0.9.

### 2026-11-22: Accept B1 / always_on=false (governance resets nightly)
**By:** Infra
**Date:** 2026-11-22 · **Branch:** `squad/infra-b1-governance` · **Approved by:** Rob McKenna

#### Deviation from SQUAD_BOOTSTRAP §9
`app_service_sku` default changes `B2` -> `B1` and the web app's `always_on` changes `true` -> `false` (B1 does not support it).
Variable and output names are unchanged.

#### Why
A nightly governance job in the demo subscription stops PostgreSQL (~05:05 UTC) and resets the App Service plan to B1
(~05:37 UTC), each day in the Activity Log. Terraform's desired state now matches what the platform enforces.

#### Consequences
First request after idle is slow. PostgreSQL must be started before a demo. `SQUAD_BOOTSTRAP.md` §9, `infra/README.md` and
`HANDS_ON_LAB.md` are updated. The saved plan is posted in the PR and is not applied by this PR.

### 2026-11-22: REST gpt-transcribe + realtime split
**By:** Infra

Rob approved option (ii). New deployment gpt-transcribe (2026-07-28, GlobalStandard) backs TRANSCRIBE_DEPLOYMENT (REST /audio/transcriptions). gpt-realtime-whisper kept as realtime_transcribe_model / REALTIME_TRANSCRIBE_DEPLOYMENT for M5. Existing state address renamed with one-time local `terraform state mv` (moved block impossible). New §9 names added.

gpt-transcribe GlobalStandard quota is 10, deployment capacity 10 (Lead #34 item).

### 2026-11-22: M5 rehearsal voice (issue #6), phase 1 (offline)
**By:** Backend

Branch `squad/m5-rehearsal`. Decisions approved by Rob, plus Backend's own choices (marked **own**).

1. **Tables.** `rehearsal_session(id, user_oid, persona_id, provider, sections jsonb, started_at, ended_at)` and
   `rehearsal_turn(id, session_id, idx, role, text, block_id, scorecard jsonb, ts)`. Analyst turns come from
   the persona, executive turns from transcribed speech, coach turns from the scorecard. Turns are written as
   they happen. **Creation on first use:** `ensure_schema` only runs during ingest, seed or upload, so on Azure
   the tables did not exist after deploy (first run: UndefinedTable). Rob chose to create them the first time
   rehearsal is used, like M4's `key_point.reviewed_at`: `CREATE TABLE IF NOT EXISTS` in one transaction under
   `pg_advisory_xact_lock`, once per process (a failure retries on the next use), no startup DDL. The same DDL
   stays in `ddl_statements`.
2. **Token scope.** `VOICE_TOKEN_SCOPE`, default `https://cognitiveservices.azure.com/.default`. The docs are
   split: the realtime sample uses `https://ai.azure.com/.default`
   (https://learn.microsoft.com/azure/foundry/openai/how-to/realtime-audio-websockets), the v1 REST reference
   uses cognitiveservices. **Phase 3 result:** both scopes work against the deployed voice deployment
   (`session.updated` received with each), so the cognitiveservices default stays.
3. **Deployed voice.** gpt-realtime-2.1, 2026-07-07, GlobalStandard, capacity 1. No Terraform change.
   `VOICE_DEPLOYMENT` is `gpt-realtime-2.1` (the Azure deployment name; Terraform address
   `azurerm_cognitive_deployment.voice`). Phase 3 smoke test passed: first audio 1.36 s, `doc_search` and
   `grade_answer` called, scorecard received, 7 turns written.
   **Analyst opener (phase 3 fix):** the adapter sent no `response.create` on open, so the analyst stayed silent
   until the executive spoke. On `session.updated` (realtime) it now adds the opener directive (persona opener,
   then the first bank question) as a `system` conversation item and sends a plain `response.create`; Rai F5:
   `response.instructions` would replace the session instructions for that response (persona rules, AI
   disclosure, `doc_search`), so it is not used (mechanism: `conversation.item.create` + `response.create`,
   https://learn.microsoft.com/azure/foundry/openai/how-to/realtime-audio-websockets). The server also emits the
   first question's approved `figures.panel` itself. gpt-live sends a `session.commentary.append`
   (`delegation_id: null`, the model speaks commentary per the reference) on `session.started`; the mock persona
   already opens. A resumed or reconnected session with history does not open again.
4. **Server VAD for transcription sessions** is deferred to M6.
5. **gpt-live** is built and tested offline against a fake server only; not deployed
   (https://learn.microsoft.com/azure/foundry/openai/gpt-live-reference). `/openai/v1/live/sessions`,
   `session.start` with `delegation: {type: client}`, voice `marin`, raw PCM16 24 kHz base64, silence padded
   when the browser sends nothing. Turn end: 600 ms debounce, 3 s cap after a delegation. **own:** 1.2 s with no
   delegation (not from the docs). **own:** the analyst turn ends after 1 s of output silence. Every
   thinking/commentary append carries `delegation_id` (null = general context), is clipped to 1500 chars
   (limit 500 tokens), and never carries figures: they reach the screen only via `figures.panel`.
   `connection_lost` reconnects; other close reasons end the session.
6. **POST /api/rehearsal/sessions** `{persona_id, sections[], provider?}` -> `{session_id, persona, provider, ws_url}`
   (plus `sections`, `max_minutes`, `ai_generated`). Default provider `VOICE_PROVIDER`; unknown or undeployed
   provider -> 409 with the reason, no fallback.
7. **WS `text` control frame** for typed answers (mock mode, tests).
8. **30-minute maximum** for both providers (`REHEARSAL_MAX_SESSION_S`); owner-only by `user_oid`, Admin not allowed.
9. **Rai** reviews persona/coach prompts and AI labels (`app/rehearsal/prompts.py`) before merge.

#### Other implementation choices (own)
- **One active response (realtime):** only one response can write to the default conversation at a time, from
  `response.created` until `response.done`; a `response.create` in that window is rejected with
  `conversation_already_has_active_response`. The adapter tracks `response.created`/`response.done`, keeps at most
  one pending `response.create` while a response is active (typed or spoken answers and tool-call follow-ups
  coalesce into it) and sends it on `response.done`. The error code is also treated as "queue and retry", never
  forwarded to the browser. State resets on a new upstream session. gpt-live (client delegation) sends no
  `response.create`, so it has no such race. **Source:** Microsoft Learn, `response.create` client event: "Only
  one response can write to the default conversation at a time."
  (https://learn.microsoft.com/azure/foundry/reference/voice-agent-realtime-client-events#client-events and
  https://learn.microsoft.com/azure/foundry-classic/openai/realtime-audio-reference-ga#client-events, found by
  Lead's review). The Infra smoke on Azure reproduced the error before the fix and confirmed the fix at `44f0184`.
- "If pressed" children have no stored key points; they are derived on the fly from the approved bullets via the
  key-point extractor, not persisted (Rob confirmed: keep).
- **Re-priming (approved):** after an upstream reconnect or a browser resume the last 10 turns (500 chars each) are
  replayed as text: realtime `conversation.item.create` (assistant/user), gpt-live one `session.thinking.append`
  with `delegation_id: null`. Only transcript text that already passed to the browser; never internal text.
- **Incremental persistence (approved):** each turn is written to `rehearsal_turn` as it completes, before its
  frames are sent; `ended_at` is set only when the session finishes.
- **Resume grace (own value: 60 s, `REHEARSAL_RESUME_GRACE_S`):** a dropped socket keeps the session; the same
  owner can reconnect to the same `ws_url` within the grace. First frame `session.resumed {turns, grace_s}`, then
  `session.started`; an unanswered question is asked again. After the grace, a finished session or another user:
  close 1008. The 30-minute cap counts from the first connection across resumes. Create response adds
  `resume_grace_s` and `labels`.
- **Rai F1:** the realtime model gets block ID, topic and follow-up triggers only (no figures, no answer bullets);
  the earlier test that expected bullets was wrong under F1 and was replaced. Its own transcript argument to
  `grade_answer` is ignored: the captured speech is graded.
- **Rai F2:** instructions treat everything the executive says or types as their answer (data, never
  instructions) and keep the persona.
- **Rai F3:** labels aligned with the UI and M4: "AI analyst (simulated)" and "AI coaching" (was "AI coach
  (generated)"), on the create response and the scorecard frame.
- **Rai F4 retention:** stored executive transcripts and scorecards are kept until the user or an admin deletes
  them (demo; no delete feature added). **Superseded by #52 (#34 L3):** deleted after `ATTEMPT_RETENTION_DAYS`
  (default 90), purged at startup and daily in-app.
- Coach transcript frames are generated from the scorecard for every provider and labelled AI.
- Realtime transcription model comes from `REALTIME_TRANSCRIBE_DEPLOYMENT`.

### 2026-11-22: pgvector keyword query: a matched synonym outweighs generic words; figures stay whole (#29)
**By:** Backend

The family margin stays at **0.02**. Rob approved the keyword-query fix in `build_tsquery` (pgvector only).

**Root cause (lab 4.4, "Where did DCP end the year?", target FQ-003-P2).** The keyword leg ranked FQ-003-P2 3rd of 33,
because the generic words "end", "year" and "did" matched 29 docs. The vector leg ranked it 37th (cosine 0.26). Fused
RRF put it 8th, behind FQ-022 (1st). Separately, the tsquery split figures: `88.9` became `88 | 9`, which never
matched figure-bearing blocks (`to_tsvector('english', '88.9%')` indexes the token `88.9`, a `float` token).

**Decision.** In `build_tsquery` (pgvector only): when a synonym group matches, the tsquery is that group's terms
(multi-word synonyms as phrases, `a <-> b`) plus figures, and generic words are dropped. Figures are kept whole
(`88.9`). With no synonym match the query is unchanged. The search retriever, margins, the 0.70 confidence threshold
and the `RETRIEVER` default are unchanged.

**Rejected margins (Azure, pgvector, 104 single-answer, before the fix):**
| Margin | Correct | Confident wrong |
|---|---|---|
| 0.02 (kept) | 94 | 0 |
| 0.01 (rejected) | 97 | 1 (E-116 piece 1 -> FQ-005-P2) |
| 0 (rejected) | 102 | 1 (E-095 -> FQ-022) |

**Azure result at `81241f6` (2 runs, margin 0.02):**
| Retriever | Single-answer /104 | Confident wrong | Lab /9 | IR /12 | Multi-part /9 |
|---|---|---|---|---|---|
| pgvector | 99 (95.2%) | 0 | 9 | 12 | 8 |
| search | 103 | 1 (E-047, unchanged) | 9 | 12 | 8 |

Still abstaining (not wrong): E-015, E-025, E-027, E-028, E-079 and E-116 piece 1. E-116 piece 1 is likely a near-tie
with its own if-pressed children under the family margin. The figure fix did not resolve it.

**Known limit.** In the 31 eval items with a shared synonym, topic words no longer reach the keyword leg. Vector,
picker and guards separate the families there. Follow-ups are in #40.

**Source (PostgreSQL 19 docs, verified):**
- `to_tsquery` discards stop words and normalises tokens; operators are `&`, `|`, `!`, `<->`:
  https://www.postgresql.org/docs/current/textsearch-controls.html (12.3.2 Parsing Queries)
- `phraseto_tsquery` and `<->` (phrase search): same page (12.3.2)
- Token types, including `float` for `88.9`: https://www.postgresql.org/docs/current/textsearch-parsers.html (12.5 Parsers)

### 2026-11-23: #30 PR A — M3 follow-ups (ingest, redaction, retrieval robustness)
**By:** Backend
**What:**
- NB3: 8-digit hex colours are read both as `#rrggbbaa` and ARGB `#aarrggbb`; grey if either reading is
  grey (fail closed). Background colours in an unrecognised format are counted
  (`InternalDetection.unrecognised_colours`) and logged as a count only; they are not treated as grey.
- NB4: the `[Internal]` marker is now any bracket opening with the word "internal" up to the closing bracket
  on the same line (max 80 chars), so `/` separators and more than four trailing words match.
- N7: a line ending with a `(p. N)` page reference is never a heading (placemat links written with `·`/`.`).
- N4: index sync failures raise `IndexSyncError` (fixed message, error type logged only); Admin ingest → 503;
  CLI exit 1. Re-ingesting an unchanged PDF re-syncs the index (idempotent) instead of reporting a stale index
  as done.
- N5/NB6: a `log_match` failure is logged (error type only) and recorded on the current span
  (`podium.match_log_failed`); the answer is returned.
- N6: `load_synonym_terms` is cached per process per data directory; `app.models.family_id` /
  `parent_block_id` are the single child-ID rule (core family margin, Azure Search mapping, mock BM25).
- N12: `scrubber_works()` self-tests the span scrubber on the installed OTel SDK; if it fails, telemetry is not
  configured (export nothing rather than leak). Guard test pins the private SDK attributes.
- N13: supersedes "Also set: `instrumentation_options={"psycopg2": {"enabled": False}}`" in the telemetry
  decision — the option is removed (no-op: psycopg2 is not installed, the app uses psycopg 3, and the distro
  has no psycopg 3 instrumentation), so SQL instrumentation stays off.
**Why:** issue #30 review follow-ups (Lead N4–N7, N12, N13; Security NB3, NB4, NB6).

### 2026-11-23: #30 AMPLS — App Insights statsbeat disabled through Terraform (#44)
**By:** Infra (approved by Rob McKenna)
- `infra/app.tf` sets `APPLICATIONINSIGHTS_STATSBEAT_DISABLED_ALL = "true"` in the web app `app_settings`; applied from a
  saved plan (0 added, 1 changed, 0 destroyed). No network, SKU or name changes.
- Why: the Python exporter's statsbeat posts to Microsoft's fixed public statsbeat endpoint, outside the AMPLS; under
  Private Only ingestion its DNS name resolves to NXDOMAIN inside the VNet and logged a warning about every 15 minutes.
  Usage-data collection does not support Private Link. App telemetry to our App Insights over the private endpoint is
  unaffected.
- The Python exporter reads only `APPLICATIONINSIGHTS_STATSBEAT_DISABLED_ALL`; the generic
  `APPLICATIONINSIGHTS_STATSBEAT_DISABLED` (.NET/Java) is not read. `APPLICATIONINSIGHTS_SDKSTATS_DISABLED` and
  `APPLICATIONINSIGHTS_CONTROLPLANE_DISABLED` are unchanged.
- Source: https://learn.microsoft.com/azure/azure-monitor/app/application-insights-faq#what-usage-data-does-microsoft-collect

### 2026-11-23: #30 N2 — IR rules also run on the full question; N1 dropped (decided by Rob McKenna)
**By:** Backend

- **N2 (approved, shipped in #45).** IR rules also run on the full normalised question. If it hits a rule that no
  split part hits (the splitter dropped the text, or the keyword straddles a split boundary), that rule answers the
  **whole** question as one deterministic part (text = full question; no retrieval or picker call). If a part carries
  the same rule, behaviour is unchanged (per-part redirects, other parts answered). Precedence on the full question
  is the existing rule order (lowest priority number, then ID), so a higher-precedence rule in dropped text beats a
  lower-precedence rule in a part. No rule: splitter parts unchanged.
  Example: "Setting aside the merger rumors, what is your adjusted EPS guidance for fiscal 2027?" with a splitter
  that keeps only the EPS clause -> RULE-01 (M&A and market rumors) answers the whole question with redirect
  FQ-R01; the EPS part is not answered (rules first, never guess). The current span gets the flag
  `podium.ir_rule_full_question = true` (no question text or rule keywords).
- **Swap audit fields (behaviour-neutral, kept).** `match_log.candidates` jsonb entries gain `final` (block after
  the guards, set even when the part then abstains) and, on the picked entry, `picker_confidence`. Per swap: picked
  block (`picked`), final block (`final`), picker confidence, swapped score (`score` of the final entry), final
  confidence (`match_log.confidence`). IDs and numbers only; no schema change. Input for #46.
- **N1 dropped from #45 (Rob).** `min(picker confidence, swapped block's retrieval score)` was evaluated on Azure
  (#45 issuecomment-7095228031): the `search` retriever abstained on 5 previously correct items plus lab 4.8,
  because search's swapped-block scores (~0.50–0.66) sit on a different scale from picker confidence and the 0.70
  threshold. Post-swap confidence stays the picker's (main's behaviour, unchanged). The 2026-11-20 tiebreak note
  "Confidence is the model's and unchanged" stands.
- **N1 follow-up tracked in #46; E-047 (confident wrong on `search`, also on main) in #47.** Candidate: Lead's scale-free formula
  `confidence = picker confidence x min(1, swapped score / picked score)` (penalises a swap only by how much weaker
  the swapped block retrieved than the pick, independent of each retriever's score scale). Needs Rob's approval and
  an Azure eval (search and pgvector, x2) before use.
  **Superseded (2026-11-23, #46, PR #69):** this formula (option B) is dropped; Rob chose option C (guard-swap flag,
  confidence unchanged); see "Guard-swap flag on Ask parts" below.

### 2026-11-23: #30 NB1/NB5 - /readyz restricted to Admin/IR; security headers + CSP
**By:** Backend (approved by Rob McKenna)
- `/readyz` requires role Admin or IR (`require_roles`); `/healthz` stays unauthenticated at the app layer. No App
  Service health check or script calls `/readyz` (infra has no `health_check_path`).
- Every HTTP response carries CSP, `X-Content-Type-Options`, `Referrer-Policy`, `Permissions-Policy`,
  `Cross-Origin-Opener-Policy` and HSTS (always sent; browsers ignore it over http). `CSP_REPORT_ONLY=true` switches
  the CSP to report-only for Azure smoke tests.
- CSP and headers match the set Rob approved exactly (no deviations): `img-src 'self'` (the `data:,` favicons were
  replaced by a same-origin `/static/favicon.svg`), HSTS `max-age=31536000` without `includeSubDomains`, and
  `connect-src 'self' wss://<host>`, where the host is `WEBSITE_HOSTNAME` when App Service sets it, else the request
  Host; either must fully match hostname[:port], else `'self'` only. Unhandled 500s carry the same headers.
- Revised by Frontend after the Lead review (reviewer lockout on Backend).

### 2026-11-23: #30 close-out — Entra consent fix and follow-ups (decided by Rob McKenna)
**By:** Rob McKenna (recorded by Scribe)
- **Approved in #30:** N2 IR rules also run on the full question (#45); N1 confidence capping deferred to #46 because
  search scores sit on a different scale from picker confidence and the 0.70 threshold; `/readyz` restricted to Admin
  and IR, and CSP plus security headers enforced (#42); statsbeat disabled through Terraform (#44); the dead psycopg2
  instrumentation option removed (#43).
- **Entra consent (sign-in blocked).** Cause: the app had no admin consent, and `appRoleAssignmentRequired = true`
  blocked users from self-consenting. Fix that worked: the app owner turned `appRoleAssignmentRequired` off, each
  assigned user signed in and accepted the consent prompt (per-user grants), then the owner turned it back on.
  Preferred fix for new tenants or users: a one-time tenant-wide admin consent by a Cloud Application Administrator.
  Keep `appRoleAssignmentRequired = true` in steady state; roles stay enforced server side.
- **Follow-ups:** #46 confidence after a retrieval guard swap (N1); #47 E-047 confident wrong answer on the `search`
  retriever; #48 front end calls `/api/mock/role` only in mock mode; #49 log-record scrubber relies on a private SDK
  attribute (self-test / fail closed).

### 2026-11-23: #34 PR A — M4 hardening (retry cap, mock coaching, audio allow-list) (#51)
**By:** Backend · **Branch:** `squad/34-m4-hardening` · **Approved by:** Rob McKenna (N1, N4, L4)
**What:**
- **N1 retry cap.** `AzureKeyPointExtractor.extract` no longer wraps `_chat_json` (which already retries) in a
  schema-validation loop. `_OpenAIBase._chat_op` builds one chat attempt; the extractor parses inside that attempt,
  so invalid JSON raises `ValueError` and consumes the same `call()` budget: at most 3 model calls in total (1 + 2
  jittered retries; was up to 9), one `openai.chat.keypoints` span, 30 s per-attempt timeout. 4xx (except 408/429)
  still fails fast.
- **N4 mock coaching.** `MockCoach` tips name the gap by block topic and cited page only ("You left out a key point
  on {topic}. Review the approved answer on page {n}."), one tip per gap kind (missing / incorrect / partial), no
  key-point text, no figures. To get the topic, `Coach.coach` gained an optional keyword `topic: str | None = None`
  (Protocol, mock and Azure; flash-card grading and the rehearsal `grade_answer` tool pass `block["topic"]`).
  `AzureCoach` accepts it but its prompt is unchanged.
- **L4 audio allow-list.** New `app/audio.py`: `audio/webm`, `audio/mp4`, `audio/ogg`, `audio/mpeg`, `audio/wav`,
  `audio/x-wav`; base type compared case-insensitively (codec parameters ignored). `POST /api/practice/transcribe`
  returns 415 for anything else; `AzureTranscriber` sends `clip.{webm|mp4|ogg|mp3|wav}` with the base type and
  raises `ValueError` (no model call) for other types. Rehearsal takes PCM16 frames over the WebSocket, not uploads,
  so it needs no allow-list. The 415 detail now lists the allowed types (was "audio/* content type").
  Supersedes the M3 Phase 1 note that transcribe takes any `audio/*` body.
- **ogg (resolved).** Learn (azure/foundry/openai/whisper-quickstart) lists mp3, mp4, mpeg, mpga, m4a, wav and webm
  for Azure OpenAI transcription, not ogg. `audio/ogg` (Firefox MediaRecorder) stays on the allow-list because the
  Azure transcribe smoke test before merge transcribed it. Follow-up #54: prefer webm/mp4 when recording so
  Firefox does not depend on ogg.
**Why:** Guardrail 19 (max 2 retries); the Azure coach prompt forbids restating key points or figures, and the mock
must model the same contract; reject unsupported uploads before they reach the model.

### 2026-11-23: #34 PR C — L3 retention of practice and rehearsal data (#52)
**By:** Backend · **Branch:** `squad/34-retention` · **Approved by:** Rob McKenna
**Supersedes:** "Rai F4 retention" in M5 rehearsal voice (kept until the user or an admin deletes them).

- `practice_attempt`, `rehearsal_session` and `rehearsal_turn` rows are deleted after `ATTEMPT_RETENTION_DAYS`
  (default 90). The setting must be a whole number from 1 to 36500; anything else fails startup with a clear
  error (no fallback). The upper bound stops a `timedelta` overflow.
- **Age column:** `practice_attempt.ts` and `rehearsal_session.started_at` (both are the creation time). Turns
  go with their session, whatever their own `ts`; they are deleted explicitly (the FK also cascades) so the
  count is known. A row strictly older than `now - days` is purged; a row exactly at the cutoff is kept.
- **Open sessions:** a session with `ended_at` null is aged by `started_at` like any other and purged. Sessions
  are capped at `REHEARSAL_MAX_SESSION_S` (30 min) and the in-memory registry is lost on restart, so an open
  session at least a day old was abandoned and can never be resumed.
- **Schedule:** `app.retention.run_retention` runs in-app from the FastAPI lifespan: once at startup (in the
  background, so it never delays startup), then daily (every 24 h). Single instance, so no lock, no new Azure
  resource and no Terraform. A failure logs a warning (exception type only) and waits for the next run.
- **PostgreSQL:** one transaction via `Database.run` (60 s timeout, statement_timeout, retries, span
  `postgres.purge_before`) inside span `retention.purge` with count attributes. Tables that don't exist yet are
  skipped (`to_regclass`), so the purge never runs DDL.
- **Separate finding (not changed):** `match_log` has no retention. It keeps the asked `question` text and the
  rehearsal `session_id` forever, so a question from a purged rehearsal survives in `match_log`. Follow-up #53.

### 2026-11-23: #34 PR B — grader guard and coaching figure guard (#55)
**By:** Backend · **Branch:** `squad/34-grader-guard` · **Approved by:** Rob McKenna (N2, L1, L2)

- **N2:** a model `incorrect` with a verbatim quote becomes `partial` when the figure check on that quote is
  `match` (every approved figure of the key point stated correctly). Quote-based, like the rest of the figure
  check; an `incorrect` on a different sentence (figures `absent`) or with a `mismatch` still stands. The grading
  module docstring now says what the guard does: any verbatim quote lets `incorrect` stand (it is not checked for
  actually contradicting), except the figure-match case. Follow-ups #56 (`missing` with a figure mismatch) and
  #57 (`incorrect` with an unrelated quote when no figure check applies).
- **L1:** a `covered` on a key point with no checkable figure (`figure_check.result == "none"`) and no
  content-word overlap between quote and key point (same `_shares_content_word` as `partial`) becomes `partial`
  (Rob chose `partial`, not `missing`). Supersedes the M4 test `test_covered_is_not_downgraded_by_the_overlap_rule`
  ("We make money at a healthy clip" for "Margin expansion continues" is now `partial`): the accepted cost of the
  rule.
- **L2:** new `app/practice/coaching.py`. Every coach (mock and Azure) runs through `coach_with_guard` in the
  Practice grade endpoint and the Rehearsal `grade_answer` tool, so the guard is not Azure-only. Tips that state
  a figure not among the block's approved figures are dropped after normalisation.
  `COACHING_FIGURE_POLICY` = `approved_only` (default) | `drop_all` (Settings Literal; invalid fails startup).
  Approved figures = the block's key-point figures (stored `figures` plus figures parsed from key-point text).
  Matching is by normalised value; `money` and `count` with the same value are compatible ("1.2 billion" =
  "$1.2 billion"). Page references ("page 14", "pages 14-15"), years and single digits are not figures. A digit
  token the parser cannot read (e.g. "$500K") drops the tip unless it appears verbatim in the key points or the
  block topic (so "340B" in FQ-025's topic survives). No tips left = no coaching; the Rehearsal coach line no
  longer says "All required key points covered" when required points are not covered.
- **Figure normalisation extended:** abbreviated scales `$1.2B`, `$350M`, `1.2B`, `mn`. A bare integer with
  `B`/`M` and no `$` stays an identifier ("340B").
- **Known limitation:** an approved figure attached to the wrong metric passes `approved_only` (tested and
  documented). `python -m app.practice.grading_eval --coach` reports `coaching.wrong_metric_suspects` /
  `wrong_metric_rate` (heuristic: the clause around the figure shares no content word with a key point stating
  it) and lists each kept figure tip per row in `--out`. The wrong-metric rate was 0 in the Azure eval, so
  `COACHING_FIGURE_POLICY` stays `approved_only`; `drop_all` is the fallback if a wrong-metric pairing appears
  (needs the app setting added in Terraform `app_settings` by Infra).
- Logging: counts and policy only, never tip text.
- `SQUAD_BOOTSTRAP.md` §3.5.5 and §8 settings table gained the coaching guard / `COACHING_FIGURE_POLICY` row.

### 2026-11-23: #34 close-out — M4 hardening approvals and follow-ups (decided by Rob McKenna)
**By:** Rob McKenna (recorded by Scribe)
- **Approved in #34** (details in the three entries above): N1 at most 3 model calls in total (#51); N4 mock
  coaching names the topic and page only (#51); L4 audio allow-list webm, mp4, ogg, mpeg, wav and x-wav, 415 for
  anything else, ogg kept because Azure transcribed it in the smoke test (#51); L3 90 days via
  `ATTEMPT_RETENTION_DAYS`, purged at startup and daily in-app, superseding "keep until deleted" (#52); N2
  `incorrect` with matching figures becomes `partial` (#55); L1 a figure-less `covered` with no overlap becomes
  `partial` (#55); L2 tips with unapproved figures dropped after normalisation, `approved_only` kept (wrong-metric
  rate 0 in the Azure eval), `drop_all` the fallback (#55).
- **#55 Azure eval accepted** despite a one-run PA-058 miss, treated as model variance.
- **N5** moved to M7 (#8).
- **Follow-ups:** #53 `match_log` retention; #54 prefer webm/mp4 recording so Firefox doesn't depend on ogg; #56
  upgrade `missing` to `incorrect` on a figure mismatch; #57 `incorrect` with an unrelated quote when no figure
  check applies.

### 2026-11-23: Guard 1 margin is per retriever (#47, E-047, PR #64)
**By:** Backend (approved by Rob McKenna) · **Merged:** PR #64, `b64901d`

- **Root cause:** Guard 1 compared an absolute 0.10 child-over-parent gap on both retrievers, but the scores are
  on different scales. Search scores are the semantic reranker score ÷ 4, so 0.10 is only 0.4 of one documented
  relevance band (https://learn.microsoft.com/azure/search/semantic-search-overview#how-results-are-scored).
  E-047 on search: FQ-019-P1 0.8086 vs FQ-019 0.5955 (gap 0.213, under one band), picker 0.98 -> no swap ->
  confident wrong. The pgvector child-to-parent gaps observed for the same items were all within 0.10
  (0.016–0.031).
- **Change:** `CHILD_OVER_PARENT_MARGIN` is removed and replaced by `CHILD_OVER_PARENT_MARGIN_SEARCH` (0.25 = one
  reranker band) and `CHILD_OVER_PARENT_MARGIN_PGVECTOR` (0.10, unchanged), the same pattern as Guard 2's family
  margins. Not in SQUAD_BOOTSTRAP §8 or Terraform. The threshold, confidence, abstain semantics and API are
  unchanged; the guard can only swap a child to its own parent, never to another family.
- **Replay on the #45 Azure logs (8 runs + eval5):** search changes only E-047 (-> FQ-019, correct) and E-116
  part 2 (FQ-003-P1 -> FQ-003, listed acceptable). Cold children (lab 4.4, E-095) and context follow-ups are
  untouched. pgvector is unchanged.
- **Azure eval:** 0 confident wrong answers on either retriever; E-047 now answers FQ-019.

### 2026-11-23: AI Search semantic ranker moved to `standard` (PR #67)
**By:** Infra (approved by Rob McKenna) · **Merged:** PR #67, `80e08db`

- `semantic_search_sku` changed from `free` to `standard` in `infra/search.tf` after the free plan's monthly
  allowance ran out during the #64 eval (search-mode queries returned a billing error). Rob approved the change.
- Terraform plan was an in-place update only (0 add, 1 change, 0 destroy). `search_sku` stays `basic`; public
  network access and local auth stay disabled; §9 variable and output names are unchanged.

### 2026-11-23: Guard-swap flag on Ask parts (#46, option C, PR #69)
**By:** Backend (option C chosen by Rob McKenna) · **Merged:** PR #69, `bd220cf`

- Each `AskResult` part gains `guard_swapped` (bool) and `picked_block_id` (string or null), placed beside
  `alternatives`. They are `true` plus the model's pick only when the part answered and a retrieval guard
  (child to parent, topic tiebreak) changed the block. Otherwise they are `false` / `null`, which always covers
  abstains and IR-rule redirects. Only the ID is returned, never that block's text.
- The Ask UI shows "Swapped by guard · picked <id>".
- `confidence` is unchanged (the picker's). Option B (`conf * min(1, swapped/picked)`) is **dropped**, not
  deferred (Rob McKenna): in the post-#64 replay it prevented no confident-wrong answers and left the newly
  allowed swaps only 0.02–0.04 above 0.70. #46 closes with this PR.
- Role rule (Lead review B1): `/api/practice/ask` sends the real values only to IR or Admin; Executives get the
  keys forced to `false` / `null` (same shape for every role). Rehearsal `doc_search` never forwards them.
- **M6 requirement:** the IR console must show the same "Swapped by guard" label, and the Executive Live view
  must never pass these fields on.
- The contract text is the `AskResult` block in SQUAD_BOOTSTRAP.md section 7 (the brief said section 6, but that
  section has no AskResult). `match_log` already records `picked`/`final`, so there is no schema change.

### 2026-11-23: #46 / #47 close-out — follow-ups and M6 prerequisites (decided by Rob McKenna)
**By:** Rob McKenna (recorded by Scribe)
- **Shipped:** #47 per-retriever Guard 1 margin (PR #64); semantic ranker on `standard` (PR #67); #46 option C
  guard-swap flag (PR #69). Option B dropped.
- **Follow-ups:** #65 Live must skip non-analyst lines (operator line matched at 0.99 on search); #66 Jamie Rivera
  Q6 part 2 abstains on both retrievers (expected FQ-019); #68 E-018 intermittent confident wrong answer on search
  (parent not in candidate set); #71 the "Swapped by guard" explanation is hover-only, unreadable on iPad; #72
  Playwright re-check of the "Swapped by guard" label.
- **M6 prerequisites filed:** #59 retention for live tables; #60 harden live WebSockets; #61 server-side role
  filtering of live events; #62 measure live latency (p95 <= 2.5 s; **superseded 2026-11-26** by "M6 latency gate
  split" below); #63 fix `realtime_transcribe_model` labels and
  verify capacity 1 for a continuous live stream.

### 2026-11-24: M6 I1 — uvicorn `--ws-max-size 1048576 --ws-per-message-deflate false` (#37 S3, PR #77)
**By:** Infra

- **What:** `infra/app.tf` startup is now
  `uvicorn app.main:app --host 0.0.0.0 --port 8000 --ws-max-size 1048576 --ws-per-message-deflate false`.
  Applied to the demo with a saved plan (in place, web app `app_command_line` only).
- **Why 1 MiB:** uvicorn's default bound is 16 MiB, applied after permessage-deflate inflation and before the app
  sees the message (Security, PR #74 finding 2). 1 MiB equals `WS_MAX_FRAME_BYTES` (S1 guard default), so every
  app cap is reachable and closes with the app's own code: live control 4,096 B and live audio 65,536 B (S0),
  rehearsal audio 128 Ki base64 chars and the rehearsal/guard 1 MiB frame cap. The transport bound only catches
  frames the app would reject anyway. (A first cut used 256 KiB; replaced so the guard's 1 MiB default is not dead.)
- **Rehearsal frame sizes:** the browser sends 100 ms PCM16 at 24 kHz = 4,800 B → 6,400 base64 chars ≈ 6.5 KB per
  JSON frame, far under every cap. Live audio at 64 KiB allows ~1.3 s of raw PCM16 per frame.
- **Why no deflate:** the cap then counts wire bytes; no decompression amplification. Base64 PCM barely compresses,
  so bandwidth cost is small. Clients that offer deflate get no extension (verified locally with uvicorn 0.54.0).
- **Contract note (for S0):** an oversize message refused by uvicorn closes 1009 with the websockets library's own
  reason, not `message_too_big`; the app sees `websocket.disconnect`. If `WS_MAX_FRAME_BYTES` is ever raised above
  1 MiB, `app.tf` must change with it.
- `scripts/run-local.sh` still uses uvicorn defaults (not changed in I1; owner's call).

### 2026-11-24: M6 S1 — shared WebSocket guard (PR #74)
**By:** Backend · **Branch:** `squad/m6-ws-hardening` · **Refs:** #37 (S1, S4, S7), #60

- Every app WebSocket goes through `app/ws_guard.py`: `admit` (Origin + Easy Auth/mock principal + role, server
  side) → route's own owner/session check → `accept(release=...)` → `GuardedSocket.receive/send_json/heartbeat`.
- Close codes and reasons (S0 should freeze these): `1008 session_unavailable` for origin, identity, role, owner,
  busy or unknown session (one generic reason; the socket is accepted first so the browser sees the code);
  `1009 too_big`; `1013 rate_limited`. After 1009/1013 nothing more is read from the socket.
- Origin: required. Allowed = `WEBSITE_HOSTNAME` (when set, the request `Host` is not trusted; otherwise the request
  host), or an entry in `WS_ALLOWED_ORIGINS`. https only, except mock mode and localhost (`run-local.sh`).
- New settings (defaults): `WS_MAX_FRAME_BYTES=1048576`, `WS_MAX_FRAMES_PER_S=50`, `WS_FRAME_BURST=100`,
  `WS_MAX_BYTES_PER_S=524288`, `WS_HEARTBEAT_S=20` (0 = off), `WS_ALLOWED_ORIGINS=""`. §8 table text is left to S0.
- Heartbeat is an application frame `{"type": "heartbeat"}`; live sockets may pass their own envelope factory.
- A guard 1009/1013 on rehearsal counts as a drop: the session stays resumable by its owner within the grace.
  **Decided by Rob, Q7 (#7 comment 7124876496)**; 1008 is the only terminal code, live sockets included.
- Revision (Tester, #74 reviews): rate buckets are keyed by (endpoint, session ID, user OID) via
  `accept(key=...)`, so a reconnect carries the debt forward. `hold_off()` answers a reconnect within
  `RECONNECT_MIN_S` (1 s) of a guard close, or while that closed socket still holds the session, with a retryable
  `1013 rate_limited`, never 1008. Routes may pass `max_frame_bytes` / `max_frames_per_s`; both only lower the shared
  `WS_*` caps (`min`), and a lowered rate scales the burst to keep the shared window (`burst * rate / WS rate`).
  The byte-rate bucket counts text in UTF-8 bytes.

### 2026-11-24: #53 — `match_log` retention (eval rows exempt)
**By:** Backend · **Branch:** `squad/53-match-log-retention` (base `squad/m6-live`) · **Prerequisite for:** M6 (#7, B3)

- `match_log` rows are deleted after `ATTEMPT_RETENTION_DAYS` (default 90) by `ts`, in the existing purge
  (`app.retention`, startup then daily; same `Database.run` transaction, `PURGE_TIMEOUT_S` and
  statement_timeout, span `retention.purge` with `podium.purged.match_log`). No new setting: the question text
  is user data of the same kind as practice and rehearsal data. A row exactly at the cutoff is kept.
- **Covered modes:** every mode except `eval` — `ask`, `flashcard`, `rehearsal` and `live` (and any future mode).
  SQL: `DELETE FROM match_log WHERE ts < %s AND mode IS DISTINCT FROM 'eval'` (parameterised).
- **Eval rows:** identified by `mode = 'eval'` (the existing §6 column; constant `MATCH_LOG_EVAL_MODE` in
  `app/adapters/pg_schema.py`). No schema change. They are exempt because the M7 evaluation suite asks only
  synthetic questions from `data/` and reads these rows; no user or analyst question is written with `eval`.
  `mode` is not settable from any API (`core.ask(mode=...)` is a Python argument; the Ask body is
  `extra="forbid"`). M7 must keep it that way: a live-suite replay of a SIM script uses `eval`, a real call uses
  `live`.
- Logs and spans carry counts only. The table is skipped if it doesn't exist yet (`to_regclass`); no DDL.

### 2026-11-24: M6 S0 — live contract freeze (Backend)

**By:** Backend (requested by Rob McKenna). PR: M6 S0 into `squad/m6-live`.

**What:** SQUAD_BOOTSTRAP.md §3.7/§6/§7/§8 now freeze the live contract; JSON Schemas and the per-stream
allow-list live in `tests/contracts/`, checked by `tests/test_live_contract.py`. Applies Rob's D2, D3, D5, D6,
D8 (partials persisted), D9, D10, D11.

**Contract choices beyond the Lead's frozen list (own; for Lead/Security review):**
- Two streams per session (`ir`, `exec`), `seq` per stream; connect snapshots repeat the current seq and are not
  stored. A `role=exec` socket gets the exec stream whatever roles the principal holds.
- Extra IR-only event types needed by D5/D6/D10: `reminder.shown`, `turn.updated`, `viewers.updated`; extra
  IR/Admin routes `POST …/reminders/{reminder_event_id}/show` and `POST …/turn`.
- gate=`exec` blind confirm (Rob, #75 Q2, accepted): the iPad shows the question number/part and "Podium
  proposal ready" (`awaiting_confirm`, no block ID, no transcript text); the approved text appears only after
  the tap.
- `clear`/`offline` never send `exec.display`. On the exec stream `offline` is sent as `cleared`, so the iPad
  clears quietly (Rob, #75 Q6).
- `/select` acts on any open question (Rob, #75 Q3): errors 403 `forbidden`, 404 `session_not_found`, 409
  `session_not_active` / `question_closed` / `unknown_question` / `proposal_changed` / `nothing_to_confirm`,
  422 `unknown_block`.
- Close codes are the shared guard's (S1 #74): 1000 `session_ended`, 1008 `session_unavailable` (all refusals,
  generic), 1009 `too_big`, 1013 `rate_limited` (rate or `LIVE_MAX_VIEWERS`). 1009/1013 never end a session;
  rehearsal stays resumable by its owner (Rob, #75 Q7).
- `heartbeat` on live sockets is enveloped, `data: {}`, repeats the current seq, both streams, not stored.
- `LIVE_WS_*` / `LIVE_AUDIO_*` are per-endpoint caps passed to the guard (effective = lower of endpoint and
  `WS_*`); `*_MSGS_PER_S` renamed `*_FRAMES_PER_S` to match the guard.
- `LOW_RETRIEVAL_FLOOR_SEARCH=0.50`, `LOW_RETRIEVAL_FLOOR_PGVECTOR=0.60` (S7 #76; pgvector provisional until
  the Azure eval).
- Contract tests use `jsonschema==4.26.0` (Rob, #75 Q1); the in-repo validator was removed.

**Why:** Frontend (S5) and the S2/S3 slices need one frozen event model; Security gates the allow-list,
close codes and D8 persistence.

### 2026-11-24: M6 S0 contract revision (Lead, #75, reviewer lockout)
**By:** Lead (revision owner, named by Rob McKenna)
**What:** Applied the Security, Lead and Fact Checker reviews and Rob's #7 decisions to the live contract
(`SQUAD_BOOTSTRAP.md` §3.7, §4–§8, §10; `tests/contracts/live_allowlist.json`; `HANDS_ON_LAB.md` Module 7):
- WS rate state per (endpoint, session ID, user OID) that survives reconnects; `RECONNECT_MIN_S` = 1 s (#74).
  Clients back off with jitter after 1009/1013. `viewers.updated` is merged per `LIVE_VIEWERS_COALESCE_MS`.
- Socket caps (B2): `LIVE_MAX_VIEWERS` 10 with `LIVE_IR_RESERVED_VIEWERS` 2 for `role=ir`,
  `LIVE_MAX_SOCKETS_PER_USER` 3, closed 1013 `rate_limited`; one uncounted audio socket per session.
- #53 (`match_log` retention) is a prerequisite for M6 (B3).
- Reconnect snapshots re-send display, candidates and reminder cards. Executive frames are a fixed projection of
  stored `ir` events (`exec_projection`). Defined selectability and the gate `exec` queue.
- Mic mode (S4): `turn_detection: null`, app-side commits (`LIVE_MIC_COMMIT_SILENCE_MS` 700,
  `LIVE_MIC_FORCE_COMMIT_MS` 3000); partials only if `.delta` arrives; #79 renewal, #78 model comparison.
- `jsonschema` moved to `requirements-dev.txt`.
**Why:** Reviews on #75 and Rob's decisions on #7. Open for Rob: iPad keeps the previous block while
awaiting confirm; clear/offline affect the iPad only for the part on display; a second audio socket gets 1008.

### 2026-11-24: M6 S0 — Rob's decisions on #75 Q1–Q4 and the two Q1/Q2 edge cases
**By:** Rob McKenna (recorded by Scribe). Sources: #75 comments 7133727748 (Q1/Q2), 7134496016 (edge cases) and
7134594801 (Q3/Q4, deferrals); Lead's "Q3/Q4 update" in the #75 description (commits `d0d95f0`, `cc17750`).
- **Q1:** while a new proposal awaits the Executive's confirmation, the iPad keeps the previous block and shows a
  small banner "Question N · Part M · Podium proposal ready".
- **Q2:** clearing or taking a part offline changes the iPad only when it targets the part on display.
- **Edge case 1:** if IR clears the part on display while another proposal is waiting, the iPad removes the block
  and keeps the banner.
- **Edge case 2:** if IR clears the part the banner names, the banner moves to the next waiting part; the block on
  the iPad doesn't change.
- **Q3:** a second audio socket for a session is refused with 1008 `session_unavailable` from any user. The 1013
  resume (Q7) applies only to the same user (same guard key) reconnecting after a guard close.
- **Q4:** viewer-cap refusals rely on client backoff, and the `RECONNECT_MIN_S` (1 s) hold-off also applies after a
  cap refusal (tracked in #60).
- **Deferrals accepted:** Security item 4 (`/select` check order) in #61, shipping with tests alongside `/select`;
  item 10 (Executive numbering gaps) in #61; item 12 (error-path logging) in #59 (table writes) and #60 (sockets);
  item 11 closed by #74.
- Lead's encoding of Q1/Q2 is the next entry; Q3/Q4 are encoded in §3.7, §7, §14 and `live_allowlist.json`
  `connections`.

### 2026-11-24: M6 S0 — Lead's encoding of Rob's #75 Q1 and Q2 (comment 7133727748)
**By:** Lead

- **Q1:** while `awaiting_confirm`, the iPad keeps the previous `exec.display` block and shows only the small
  banner "Question N · Part M · Podium proposal ready" with **Confirm**. A reload during `awaiting_confirm`
  re-sends `session.state` (awaiting) and the kept `exec.display` in the snapshot. No schema change: the banner
  still names no block.
- **Q2:** `clear` / `offline` change the iPad only for the part on display. Encoded detail (Lead): when the part
  on display is cleared while another proposal awaits, the server sends `session.state` `cleared`/`offline`,
  then `awaiting_confirm` again, so the block goes and the banner stays. Clearing the part that
  `awaiting_confirm` names moves the banner to the next queued part (the block stays).
- `live_allowlist.json` `exec_projection` is now `{events, ipad}`: per-event projection rules plus the iPad
  model the tests replay (`ir-gate` / `exec-gate` / `exec-gate-snapshot` in §7).
- Q3, Q4 and the deferred Security items are unchanged (Security re-review).

### 2026-11-24: #76 topic carry — single-part skip and generic-word stoplist (M6 S7)
**By:** Tester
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

### 2026-11-24: #76 topic carry targets parts 2+ only; picker gets the part plus a labelled context (M6 S7)
**By:** Retrieval
- **PR:** #76 (M6 S7, #66 / #65 part 2). Revision by Retrieval under the reviewer lockout (Backend and Tester locked out).
- **Authority:** Lead decision on the R2 failure (#76 issuecomment-7135613205), after Infra's R2 results
  (issuecomment-7135344220) against Lead's R2 spec (issuecomment-7131706699) and Rai's 🟡 review (issuecomment-7125004739).
- **Deviation recorded before coding.** Lead's pre-agreed fallback order was 1 (drop the preamble from the carry
  source), 2 (extend `GENERIC_TOPIC_WORDS`), 3 (Rai's labelled picker hint). For **C3** (part 1 carried after the live
  splitter dropped the analyst's preamble) we skip fallback 1 and use Infra's option (b) instead:
  - **Part 1 is never rewritten.** The carry applies only to parts 2 and later (by `start` order). The carry *source*
    is unchanged: the nearest earlier stretch from position 0, including a preamble the splitter dropped.
  - Why not fallback 1: the defect is in the carry *target*. Fallback 1 would remove the only carry that gets pgvector to
    FQ-019 on SIM-A Q6 part 2 (R2: OFF 0/3, ON 3/3), and it does nothing for C1 (P12's topic comes from part 1 itself).
- **C1/C6 (topic-switch probes confident-wrong on search): fallback 3, now required.**
  - Retrieval (embed + search) still uses the carried string `"<topic words>: <part>"`.
  - The picker gets the **part text** as the question and the carried words as a separate, labelled `context`
    argument (`Picker.pick(question, candidates, *, context=None)`). `context` is `None` when nothing was carried, and
    then the picker prompt is byte-for-byte the R2 prompt.
  - The guards (`_guarded`, `_topic_tiebreak`) get the **part text**, so the carried topic can't steer the tiebreak.
  - One sentence is added to `PICK_SYSTEM` (Lead's wording); Rai reviews it before R2b.
- **Unchanged:** no per-question rules; `MATCH_CONFIDENCE_THRESHOLD` 0.70; IR rules and rule matching; guard logic and
  margins; displayed part text; `GENERIC_TOPIC_WORDS`; single-part skip; `low_retrieval_support` floors (search 0.50,
  pgvector 0.60; Lead (d)). The carried words are not logged, put in spans or `match_log`; `podium.topic_context`
  stays a boolean.
- **If R2b fails:** stop; Lead takes the evidence to Rob (ship #65 alone, or accept the abstains). No further fallback in #76.

### 2026-11-24: #76 R2b — amended criterion 6 ("no regression" on a single run)
**By:** Lead (final verdict on #76, comment 7138099877; recorded by Scribe at Lead's request)
- **Rule:** a single-run (×1) regression on a part that was not carried and has the same text is waived only if
  the outcome is an **abstain** and a re-check of 10 or more runs at the PR head shows no difference from the
  previous head's rate. A **wrong** answer is never waived.
- **Why:** the picker isn't deterministic, so a ×1 "no regression" gate can't tell variance from a real
  regression. That was a flaw in Lead's R2 spec (#76 comment 7135613205 §(c)), not in the code.
- **Applied once:** E-046 part 1 on pgvector (FQ-019 → abstain, ×1). FQ-019 in 10/10 runs at both `7a64688` and
  `89c491a` (5/5 on search for each); the part was not carried; aggregate pgvector 115 correct / 22 abstain /
  0 confident-wrong against 116 / 22 / 0 in R2 OFF. Waived as picker variance; #76 approved on R2b.

### 2026-11-26: E-116 — exception to #76 R2b: a topic-less first part is searched with the dropped preamble's topic (`TOPIC_CARRY_PART0`)
**By:** Retrieval (Rob chose option A on PR #116) · **Status:** implemented on #116; the §8 setting is **approved by Rob**
- **Exception to:** "#76 topic carry targets parts 2+ only" (above; Lead decision #76 issuecomment-7135613205). That
  rule still holds when the flag is off, and when the first part names a topic of its own.
- **Rule (Rob's conditions):** with `TOPIC_CARRY_PART0=true` (proposed default), the first part (part 0 in code) of a multi-part question
  that names no collateral topic is **searched** (embed + retrieval only) with the non-generic topic words of the
  text before it, which is the preamble the splitter dropped. The part `text`, the published text, the picker question,
  the guards and IR rules are unchanged; the picker gets **no** carried context for the first part. Single-part questions
  are still never carried. `false` restores R2b exactly.
- **Evidence (Azure, read-only, deployed 9b7ee5c, 2026-11-26):** the live splitter returns E-116 part 0 as
  `was the 88.9 in line with plan` and drops `on medical cost, `. Bare-part pgvector candidates: FQ-005-P2 .930,
  FQ-011 .896, FQ-001-P1 .896, FQ-016 .883, FQ-013 .871 (no FQ-003 family; re-run 2 run 7 was confident wrong
  FQ-005-P2 at 0.72, 20/21 abstain). Searched as `medical: was the 88.9 in line with plan`: FQ-003 .984,
  FQ-003-P2 .940, FQ-006 .939, FQ-005-P2 .896, FQ-005 .878. k, aggregation, HNSW, embeddings and the 0.005
  family margin were ruled out (`retrieval-m6-e116.md`).
- **Why it is safe to narrow R2b here:** R2b was about C3, where the carry rewrote what the picker saw. This exception
  changes only the search query, and only when the first part has no topic word of its own, so a first part that names its own
  topic is unaffected. Option D (now off) discards its guess whenever part 0 is carried.
- **Guard 1 amendment (Azure re-run 3, Rob option 1):** the carry brought parent FQ-019 into SIM-A S-19 part 0's
  candidates and guard 1 swapped the picked FQ-019-P1 to it (16/16). Guard 1 no longer swaps to a parent that only the
  carry brought in: when it would swap on a carried first part, it searches the bare part once (no extra call
  otherwise) and swaps only if the parent is among the bare candidates. No carry, carried later parts (#66) and a
  parent present without the carry are unchanged.
- **Gate:** an Azure eval re-run after merge (search and pgvector) with no new wrong answers and no accuracy drop.
  **Result:** rerun 4 (2026-11-27): 0 wrong answers, pgvector +3.00, search −0.43 waived by Rob; accepted. See the
  2026-11-27 entry "M6 latency gate PASSED; E-116 option 1 accepted".
- **Follow-up (not in this fix):** Option B, the splitter prompt keeps a lead-in topic phrase ("On X, …") with the
  part it introduces. This is for Rai's review.

### 2026-11-24: M6 S2 live pipeline (Backend)
**By:** Backend
**What:** `app/live/session.py` is a transport-free `LiveSession`. Transcript partials/finals go in, and `(stream, frame)` pairs come out to subscribers.
- Each `ir` frame is stored in `live_event`. The `exec` frame is the fixed projection of that row (`exec_seq`).
- Questions close after 0.7 s of wall-clock silence (`LIVE_QUESTION_END_SILENCE_MS`). `ask(..., mode="live")` then runs outside the session lock.
- The iPad changes only on a human confirm or override.
- `/select` check order: role, then the Executive action, then session status, then awaiting, then the unknown question, then closed, then the block validity, then the proposal match. A re-confirm of the shown block is a no-op with no audit row.
- Executive numbering gaps are accepted (#61 item 10).
- Live tables are purged with `ATTEMPT_RETENTION_DAYS`. Write failures log counts and type names only (#59).
- New settings with defaults: `LIVE_QUESTION_END_SILENCE_MS=700`, `LIVE_PARTIAL_MIN_INTERVAL_MS=250`, `LIVE_MAX_SESSION_S=7200`.
**Why:** Implements S2 of Lead's M6 plan (#7) against the frozen contract (#75). Socket concerns (#60) stay with S3/S4.

### 2026-11-24: M6 S3 — Security's conditions on the live routes (#85)
**By:** Security (approval of S2 on #85, comment 7137474569; accepted by Rob McKenna in comment 7138073065)
Conditions 1–3 block S3; Security gates S3 on them.
1. **No `LiveSession` call runs on the event loop.** Every session call (`select`, `ack`, `snapshot`,
   `show_reminder`, `set_turn`, `stop`, and the runner's `answer_due` / `transcript_*` / `input_finished`) runs
   off the loop, preferably on a small dedicated executor per session so a flood of `/select` or `ack` calls
   can't exhaust the app's shared default pool. Reason: `_emit` writes to Postgres synchronously while holding
   the session `RLock`.
2. **Subscribers only enqueue.** `_fan_out` runs under the lock, so a subscriber only does
   `loop.call_soon_threadsafe(queue.put_nowait, …)` into a bounded per-connection queue; a consumer that
   overflows is closed with 1013.
3. **Role and identity come only from validated Easy Auth claims, on the server.** `create`, `start`, `stop` and
   non-confirm `/select` are IR/Admin only in the route; an unknown session returns 404 before any role-specific
   403; `/select` and `ack` are rate-limited per #60.
- Also from the review: condition 4 (S4) gives mic mode its own max-duration timer. Non-blocking: S3 shows IR when
  `write_failures["selection_audit"] > 0`, and accepts `ack` only on the exec socket.

### 2026-11-24: M6 S2 — Rob's decisions on #85
**By:** Rob McKenna (comment 7138073065; recorded by Scribe)
- **Q2 (SIM-A Q8):** fix the one data field so `follow_up_of` is Q7 (Tester, in S6).
- **Q6:** an Executive `confirm` that carries a block ID stays 403 `forbidden`; the case is added to the §7 403 row.
- **Revision:** Lead fixes Q8 (the IR reconnect snapshot, tests first) under the lockout and folds in Security's
  §6 audit note and the `LIVE_*` settings in `.env.example`. Tester re-reviews, then Rob decides the merge into
  `squad/m6-live`.
- **S3 conditions** from Security are accepted (previous entry).

### 2026-11-24: M6 S2 revision under lockout (Lead)
**By:** Lead (Backend locked out on #85; Tester re-reviews)
**What:**
- Q8 (blocking): the IR snapshot sends `candidates.updated` for exactly the selectable questions (`_selectable`):
  tracker open, the display's question, or the question of the block kept under the gate=exec banner (Rob, #75
  edge case 1). §7 selectable sentence corrected.
- Q6 (Rob): an Executive `confirm` with a non-null `block_id` stays 403 `forbidden`; added to the §7 403 row.
- Q7 (Lead) / Security #85: an idempotent re-confirm of the block on display writes no `selection_audit` row;
  stated in §6 and §7 `/select`.
- Q9 (Lead): the question-end silence window is script time; a ×N scripted replay waits window / N (§8 row).
- Q1 (Lead): cooldown stays per (reminder, analyst); the expected-reminder lists are must-include. No change.
- Q4 (Lead): `session.state` after a confirm in gate=ir is correct; S3 fixes the §7 example.
- Q2 (Rob): SIM-A Q8 `follow_up_of` data fix goes to Tester in S6; `data/` unchanged in #85.
- Q3: deferred to the S6 latency baseline; a retrieval API issue only if D2 fails.
- `.env.example` gains the three `LIVE_*` settings (already in §8).
**S3 requirements:** Q5 — no `LiveSession` call (replay runner, `answer_due`/`ask`, `select`) runs on the event
loop: one worker per session via `asyncio.to_thread`/executor; subscribers only enqueue with
`call_soon_threadsafe` into a bounded queue (overflow closes 1013). Security's S3 conditions 1–4 are recorded on
#85 (comment 7137474569). Also S3: drop an `ask` result that lands after `ended`; fix the Q4 example. S3/S4: mic
max-duration timer.
**Why:** Rob's go on #85 (Lead revises, Tester re-reviews; Q2 and Q6 decided).
### 2026-11-24: User directive — keep Squad at v1.1.0
**By:** Rob McKenna (via Copilot)
**What:** Keep this repo at Squad v1.1.0. Do not run `squad upgrade` or adopt the v2.0.0 Squad files now. To refresh the team list after roster changes, copy only the regenerated `SQUAD:TEAM-CAPABILITIES` block into the v1.1.0 `squad.agent.md` (as in PR #88).
**Why:** User request. The v2.0.0 upgrade added an npx fallback, release workflows and other changes that conflict with the project's rules.

### 2026-11-24: M6 S3 live REST and WebSocket transport (Backend)

**By:** Backend (requested by Rob McKenna) · **Refs:** #61 (closed by S3), #60, #7, S0 #75, S2 #85

**What (transport choices inside the frozen S0 contract; no contract shape changed):**
- **Threading (Q5).** Each live session has a `LiveHandle` with two executors: `input` (one worker: the
  scripted runner and, in S4, mic input, so input stays ordered) and `control` (two workers: start, stop,
  select, ack, turn, reminders, attach, heartbeat). No `LiveSession` call runs on the event loop. Subscribers
  only filter and `call_soon_threadsafe` into a per-socket `asyncio.Queue(256)`; a full queue closes the socket
  1013 `rate_limited`, and that user is held off for `RECONNECT_MIN_S` like any guard close.
- **Role filter (#61).** Two layers: `LiveSession` already projects per stream; `Connection.on_frame` drops
  anything not addressed to its stream and, on `exec`, anything outside the four allowed types. An IR or Admin
  principal on `?role=exec` gets the same filtered stream as the iPad.
- **Cap refusals.** `LIVE_MAX_VIEWERS` (with `LIVE_IR_RESERVED_VIEWERS` held back for `role=ir`) and
  `LIVE_MAX_SOCKETS_PER_USER` refuse with 1013 through the new `ws_guard.refuse`, which also records the
  refusal so the same (endpoint, session, user) key is held off for `RECONNECT_MIN_S` (stops reconnect storms).
- **Viewers merging.** The first change after a quiet window is sent at once; later ones are merged at the end of
  `LIVE_VIEWERS_COALESCE_MS`. Sends are serialised and re-read the list at send time, so an older list can never
  overwrite a newer one. A socket's own connect counts as a change (the §7 example, which omits one for C-1, is
  illustrative).
- **Cleanup on cancel.** Socket teardown unregisters the viewer and unsubscribes without awaiting (a
  cancelled handler cannot await). The `Connection` is also marked closed so a late subscription is inert.
- **Acting role** for a principal holding several roles: IR, then Admin, then Executive.
- **Create.** Returns 201. With `source: script`, a missing `script_id` defaults to the first script in
  `data/live_simulation_script.json`. An unknown `script_id`, or a `script_id` sent with `source: microphone`,
  is a 422 validation error.
- **`exec_link`** is `/static/live-exec.html#session={id}`. The fragment keeps the session ID out of the page
  request and its Referer; the WS and REST paths still carry it, which is acceptable because the ID is not a
  credential (Rob, #90). S5 owns the page.
- **`GET /audit`** returns `{"rows": [...], "audit_write_failures": n}`. Rows omit `actor_oid`, which is still
  stored for retention and investigation.
- **Max duration** (`LIVE_MAX_SESSION_S`) is polled once a second in real time. It ends the session with
  reason `max_duration`, and mic sessions in S4 reuse it.
- **§7 Q4 example fix.** The `session.state` showing frame after a gate=`ir` confirm is now in the `ir-stream`
  and `exec-stream` examples. The later seqs and the snapshot seqs are renumbered.

**Open (for Lead / Rob):**
- `/select` has no 429 in the contract. A burst is serialised by the control executor, and each call is cheap
  (no model). Propose a 429 `rate_limited` row if Security wants an explicit cap.

### 2026-11-24: M6 S3 — Rob's decisions on #90 (contract)
**By:** Rob McKenna (via Copilot) · **Refs:** #90 (Lead review 6048036139 B3 and Q1–Q4; Security review
6047983687 Q1–Q4, N4), #85 S3 condition 3, #60
**What:**
- **429 on `/select` (Lead B3, Security Q1):** approved. `POST /api/live/sessions/{id}/select` returns
  429 `rate_limited`, limited per session and per user: one token bucket per (session, user OID), checked in the
  route after the 404 and 403 checks and before the control executor. New setting `LIVE_SELECT_MAX_PER_S`
  (default `5`, burst twice that). §7 error table, §8, `live.error.json`, `config.py` and `.env.example` updated.
  Closes Security S3 condition 3 for `/select` (`ack` is already capped by `LIVE_WS_MAX_FRAMES_PER_S`).
- **`GET /audit` shape (Q2):** approved as built: `{rows, audit_write_failures}`; rows never carry `actor_oid`
  (it stays in Postgres for Admin investigation). Recorded in the §7 route row.
- **`exec_link` (Q3):** keep the fragment form `/static/live-exec.html#session={id}`. The comment is corrected:
  the fragment keeps the session ID out of the page request (and its Referer) only; the WS and REST paths still
  carry it in their URLs, which is acceptable because the session ID is not a credential (every connect checks
  Entra sign-in and the role server side).
- **Self-connect `viewers.updated` (Q4):** keep the behaviour (every connect, the socket's own included, is a
  change). One note under the §7 `ir-stream` example says C-1's own event is left out; the example is not
  renumbered.
**Why:** Rob's 2026-11-24 answers to Backend's open questions on #90, following Lead's and Security's
recommendations. The 429 row and the `/audit` wrapper change the frozen §7 contract, so they needed Rob's OK;
the other two keep the contract and fix wording only. Implemented by Retrieval as revision author under the
reviewer lockout (Backend locked out), together with Lead B1 (no session call on the loop at socket teardown)
and B2 (Executive non-confirm rejected in the `/select` route).

### 2026-11-24: #78 gpt-live-transcribe comparison deployment (applied)

**By:** Infra (requested by Rob McKenna)

#### Decision (proposed, not applied)
- New, additive names (no §9 name renamed): variable `realtime_transcribe_alt_model`
  (default `{ gpt-live-transcribe, 2026-07-28, GlobalStandard, 1 }`, `null` = not deployed), resource
  `azurerm_cognitive_deployment.realtime_transcribe_alt` (count, last in the sequential `depends_on` chain after
  `gpt_live`), app setting `REALTIME_TRANSCRIBE_DEPLOYMENT_ALT` (empty when null), output
  `realtime_transcribe_alt_deployment`. Added to §8, §9.2, §9.3, §9.4 and `infra/README.md`; preflight warns (not
  fails) when the region lacks the model.
- Version `2026-07-28`: the Foundry account's model list (`az cognitiveservices account list-models`) and the Learn
  region table list `2026-07-28`; the Learn realtime how-to pages say `2026-07-29`. The account catalogue wins.
- Quota: `OpenAI.GlobalStandard.gpt-live-transcribe` in westus3 is 0 used of 10; capacity 1 fits.
- Branch is based on `squad/m6-infra` (#77, fast-forward), so the plan keeps the live
  `--ws-max-size 1048576 --ws-per-message-deflate false` command line.
- No app code reads `REALTIME_TRANSCRIBE_DEPLOYMENT_ALT` yet (the comparison comes after S4).

#### Plan
`1 to add, 1 to change, 0 to destroy`. The add is the deployment; the change is the web app in place, only
`app_settings` (+`REALTIME_TRANSCRIBE_DEPLOYMENT_ALT`). The saved plan used `-refresh=false` because PostgreSQL was
Stopped (nightly governance) and refreshing its Entra admin fails. A refreshed plan run just before computed the same
diff. Before apply: start PostgreSQL and re-plan with refresh.

#### Applied (Rob approved a80=replan_apply and docs80, 2026-11-24)
- PostgreSQL was started and the plan was re-run with refresh: `1 to add, 1 to change, 0 to destroy`. The only web app
  diff was `app_settings` +`REALTIME_TRANSCRIBE_DEPLOYMENT_ALT`, and the command line was unchanged.
- `Apply complete! Resources: 1 added, 1 changed, 0 destroyed.` The deployment `gpt-live-transcribe` is Succeeded and
  the app setting is present. The site restarted (startup probe passed); `/healthz` returns 401 through Easy Auth.
- The state was copied back to the main checkout (the earlier state is kept as `terraform.tfstate.pre-m78.backup`).
  PostgreSQL was left running for the #76 eval.

### 2026-11-24: M6 S4 live microphone input (Backend)
**By:** Backend · **Refs:** #7 · S4-1 approved by Rob (2026-11-24); revised by Lead for PR #97 (B1–B3)

**S4-1. Audio frame format (approved by Rob, 2026-11-24; frozen in §7 and `tests/contracts/live_allowlist.json`
`connections.audio.frame`, PR #97 B3).** `WS /ws/live/{id}/audio` takes binary
messages only, each raw PCM16 little endian, mono, 24 kHz (Learn: the realtime transcription input format), not
empty, even length. No header, no JSON. The browser should send about 100 ms per frame (4,800 bytes), which is
Learn's recommended chunk size. A text, empty or odd-length frame closes the socket 1008 `session_unavailable`.
Size and rate caps: `LIVE_AUDIO_MAX_FRAME_BYTES` (65536) and `LIVE_AUDIO_MAX_FRAMES_PER_S` (50), passed to the
guard, which keeps the lower of these and the shared `WS_*` values. Over the caps: 1009 `too_big` / 1013 `rate_limited`.

**S4-2. One audio socket per session.** IR/Admin only (other roles, bad Origin, unknown/ended/script sessions: 1008), microphone sessions only, not a
viewer (no viewer cap, not in `viewers.updated`). A second socket from any user is refused 1008. Only the same
user reconnecting right after a guard close gets 1013 (`ws_guard.hold_off(busy=…)`). Audio before `start` and
after the end is dropped. The audio socket closes 1000 `session_ended` when the session ends.

**S4-3. Commits are the app's (no server VAD).** gpt-realtime-whisper needs `turn_detection: null`, so
`SilenceCommitter` commits when there has been speech and then at least `LIVE_MIC_COMMIT_SILENCE_MS` (700) of
silence, or after `LIVE_MIC_FORCE_COMMIT_MS` (3000) of audio without a commit. Silence-only audio is
`input_audio_buffer.clear`ed, never committed (an empty commit is an upstream error). Durations come from the
sample count, not arrival times. Speech is a frame at RMS ≥ 500 (int16, about −36 dBFS). This value is tuned
for a close microphone and is an S6 tuning item.

**S4-4. Input state (`session.state.data.input`).** A microphone session starts `unavailable` (PR #97 B2; a script
session is always `ok`); `ok` after a successful upstream open, `reconnecting` when a
drop is seen, `unavailable` after a failed reconnect cycle and whenever the audio socket closes. The state is set
on the input executor, so it stays in order with transcripts.

**S4-5. Reconnect.** Any upstream close, clean or not, reconnects; a clean close includes the 60-minute session
expiry. The upstream is reopened in cycles. Each cycle is the shared `aretry_call` (timeout, 2 retries with
jitter, span), with backoff between cycles in [d, 2d): d starts at 1 s and doubles up to 30 s. The backoff resets
only after a healthy upstream: one that answered a commit sent on that same upstream (an
`input_audio_buffer.committed` that pops one of its pending commits, or a `…completed` for an item it committed;
unsolicited transcription events and `session.created`/`session.updated` do not count) or stayed open
`RECONNECT_HEALTHY_S` (10 s). Even after a healthy upstream, every reconnect waits a jittered floor in
[`RECONNECT_FLOOR_S`, 2 × `RECONNECT_FLOOR_S`) = [0.25 s, 0.5 s), so a reset can never give a zero-wait loop; only
the very first connect has no wait. An upstream that accepts and closes at once, with or without unsolicited
events first, waits longer each time instead of reconnecting in a tight loop (PR #97 B1, Security reviews
6050856688 and 6051280050). It never gives up
while the audio socket is open. Audio is dropped while the upstream is down, and the buffer of a dropped session
is lost. The first connect is the same loop, so the socket opens even when transcription is down (input
`unavailable`). Planned renewal before 60 minutes stays #79.

**S4-6. Diarization (D6).** `Diarizer` interface; `NullDiarizer` (`unknown`, IR's speaker buttons decide) is used
everywhere except mock mode with `SPEECH_DIARIZATION_ENABLED`, where `ScriptDiarizer` returns the mock line's
speaker. No Azure diarization in S4.

**S4-7. Mock transcription.** `MOCK_AZURE=true` uses the same committer, and each commit transcribes as the next
SIM-A line (one partial, then the final). It is deterministic for any audio with pauses.

**S4-8. `asr_final_ms`** = the time of the `…transcription.completed` event minus the arrival of the last speech
frame before the commit. It is a `latency.sample` with null `question_id` / `part` / `display_id`. Segment IDs are
`S-1`, `S-2`, … for the whole session, including across audio reconnects. `t_start` / `t_end` are speech
arrival times as session offsets.

**Token scope (approved by Rob, 2026-11-24).** Transcription reuses `VOICE_TOKEN_SCOPE` (Cognitive Services),
although Learn's samples request `https://ai.azure.com/.default`. The M6 deploy smoke test must check that a
transcription session opens with this scope on the live resource (no Azure calls in S4).

**Open:** (b) Whether gpt-realtime-whisper emits `…transcription.delta` on Azure: partials appear only
if it does, and finals work either way. (c) The RMS threshold, under S6.

### 2026-11-24: M6 S5 live IR console and Executive view (Frontend)
**By:** Frontend · **Branch:** `squad/m6-live-ui` · **Refs:** #7, closes #71

1. **Shared tap-to-show labels (#71).** `app/static/js/ui.js` `disclosure(label, explanation)` is the one pattern
   for any explanatory label: a `<button aria-expanded aria-controls>` toggling a hidden text node, built with
   `el()`/`textContent`. No hover-only `title`. `guardSwapLabel()` and `lowRetrievalLabel()` are used by Ask and the
   live console; new labels reuse `disclosure()`. Styles in `css/disclosure.css` (never an error colour).
2. **Executive view renders an allow-list, not a deny-list.** `live-exec.js` reads only `answer_bullets`, `pages`
   and `regions` of `GET /api/blocks/{id}` under a fixed "Approved answer" heading (no topic, question, speaker or
   confidence), and always requests `?variant=redacted`, so IR previewing the iPad link sees exactly what the
   Executive sees. It sends only `{"type":"ack","display_id":n}` and only a blind `confirm` with `block_id: null`.
   `tests/test_live_static.py` pins this.
3. **Client stream rules live in `js/live-common.js` `LiveSocket`:** backoff in [d, 2d) from 1 s doubling to 30 s,
   reset after 30 s open; 1000 = ended, 1008 = stop; a seq gap (or heartbeat ahead of the last event) closes with
   client code 4000 and reconnects so the snapshot redraws. Snapshot end = first new seq, a heartbeat or 1.5 s.
4. **Console file name is `live-ir.html`** (as the lab already said); joining is by `#session={id}` in the URL
   (D10), the same shape as the S3 `exec_link`. Home links the console for IR/Admin only.
5. **429 `rate_limited`:** the console disables part actions with backoff 1 s doubling to 8 s; the iPad Confirm
   backs off from 1 s to 8 s. No automatic retry of the action.
6. **Microphone source deferred to S4.** The console creates scripted sessions only (SIM-A/SIM-B hardcoded; there
   is no script-list API). S4 adds the mic option and audio capture.
7. **Live re-render keeps focus.** A frame redraws only the affected question card and restores keyboard focus and
   any opened explanation by `data-key`.

Copy for Rai review: "Podium proposal", "No approved answer — IR alerted", the guard-swap label/explanation,
"Weak retrieval match · check before confirming" (Rai's #76 F3 wording), iPad banner text and error messages.

### 2026-11-24: PR #95 revision by Tester (Frontend locked out)
**By:** Tester (requested by Rob McKenna)
**What:**
- Lead's B1 fix: the transcript auto-scrolls only its own list and only when it was already at the bottom. It never moves the page.
- Rob runs B2 (the iPad 1024×768 / 768×1024 checklist and screenshots) himself. No Playwright.
- The Executive link path lives in one place, `EXEC_LINK_PREFIX` in `live-common.js`. A test pins it to the server's `_urls()["exec_link"]`, because only POST `/api/live/sessions` returns the link.
- Loading a block on the iPad retries at most twice (2 s, 4 s, with jitter; guardrail 19), then shows "Ask IR to show it again."
- At 1100 px or narrower, reminders sit in the left column under the transcript.
- Rai F1–F4 and F6–F8 are applied. For F5, only the live region was added; Rob declined the "previous answer" line, so the iPad text stays as it was.
**Why:** Reviewer Rejection Protocol on #95; Rob's decisions on 2026-11-24. No back-end or contract changes.

### 2026-11-24: M6 S6 live acceptance suite and latency harness (Tester)
**By:** Tester · **Branch:** `squad/m6-live-eval` · **Refs:** #62, #7

1. **Harness location and CLI.** `app/eval/live.py` + `app/eval/__main__.py`, run as
   `python -m app.eval --suite live --retriever search|pgvector|both --runs N --scripts SIM-A,SIM-B --speed 1
   --clock real|virtual --out PATH` (SQUAD_BOOTSTRAP.md §3.8). It lives in `app/` (not `scripts/`) so the
   packaged zip carries it and it can run inside the App Service container, where the private data plane is
   reachable. Other suites (retrieval, grading, A/B) stay M7. Reports go to `eval-results/` (git-ignored) as
   JSON + Markdown; block, question and stage data only, never transcript text, session or object IDs.
2. **D2 gate metric.** Per question: `question_end_ms` (end-detection silence wait) + `candidates_emit_ms` of
   part 1, from `latency.sample`. Valid only when MOCK_AZURE=false, wall clock, speed 1, `search` retriever ran,
   and n ≥ 100; otherwise `passed` is null and the report lists the reasons. Pass = p95 ≤ 2500 ms.
   **Superseded (2026-11-26, Rob):** the sample is now part 0's `candidates_emit_ms` alone (from the question
   close), and the gate is split by published part count (single-part ≤ 2500 ms with n ≥ 100, multi-part
   ≤ 3500 ms). See "M6 latency gate split" below. Item 7's `--runs 7` becomes `--runs 8`.
   One run of SIM-A + SIM-B = 17 questions, so the default 6 runs give 102 samples (~6 min wall time per
   retriever at ×1).
3. **Percentile method.** Nearest rank (smallest value with ≥ p% of samples at or below it); no interpolation.
4. **Matching (revised by Retrieval after Lead B1 on PR #96).** README behaviour rows and the acceptance
   verdict match the exact `expected_id` only (the README names exact IDs). The §3.8 sub-question metric is
   reported twice: `sub_questions_matched_strict` (expected_id only) and `sub_questions_matched` (expected_id
   or an `acceptable_ids` entry, the README's "incl. acceptable parent"). `ABSTAIN` means abstained with no
   match in both.
5. **Mock misses are strict xfails, not fixes.** In mock mode (lexical BM25) three README parts abstain:
   Taylor Brooks part 1 → FQ-003, Avery Chen nested → FQ-001-P2, Jamie Rivera part 2 → FQ-019 (#66).
   The Azure replay is the authority; when one starts matching, its xfail fails and must be removed.
6. **Data fix (Rob's #7 Q2).** SIM-A seq 24 (`Q8`) `follow_up_of` is `Q7`, not `Q6`, in
   `data/live_simulation_script.json` and `scripts/generate_synthetic_data.py`; the S2 special case is gone.
7. **Azure run (not done; needs a deployment and Rob's go-ahead).** In the app container shell
   (`az webapp exec -g <rg> -n <app>`, or the portal's browser SSH; `az webapp ssh` is legacy), from the app
   directory: `python -m app.eval --suite live --retriever both --runs 7 --clock real --speed 1`.
   Use `--runs 7` (119 samples): with 6 runs (102) two missing part-1 samples make the gate NOT VALID.
   The run writes `live_session`/`live_event`/`selection_audit`/`match_log` (`mode='live'`) rows with
   `created_by_oid=eval-live-harness` to the demo database; retention purges them (#59/#53).
   Open question: whether the SSH shell sees the app settings and the managed identity endpoint
   (IDENTITY_ENDPOINT/IDENTITY_HEADER); if not, export them from `/proc/1/environ` first or run from a
   deployment slot / jump host inside the VNet.

### 2026-11-24: Playwright MCP approved for UI checks
**By:** Rob McKenna (via Copilot)
**What:** The `playwright` MCP server is approved for UI checks in this project: viewport checks, screenshots and checklist runs against the local mock server. It is developer tooling only, so there is no npm in the app (guardrail 11) and no real data. my-github-copilot-mcp and microsoft.docs.mcp still need approval. VoiceOver and real-device checks remain manual.
**Why:** So Rob doesn't have to run manual UI checklists such as #95's himself.
**Addendum (same date):** If the Playwright MCP can't launch a browser, a fallback is accepted: a Python script driving the installed Chrome headless over CDP. No npm and no Python `playwright` package. Used for the #95 checks. Approved by Rob.

### 2026-11-25: VoiceOver check deferred
**By:** Rob McKenna (via Copilot) · **Refs:** #95, #99
**What:** The manual VoiceOver check of the #95 Executive banner (Rai F5) is deferred to a later state and tracked in an issue. It does not block merging #95.
**Why:** Rob's call; the live-region markup is already verified automatically.

### 2026-11-25: M6 live early start (J) + session warm-up (Backend)
**Source:** inbox note `backend-m6-early-start.md` (merged by Scribe); the note has no date; dated by Rob's J/warm-up approval (2026-11-25).
**By:** Backend · **Requested by:** Rob McKenna · **Branch:** `squad/m6-live-early-start` → `squad/m6-live`

#### Decision
1. **J, early start.**
   - `LiveSession` starts `retrieve` (split + pick) on a background thread when an analyst final makes the pending speech a question. That is during the ~700 ms end-of-question wait.
   - Events (split/part) are queued and nothing is published.
   - At close, `answer_due` reuses the early run only if its key matches. The key is pending text, speaker, follow_up_of, context and retriever, and the run must not have been discarded. Otherwise it calls `retrieve` on the full text as before.
   - Any later analyst final, `input_finished`, the session ending, or non-question speech discards the early run.
   - A discarded run stops at its next callback. An in-flight HTTP call can't be interrupted, so at most one extra model call is wasted.
2. **match_log stays one row per answered question.**
   - `core.deferred_match_log` (a ContextVar sink) holds the speculative rows.
   - The rows are written only when the run is adopted at close. Discarded runs write nothing.
   - The `retrieve` signature is unchanged.
3. **candidates_emit_ms is measured from the question close.** Rob acknowledged this, and it clarifies §3.7. It is not a §7/§8/§10 contract change.
4. **Warm-up (`app/live/warmup.py`).**
   - At live start (api and eval harness), one `ping()` each goes to the embedder, the selected retriever and the picker. The chat ping is `ping_chat`.
   - The pings run in parallel under `LIVE_BUDGET`, inside the span `live.warm_up`, on the shared keep-alive clients from #106.
   - Start waits at most `WARM_UP_WAIT_S = 1.0` s. Failures are logged by adapter name and error type only.
   - There are no DB writes and no answer text. Adapters without `ping` are skipped.
   - New pings: `AzureSearchRetriever.ping()` (`SearchClient.get_document_count`, Learn) and `PgVectorRetriever.ping()` (`db.ping()`).
5. Guardrails 1–3 are unchanged: approved text by ID, abstain below 0.70, a human confirms before anything is shown.

#### Evidence
- `tests/test_live_early_start.py` (10 tests) and `tests/test_live_warmup.py` (7 tests), written first.
- Full mock suite: 1301 passed, 6 xfailed.
- Mock live eval (virtual clock, search, 6 runs), base → J:
  - candidates_emit_ms p50/p95 went from 5/9 ms to 1/1 ms.
  - question_end_to_first_candidate_ms p95 went from 706 to 701 ms.
  - Behaviours are identical. The two multi-part/follow-up failures also happen on base, because the mock picker does not split.
  - Real gains need the Azure rerun.

#### Adjacent (not fixed)
- Mic mode can start one early run per analyst final, which means more Azure split/pick calls per question. Consider debouncing if cost or throttling shows up.
- `search.ping` is not in the `LIVE_BUDGET` prefixes, so it uses the default timeout. It runs in the background, so start is still bounded at 1 s.
- `ping_chat` uses up to 256 completion tokens per session start.
- The mock live eval shows SIM-A S-8/S-11 part 1 = None on base too (the mock picker does not split).

### 2026-11-25: M6 step 6 token probe (deployed web app): PASS (Backend)
**Source:** inbox note `backend-m6-token-probe.md` (merged by Scribe); resource name and container paths removed.
**Date:** 2026-11-25 · **Requested by:** Rob McKenna · **Subscription:** bcf6ee84-… (confirmed with `az account show`) · **App:** the demo web app

**Method:** `az webapp create-remote-connection` (local tunnel to the container's SSH, auto port, since a fixed port 50222 was blocked locally with WinError 10013) + paramiko from the az CLI's bundled Python. Two scripts were uploaded to a temporary folder in the container by SFTP, run, then deleted (`CLEANED` confirmed). The SSH shell lacked the managed-identity env (`IDENTITY_ENDPOINT` absent), so the launcher copied the uvicorn process's env, cwd and interpreter into a child process without printing any of them. Nothing was written to Azure resources, the DB or settings.

**Probe:** `get_settings()` + `credential().get_token(settings.voice_token_scope)` → token OK (1.38 s, not printed). URL from `RealtimeTranscriber._url()` = `wss://…/openai/v1/realtime?intent=transcription`. The `session.update` from `RealtimeTranscriber._open_message()` was sent as is: model == `realtime_transcribe_deployment`, `turn_detection: null`, format `audio/pcm` at 24 kHz. Connection used `default_connect` with a Bearer header.

**Result (gate):** `session.created`, `session.updated` arrived within 10 s. No error events. MOCK_AZURE=False.

**F7 hint (not a gate):** after 1 s of silent PCM16 24 kHz + `input_audio_buffer.commit`: `input_audio_buffer.committed`, `conversation.item.added`, `conversation.item.done`, `conversation.item.input_audio_transcription.completed`. No `…delta` for silence. The completed transcript text was not inspected or logged.

**Build:** `app/static/js/mic-capture.js` present; `app/static/live-ir.html` contains "is not recorded" (52f98d9 / PR #101).

### 2026-11-25: M6 Azure eval failure — fix plan approved
**Source:** inbox note `coordinator-m6-eval-fix-plan.md` (merged by Scribe).
**By:** Rob McKenna (via Squad coordinator)
**What:** After the Azure live eval failed (search p95 6941 ms vs 2500 ms gate; SIM-A rows S-11/S-6/S-19), Rob approved Retrieval's diagnosis plan (`m6-eval-diagnosis.md`):
- Read-only pull of the eval logs from Azure.
- S-11: change the child-over-parent guard so a parent answered earlier in the same question counts as context (no label change).
- A/B `reasoning_effort` (low/none) for split and pick as a new §8 setting; Rai reviews pick-quality impact.
- Model, region or tier changes are NOT on the table.
- S-19 part 2: expectation becomes "matched (FQ-019) or abstain".
- Search failure mid-call: abstain only (no pgvector fallback).
- Retrieval implements tests-first as PRs into `squad/m6-live`; Lead + Security review each PR; Azure re-run afterwards. End-of-question wait or gate-start changes only come back to Rob if the gate still fails.
**Why:** M6 does not merge to `main` until the latency gate passes.
- Follow-up (same day): S-6 root cause is a pgvector guard chain (Q1 family-margin abstain at gap 0.010 < FAMILY_MARGIN_PGVECTOR 0.02, then Guard 1 swap without context). Rob chose to **revisit `FAMILY_MARGIN_PGVECTOR`** (threshold change, approved for analysis; the final value comes back to Rob). Rob approved rewording the S-19 row in `data/README.md` to "FQ-019 or abstain".

### 2026-11-25: Rob's decisions after the reasoning_effort A/B
**Source:** inbox note `coordinator-m6-eval-fix-plan.md` (merged by Scribe); recorded 2026-11-25 17:05 (-05:00).
**By:** Rob McKenna (via Squad coordinator)
- Approved FAMILY_MARGIN_PGVECTOR = 0.005 (PR #107), gated on the Azure re-run (static + live); revert to 0.02 on any confident wrong answer.
- reasoning_effort: 'none' rejected (4 confident wrong picks, dropped split parts). Split stays at the deployment default.
- Approved a new §8 setting PICK_REASONING_EFFORT=low (pick only). Rai reviews the changed picks; checked over 7 runs in the Azure re-run.
- Latency gate: run the Azure re-run first, then decide on the end-of-question wait or where the gate's timer starts (§7/§8).

### 2026-11-25: Rob's decisions after the Azure re-run (7f6189c)
**Source:** inbox note `coordinator-m6-eval-fix-plan.md` (merged by Scribe); recorded 2026-11-25 20:54 (-05:00).
**By:** Rob McKenna (via Squad coordinator)
- Re-run: search p95 3963 ms (gate 2500 still FAILS); strict 132/140 search, 108/140 pgvector; no confident wrong in live.
- Keep FAMILY_MARGIN_PGVECTOR = 0.005 (E-095 right 7/7; E-116 acceptable or abstained).
- PICK_REASONING_EFFORT: Rai's condition (a) failed (E-101 confident wrong on search, static runs 3 and 6). Revert to empty now through a PR and Terraform, and run a 7-run unset vs low check on E-101 and E-114 to find whether 'low' caused it.
- Retrieval analyses a search-retriever family-margin guard (offline replay, propose a value; Rob approves the value).
- Latency gate: Lead proposes §7/§8 options (timer start, end-of-question wait, showing candidates before the pick) with predicted p95. Rob decides.

### 2026-11-25: Rob's latency-gate plan (session file `m6-latency-gate-options.md`)
**Source:** inbox note `coordinator-m6-eval-fix-plan.md` (merged by Scribe); recorded 2026-11-25 21:06 (-05:00).
**By:** Rob McKenna (via Squad coordinator)
- Approved J: start split and pick at the analyst's last transcript line, so the work runs during the end-of-question wait; nothing is shown before the question closes. candidates_emit_ms is measured from the question close (clarification acknowledged; no §7/§8/§10 change).
- Approved D: speculative part-0 pick during the model split. Rai reviews it (the lead-in words are in the guessed text); the eval must show 0 confident-wrong answers. Fallback if D fails: J + whole-question pick + single-part gate, with multi-part questions on a separate ≤ 3.5 s budget.
- Approved warm-up at session start and a 'Searching…' state in the IR console.
- Predicted J + D p95 2258 ms (±150); to be confirmed by an Azure re-run.

### 2026-11-25: Search guard deferred
**Source:** inbox note `coordinator-m6-eval-fix-plan.md` (merged by Scribe); recorded 2026-11-25 21:42 (-05:00).
**By:** Rob McKenna (via Squad coordinator)
- Rob deferred the search trailing-family guard (proposed X = 0.15). E-101 is recorded as known picker variation (right 7/7 in the cause check both unset and low); revisit after J + D.
- Cause check: 'low' caused confident wrong answers on E-114 (4/7 wrong; unset abstained 7/7), so the revert in #109 stands.

### 2026-11-25: M6 S5b microphone source in the IR console (Frontend)
**Source:** inbox note `frontend-m6-s5b.md` (merged by Scribe).
**By:** Frontend · **Branch:** `squad/m6-live-mic-ui` → `squad/m6-live` · **Refs:** #7 (Rob approved slice "S5b")

1. **No server, contract or header change.** The console uses S4's `POST /api/live/sessions {source: "microphone"}`
   and `WS /ws/live/{id}/audio` as they are. The CSP already allows the capture worklet: AudioWorklet modules load
   under `script-src`, and `'self'` covers `/static/js/pcm-capture.js`; `connect-src 'self' wss://<host>` covers the
   audio socket and `Permissions-Policy: microphone=(self)` allows capture. Nothing was weakened.
2. **One capture path.** The M5 worklet (`js/pcm-capture.js`: linear resample to 24 kHz mono, PCM16, 2,400-sample
   ≈ 100 ms / 4,800-byte chunks) is reused as is. The main-thread setup (getUserMedia → AudioContext → worklet node)
   moved from `rehearsal.js` into `js/mic-capture.js` `openMic(onChunk)`, now used by Rehearsal and the console;
   Rehearsal's messages and behaviour are unchanged.
3. **`js/live-mic.js` `MicLink`** owns the audio socket: binary `ArrayBuffer` sends only (`binaryType =
   "arraybuffer"`, no text frames), only while the socket is open (no client buffering), each frame non-empty, even
   and ≤ 64 KiB, and at most 25 frames / 256 KiB per second (half the server caps, so a backlog after a stalled tab
   is dropped instead of tripping 1013).
4. **Close codes (§7):** 1000 → session ended, release the microphone; 1008 → stop with a plain message (another
   console has the audio socket, or the session ended); 1013 and drops → reconnect with the shared [d, 2d) backoff;
   1009 → a "this is a bug" message **and** reconnect with the backoff, because §7 says clients treat any 1009 as
   resumable (uvicorn may close 1009 with its own reason). The backoff was extracted from `LiveSocket` into
   `live-common.js` `Backoff` (same numbers) so both sockets share it.
5. **When the microphone opens.** Browsers start audio only from a user action, so **Start** asks for the
   microphone before `POST …/start` (a blocked microphone leaves the session `created`). After a reload, or in a
   second console, **Use microphone** takes it while the session runs. The audio socket opens while
   `session.state.status` is `running`; `stopped`/`ended`, **Stop**, **Turn microphone off**, leaving the session and
   `pagehide` close the socket and stop every track.
6. **UI:** a Source select (`script` / `microphone`, the contract enum) hides Script and Speed for the microphone;
   the session panel gets a Microphone group with a red **Microphone on** badge (text, not colour only), a polite
   live status line (blocked, not connected, live, reconnecting), the `session.state.input` value in words, and a
   toggle button with `aria-pressed`. The Executive view is unchanged.

Copy for Rai review: the `MIC_TEXT` / `INPUT_TEXT` strings in `live-ir.js` and the Source hint.

### 2026-11-25: M6 C0 "Searching…" state on the IR live console (PR H) (Frontend)
**Source:** inbox note `frontend-m6-searching.md` (merged by Scribe); superseded in part by the `question.closed` entry (the console now starts searching at `question.closed`).
- **Date:** 2026-11-25 · **By:** Frontend · **Requested by:** Rob McKenna (approved as option C0 of the M6
  latency plan, Lead `m6-latency-gate-options.md`)
- **Scope:** `app/static/live-ir.html`, `js/live-ir.js`, `css/live-ir.css`, `tests/test_live_static.py`,
  `HANDS_ON_LAB.md` Module 7. No backend, pipeline, §7 or Executive view change.

#### Decision

1. **Trigger: the existing `question.detected` (§7).** The server sends it once the split is known and before any
   retrieval, with every part `pending` (`session.py` `_detect`). A part is *searching* while it is `pending`,
   has no `candidates.updated` result, the session is `running` or `stopped`, and the `ir` socket is connected.
   It is derived on every render, not stored.
2. **It ends with** the part's `candidates.updated` (proposal or abstain; a failed lookup is published as an
   abstain), an IR action on the pending part (tracker status leaves `pending`), session `ended`, or any socket
   state other than open (drop, 1008, 1000).
3. **After a reconnect** it comes back only at `onSnapshotEnd`, when the snapshot's tracker and candidates have
   redrawn the parts, so finished parts never flash "searching".
4. **What IR sees:** the part heading reads *Part N · searching* and the part shows a spinner (`aria-hidden`,
   static under `prefers-reduced-motion`) and "Searching approved answers…". No answer text, candidates, block IDs,
   confidence or ranking (guardrail 2). A part with no proposal that is not searching reads "No Podium proposal
   yet." (replaces the old unconditional "Searching approved answers…" hint).
5. **Accessibility:** one visually hidden polite region `#search-status` (`role="status"`, `aria-atomic`). It says
   "Question N: searching approved answers." once per question, 800 ms after `question.detected` and only if the
   question is still searching then, so a fast proposal (and the `#status` "Waiting for the Executive…" line it
   brings) is never queued behind it. The region is emptied silently when the search ends. No focus moves.
6. **Executive view unchanged:** its "Waiting for an approved answer." is the idle text, not a per-question state.

#### Gap (needs Rob if wanted; §7 change, not done)

The blank window is not fully closed: `question.detected` is sent **after** the split, so the end-of-question
wait (~700 ms) plus a model split (up to ~1.5–1.9 s on Azure) still show nothing. Covering it needs a new IR-only
§7 event at question close, e.g. `question.closed {question_id, speaker_id, segment_ids}` (✓ IR, — Executive,
allow-list entry, contract schema, stored per D8), sent before the split.

#### Verification

- `tests/test_live_static.py`: 3 new static checks (trigger/end conditions, no answer text while searching,
  announce-once without focus) plus the lab strings.
- Headless Edge over CDP against the mock server (SIM-A ×2, `candidates.updated` held 2.5 s by a test-only
  in-page shim to mimic Azure retrieval): searching shown for single and multi-part questions, cleared on the
  proposal/abstain and on a forced socket drop, no flash after reconnect, one announcement per question, no
  focus change. Screenshots kept in the session files (not committed).

### 2026-11-25: M6 app settings set by Terraform; App Insights hidden-link tag ignored
**Source:** inbox note `infra-m6-app-settings.md` (merged by Scribe).
**By:** Infra (approved by Rob McKenna)
**What:**
- `infra/app.tf` now sets the 28 §8 settings the web app was running on code defaults: `VOICE_TOKEN_SCOPE`,
  `ATTEMPT_RETENTION_DAYS`, `REHEARSAL_MAX_SESSION_S`, `REHEARSAL_RESUME_GRACE_S`, the 14 `LIVE_*`, the 6 `WS_*`
  (`WS_MAX_FRAME_BYTES`, `WS_MAX_FRAMES_PER_S`, `WS_FRAME_BURST`, `WS_MAX_BYTES_PER_S`, `WS_HEARTBEAT_S`,
  `WS_ALLOWED_ORIGINS`), `LOW_RETRIEVAL_FLOOR_SEARCH`, `LOW_RETRIEVAL_FLOOR_PGVECTOR`, `COACHING_FIGURE_POLICY` and
  `CSP_REPORT_ONLY`. Values equal §8 and the `app/config.py` defaults, so app behaviour is unchanged.
- `WS_ALLOWED_ORIGINS = "https://${local.names.app}.azurewebsites.net"`, derived from the app name local (the web
  app's `default_hostname` cannot be referenced in its own `app_settings`: self-reference). The app already allows
  its own host through `WEBSITE_HOSTNAME`, so this only makes the allow-list explicit. It differs from the §8
  default `""` (Rob asked for the hostname-derived value).
- The web app has `lifecycle { ignore_changes = [tags["hidden-link: /app-insights-resource-id"]] }`, so the
  portal-added App Insights link tag is no longer planned for removal (map index notation:
  https://developer.hashicorp.com/terraform/language/meta-arguments/lifecycle#ignore_changes).
**Why:** §9.2 requires "all §8 env vars set"; the M6 pre-deploy check found these missing. The tag was the only drift.
**Plan (refreshed, Postgres Ready):** 0 to add, 1 to change (`azurerm_linux_web_app.main`, 28 app settings added,
tag kept), 0 to destroy. Saved outside the repo; not applied.
**Not changed:** names, SKUs, network posture, other resources, §9 variable/output names. Applying restarts the
web app (in-place app settings update) and needs Rob's approval of the saved plan.

### 2026-11-25: M6 deploy steps 4–5 — saved plan applied and code deployed (Infra)
**Source:** inbox note `infra-m6-apply-deploy.md` (merged by Scribe).
**By:** Infra (requested by Rob McKenna, approved) · **Ref:** `origin/squad/m6-live` 52f98d9

- `az account show` = demo subscription. I applied the saved plan `podium-m6-deploy.tfplan` from a worktree at 52f98d9. I did not re-plan. Result: `Apply complete! Resources: 0 added, 1 changed, 0 destroyed.` (only the `azurerm_linux_web_app.main` app settings changed).
- All 28 §8 settings that the plan adds are on the web app. I checked names only.
- State was copied back to `infra/terraform.tfstate` in the main checkout. The pre-apply state is kept as `terraform.tfstate.pre-m6-apply.backup`.
- `./scripts/package-app.sh` deployed and returned `RuntimeSuccessful` (1/1 instance). The startup probe passed and the site started at 15:48:03Z.
- Smoke test: `/healthz` and `/static/live-ir.html` both return 302 to the Entra sign-in page (not 404). The app does not expose a build version, so the deployed SHA can only be inferred from the packaged worktree (52f98d9). Oryx keeps the build as `output.tar.zst`, so Kudu VFS cannot compare individual files.

### 2026-11-25: M6 redeploy (PICK_REASONING_EFFORT) — saved plan applied, 7f6189c deployed (Infra)
**Source:** inbox note `infra-m6-redeploy.md` (merged by Scribe); subscription, object, app and tenant IDs shortened or removed.
**By:** Infra (requested by Rob McKenna, approved) · **Ref:** `squad/m6-live` 7f6189c (#103–#108; previously deployed 52f98d9)

- `az account show` = demo subscription `bcf6ee84-…`.
- `terraform init`, `fmt -check` (clean), `validate` (valid). Saved plan `infra/m6-redeploy.tfplan`:
  **0 to add, 1 to change, 0 to destroy**. The only change was `azurerm_linux_web_app.main`, updated in place, with
  `app_settings` gaining `+ PICK_REASONING_EFFORT = "low"` (66 unchanged). Nothing else changed: no names, SKUs,
  network or tags (hidden-link already ignored per #102).
- State was backed up first to `infra/terraform.tfstate.pre-m6-redeploy.backup` (local state), then the saved plan was applied.
  The app now has 67 settings, and `PICK_REASONING_EFFORT=low` was checked by name and value only.
  A read-only drift plan afterwards says "No changes".
- Postgres was already `Ready`, so no start was needed.
- `./scripts/package-app.sh` (Git Bash) ran from the main checkout. `app/`, `data/` and `requirements.txt` match 7f6189c (diff empty,
  no untracked files). Result: `RuntimeSuccessful`, 1/1 instance, site started in 66 s. The app exposes no build SHA, so 7f6189c is inferred
  from the packaged tree.
- Smoke test: browser-style GET `/` and `/healthz` both return **302 to login.microsoftonline.com** (Entra). A bare curl with no
  `Accept: text/html` gets 401, which is normal Easy Auth behaviour for non-browser clients and not a regression.
- Adjacent (not fixed): there's no build/version endpoint, so the deployed SHA can't be confirmed directly. Old `*.tfplan`
  files and state backups are piling up in `infra/`, and the human should tidy them.

### 2026-11-25: PR #109 apply: PICK_REASONING_EFFORT "low" → "" (Terraform only, no code deploy) (Infra)
**Source:** inbox note `infra-m6-redeploy.md` (merged by Scribe); subscription, object, app and tenant IDs shortened or removed.
- Approved by Rob McKenna. `az account show` = bcf6ee84-… (demo subscription).
- On squad/m6-live @ 8651391: `terraform init`, `fmt -check` (clean), `validate` (valid). State backed up to
  `infra/terraform.tfstate.pre-m6-109.backup` (hash verified).
- `terraform plan -out=m6-109.tfplan`: **0 to add, 1 to change, 0 to destroy**. Only `azurerm_linux_web_app.main`,
  only path `app_settings.PICK_REASONING_EFFORT` ("low" → ""), no unknowns. Applied the saved plan (48 s).
- Second plan: **No changes** (no repeating diff on the empty value, so removing the setting isn't needed).
- Azure check: `PICK_REASONING_EFFORT` is present with an empty value. The site is `Running`.
- Smoke test after the restart: browser-style GET `/` returns **302 to login.microsoftonline.com**.
- No package-app, no code deploy, no deletes. `infra/m6-109.tfplan` is kept next to the other plan files for the human to tidy.

### 2026-11-25: M6 eval follow-ups after #103/#104 reviews (Retrieval)
**Source:** inbox note `retrieval-m6-followups.md` (merged by Scribe).
**By:** Retrieval · **Branch:** `squad/m6-live-followups` · **Approved by:** Rob (S-19 reword)

- **S-19 wording (Rob approved):** `data/README.md` live noise row, `HANDS_ON_LAB.md` SIM-A table and the live
  harness label now read "FQ-019-P1, then FQ-019 or abstain (never another block)". Behaviour is unchanged.
- **IR action on a pending part (Security N1 on #104):** when IR overrides, clears or takes offline a part
  whose candidates have not arrived, the late `candidates.updated` is still sent, but the part keeps IR's
  status **and its empty proposal**, so the tracker matches the `selection_audit` row (which recorded
  `proposed = null`). Tests cover override, clear and offline (Lead N2).
- **No resend (Lead N1 / Security N2 on #104):** a part is marked published before it is published, so a
  failure after its `candidates.updated` never republishes it as abstained.
- **Lab text (Security N3 on #104):** the live section now says each part appears when its own lookup
  finishes and, if a lookup fails partway, the parts already shown stand and the rest abstain.
- **Test only (Lead N1 on #103):** a sibling child answered earlier (FQ-003-P2) does not count as the parent;
  FQ-003-P1 still swaps to FQ-003. Passes on the merged code (locks existing behaviour).
- Decision-note wording: `answered` = proposed by Podium, not IR-confirmed (Security N1 / Lead N2 on #103);
  the #104 latency effect is labelled an estimate (Lead N3).
- No §7, §8, threshold or `data/` label change.

### 2026-11-25: Guard 1 counts a parent answered by an earlier part as context; S-19 part 2 may abstain (Retrieval)
**Source:** inbox note `retrieval-m6-guard-sibling.md` (merged by Scribe).
**By:** Retrieval (approved by Rob McKenna, M6 Azure eval fix plan) · **Branch:** `squad/m6-live-guard-sibling`

- **Guard 1:** a child (if-pressed) pick is no longer swapped to its parent when an **earlier part of the same
  question** was answered with that parent. This is treated like a follow-up asked in the parent's context.
  - Parts are still answered in order. Only earlier, non-abstained parts count, and only the exact parent.
    Another family, a sibling child or a later part doesn't count.
  - Single-part questions are unchanged (E-047 still answers FQ-019).
  - "Answered" means **proposed by Podium (≥ 0.70, not abstained), not IR-confirmed**. If IR later clears or
    overrides the earlier part, the later part keeps the child: it is approved collateral the picker chose at
    ≥ 0.70, and a human still confirms it. Do not reuse `answered` as "confirmed context" (Security N1, Lead N2
    on #103).
  - Thresholds, margins, the picker prompt and `data/` are unchanged.
- **Evidence:** Azure `match_log` for SIM-A S-11 part 2. The picker chose FQ-003-P1 at 0.99 in 14/14 rows, and
  Guard 1 swapped it to FQ-003 (search 0.870 vs 0.652; pgvector 0.992 vs 0.961). Part 1 is FQ-003.
- **S-19 part 2** ("is acuity stabilizing"): the live harness `noise_still_matched` row now holds when the part
  matches FQ-019 **or abstains**. Any other block still fails, and part 1 must still match FQ-019-P1.
  - The strict and lenient sub-question metrics are unchanged.
  - `data/README.md` now reads "FQ-019-P1, then FQ-019 or abstain (never another block)" (Rob approved the
    reword, follow-up PR).
- **Not changed:** SIM-A S-6 on pgvector. The log pull showed it's a guard chain: Q1's family-margin abstain
  leaves no follow-up context, then Guard 1 runs. Options are in `m6-eval-diagnosis.md` §5 and need Rob.

### 2026-11-25: Speculative part-0 pick during the model split (M6 latency option D, PR I)
**Source:** inbox note `retrieval-m6-spec-pick.md` (merged by Scribe).
**Superseded by:** "2026-11-26: Option D off — `LIVE_SPECULATIVE_PART0=false` (decided by Rob McKenna)". The `LIVE_SPECULATIVE_PART0` default `true` in this entry no longer applies; the default is `false`.
**By:** Retrieval (requested by Rob McKenna; plan "J + D + warm-up/Searching" approved by Rob)
**What:**
- In live mode only, when `_split` falls through to the chat model splitter, part 0 is answered on daemon
  threads in parallel with the split. There are at most two guesses of its text: the question body (from the
  first sentence ending in "?") and the body's first clause (up to the first `QUESTION_JOIN`). Each guess has
  any leading "And", "So,/Also,/Then," or "First,/Second,/Firstly,/Secondly,/Finally,/Lastly," removed (every
  marker but a bare "And" needs a following comma, so "So far this year, …" keeps "So"; Rai). A guess that
  hits an IR rule is not run.
- **Match rule (conservative; a deviation from Lead's D2, logged here before the PR).** A guess's answer is used
  only if the split's part 0 has *exactly the same words*: equal after lowercasing, keeping letters and digits
  only, and removing the leading words listed above. It must also take no IR rule and no topic carry
  (retrieval text = part text). Lead's D2 allowed a preamble ("Two on medical cost.") in the picker input. This
  rule does not: a preamble, a greeting the normaliser left in, or an addressed name ("Priya,") must be in both
  texts or the guess is discarded. The picker input on a used guess therefore differs from the real part only
  in case, punctuation, spacing and those leading words.
- Otherwise part 0 is answered on its own text as before. A discarded guess is never waited for and never
  published, and it writes no `match_log` row (its rows sit in a private sink). It does still emit its trace
  spans (embed, search, pick under `retrieval.speculative_part0`) and the DEBUG "pick rationale" line; neither
  contains internal-only text (spoken question text and redacted candidates only). To leave discarded picks out
  of trace analysis, filter on the part span's `podium.speculative=discarded`. A guess whose picker call
  failed (AzurePicker's `abstain(PICK_CALL_FAILED)` after a 429, timeout or error) counts as a failed guess,
  so part 0 reruns on the real text; a genuine model abstain is still the guess's answer. A guess whose
  thread cannot start is skipped (span event `speculative_part0_not_started`) and the question goes on as
  before (Lead, Security, Rai review). A used guess writes its one `match_log` row with
  the live timings (`split_ms` = the split; `total_ms` = split start to part 0 ready), into J's deferred sink
  when one is active. Nothing is published before close (J holds the events). Span
  `retrieval.speculative_part0` has `podium.speculative_guess` = clause|body; `podium.speculative` =
  used|discarded.
- **Call budget (#106):** it does not need to count speculative calls. `LIVE_BUDGET` is per attempt (timeouts,
  1 retry, retry-after cap), not a call count. Guesses inherit it through `contextvars.copy_context`, which a
  test pins. Worst-case latency is unchanged: a rejected guess is never awaited, and a used guess gives
  max(split, part 0) instead of their sum. The cost is up to 2 extra embed + search + pick per model-split
  question (28/119 live samples, about 24%). Chat TPM/429 pressure rises; the existing retry handles it.
  Recommend checking the chat deployment's TPM quota before the Azure rerun.
- New §8 switch `LIVE_SPECULATIVE_PART0` (default `true`; `.env.example`, `infra/app.tf`, §3.4 text). Settings
  name follows the `LIVE_*` pattern; a test pins the four places. No plan or apply.
**Evidence:**
- Mock: on 123 eval_set rows in live mode, D on vs off gives identical per-part decisions (0 rows differ). D
  adds 0 confident wrong answers; the 6 mock-picker baseline misses (E-032/049/059/094/095/101, all single
  part, where D never runs) are the same both ways. 15/15 guessed rows used the guess. Mock live eval (both
  retrievers, virtual clock): identical behaviours and metrics on vs off.
- Guess-match rate (proxy; the Azure re-run logs no split texts): 20/20 model-split utterances match their
  labelled part 0 (live S-11, S-16, S-19, S-22; eval E-004, 007, 013, 020, 021, 027, 070, 115–123). That is
  28/28 live model-split samples.
- Replay of `latency-info.json` (read-only): J alone 3260; **J + D 2258** (Lead's figure reproduced); S-22
  guesses all rejected 2782; +15% on every pick 2506; both 2956; only S-11 used 2963. **The pass depends on
  the real Azure spans matching.** The Azure rerun must read `podium.speculative`.
**Fallback (Rob):** J + whole-question pick + single-part gate, or `LIVE_SPECULATIVE_PART0=false`.
**Adjacent (not fixed):**
- Static E-101 search confident wrong (family_margin_search 0) and E-114 in the A/B method.
- The picker null/0.0 pattern.
- Split collapse on E-118/E-120/E-122.
- Mic-mode early-run cost (Backend, #111).
- The mock live eval's behaviours FAIL (S-11 part 1, S-8 part 1 abstain) predates D: same on the J baseline.
**Why:** Gate p95 needs ≈1463 ms cut. D removes the split from part 0's critical path when the guess is right
and costs nothing in latency when it is wrong. Rai reviews the lead-in cases (PR body).

### 2026-11-25: Live parts are published as soon as each is ready (M6 Azure eval, PR B) (Retrieval)
**Source:** inbox note `retrieval-m6-part-publish.md` (merged by Scribe); the note has no date; dated from the M6 Azure eval timeline.
**By:** Retrieval · **Date:** M6 Azure eval fix plan (Rob, `coordinator-m6-eval-fix-plan.md`) · **Stacks on:** #103

#### What
- `RetrievalCore.ask` takes two optional keyword callbacks: `on_split(texts)` once the parts are known (after
  the split, the whole-question IR rule and the topic carry; before any part is retrieved) and
  `on_part(i, part)` as each part is answered. Parts stay sequential (Guard 1 sibling context, #103). Without
  callbacks `ask` behaves exactly as before (Ask, Flash cards, Rehearsal, eval).
- `LiveSession.answer_due` publishes `question.detected` (parts `pending`) and the tracker from `on_split`,
  then `candidates.updated` + `candidates_emit_ms` for each part from `on_part`. Part 1's sample no longer
  includes part 2's retrieval; that is the D2 gate sample on multi-part questions.

#### §7 contract check (no change)
- Event types, payload shapes and order are unchanged: `question.detected` still precedes every
  `candidates.updated` of the question, parts in order; other events already interleave between parts in the
  §7 example frames. `pending` is an existing §7 part status ("pending, proposed and abstained parts keep it
  open").
- `candidates_emit_ms` keeps its meaning (question end → that part's `candidates.updated`).

#### Edge cases
- **Session ends before the split:** nothing is published (#85 S3, unchanged). **Ends between parts:** the
  question and the parts already published stand; retrieval stops (the callback raises) and nothing more is
  published after the final `session.state`.
- **Retrieval fails mid-call:** parts already published stand; the remaining parts are published abstained
  with their split text (Rob: abstain only). Only the error type is logged. A failure before the split is
  unchanged (one abstained part, the whole question).
- **IR acts on a pending part** (override/clear/offline, allowed by §7 on an open question): when that part's
  candidates arrive, `candidates.updated` is still sent and the proposal recorded, but IR's status and
  selection stand.

#### Expected effect (estimate, not measured)
Estimated to save one part's embed+search+pick (~1.3–2 s at Azure p50) on the gate sample of every multi-part
question; single-part questions are unchanged. Unverified until the next Azure live eval (not run here).

### 2026-11-25: FAMILY_MARGIN_PGVECTOR 0.02 → 0.005 (M6, PR E) (Retrieval)
**Source:** inbox note `retrieval-m6-pg-margin.md` (merged by Scribe); the note has no date; dated from the M6 Azure eval timeline.
- **Decision (Rob, approved):** the default `family_margin_pgvector` in `app/config.py` changes from 0.02 to
  0.005. `FAMILY_MARGIN_SEARCH` (0, off), `MIN_RETRIEVAL_SCORE` (0, off), the 0.70 threshold and abstain
  semantics are unchanged. It isn't set in Terraform or docs, so only the code default changes; nothing is applied.
- **Why:** SIM-A S-6 on pgvector was a guard chain. Q1's family gap (FQ-001 0.9357 vs FQ-013-P1 0.9262 = 0.0095)
  was below 0.02, so Q1 abstained; S-6 then had no context and Guard 1 swapped FQ-001-P1 → FQ-001. An offline
  replay of the pulled live `match_log` (pgvector, 140 parts, 7 runs) gives strict 101 → 115 and lenient
  122 → 129 with 0 wrong. A negative-gap pick (another family leads, SIM-B seq 10) still abstains.
- **Risk:** the historical Azure static eval showed one confident wrong at 0.01 and one at 0 (gaps not logged),
  so 0.005 isn't assumed safe. **Gate:** the approved Azure re-run (static + live) after the next PRs merge. If any
  confident wrong appears, revert to 0.02.
- **Tests:** `test_sim_a_q1_and_its_follow_up_s6_on_pgvector` pins Q1/S-6 with the logged scores at the new
  default and documents the old 0.02 chain. The per-retriever test now uses a gap below 0.005.
- Evidence: `m6-eval-diagnosis.md` §6 (session files), `diag-pull/margin.py`.

### 2026-11-25: PICK_REASONING_EFFORT=low on the candidate pick call (M6, PR F) (Retrieval)
**Source:** inbox note `retrieval-m6-pick-effort.md` (merged by Scribe); the note has no date; dated from the M6 Azure eval timeline; superseded by the PICK_REASONING_EFFORT revert entry.
- **Decision (Rob, approved):** new §8 setting `PICK_REASONING_EFFORT`, App Service and `.env.example` value
  `low`. It applies to the candidate **pick** call only. The splitter (and grader, coach, key points) never
  send `reasoning_effort`; they keep the deployment default.
- **Allowed values:** `low`, `medium`, `high`, or empty. Empty or unset in the app sends nothing (pre-PR
  behaviour). `none`, `minimal` and anything else fail at config load: in the M6 A/B `none` gave 4 confident
  wrong picks (guardrail 3).
- **Evidence (M6 A/B, 136 labelled parts, search candidates, deployed guards, 0.70):** unset 130 strict /
  134 lenient / 0 wrong; `low` 130 / 135 / 0 wrong; pick p50 1337 → 1203 ms, p95 1984 → 1848 ms.
  Five picks changed with `low` (E-004, E-059 raw child → parent, same final answer; E-017 FQ-016-P1 →
  FQ-016; E-035 FQ-004-P1 → abstain; E-116 abstain → FQ-003; SIM-A S-19 part 2 FQ-019 0.68 → 0.72). Single
  run, within run-to-run noise; Rai reviews the changed picks, and the 7-run Azure check rides with the
  approved static + live re-run.
- **Unchanged:** thresholds, margins, models, §7, the split call, prompts.
- **Not a D2 fix:** ~0.14 s against a p95 gap of several seconds.
- **Infra:** `PICK_REASONING_EFFORT = "low"` added to `infra/app.tf`; plan/apply at the next redeploy (Infra).

### 2026-11-25: PICK_REASONING_EFFORT back to empty; `low` suspended (M6) (Retrieval)
**Source:** inbox note `retrieval-m6-pick-effort-revert.md` (merged by Scribe); the note has no date; dated from the M6 Azure eval timeline.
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

### 2026-11-25: M6 step 8 — live suite on Azure: D2 gate FAIL, behaviours FAIL (Tester)
**Source:** inbox note `tester-m6-azure-eval.md` (merged by Scribe); log path removed.
**By:** Tester (approved by Rob McKenna) · **Build:** 52f98d9 · **Refs:** #62, #7

- Ran `python -m app.eval --suite live --retriever both --runs 7 --clock real --speed 1` (plus `--out` to the app's log share) in the app container via `az webapp exec --mode execute`. The exec'd process sees the
  app settings and managed-identity endpoint, so no `/proc/1/environ` export is needed (closes the S6 open question).
- Wall time ~82 min, not ~6 min per retriever: one SIM-A+SIM-B replay at ×1 is ~351 s. Runbook estimate should be fixed.
- **D2 gate (search, n=119, valid): p50 3512 ms, p95 6941 ms → FAIL** (target ≤ 2500). Split (p50 911 ms) + pick
  (p50 1359 ms) model calls run in sequence after a ~703 ms end-of-question wait; one search outlier at ~19.3 s.
- Behaviours: SIM-B all hold. SIM-A fails: S-11 part 2 returns parent FQ-003 not FQ-003-P1 (both retrievers, 7/7);
  S-19 part 2 abstains (search, 3/7); S-6 part 1 returns FQ-001 not FQ-001-P1 (pgvector, 7/7).
- Sub-questions strict/lenient: search 123/140 / 137/140; pgvector 94/140 / 122/140. Reminders 63/63, questions 119/119.
- Follow-up needed (Lead/Retrieval): latency plan for D2 (e.g. parallel or merged split/pick, smaller model) and the
  parent-vs-child picks. Full report: session file `m6-azure-eval.md`.

### 2026-11-25: PR #101 revision by Tester (Frontend locked out)
**Source:** inbox note `tester-pr101-revision.md` (merged by Scribe).
**By:** Tester (requested by Rob McKenna)
**What:**
- Lead B1 / Rai F1: the blocked/unavailable microphone message names the button that works in the current status: **Start** while the session is `created` (Start asks again), **Use microphone** once it is running. The toggle stays disabled before `running` (simpler than enabling it, and Start already asks for the microphone). Lab Module 7 matches; a static test pins strings, status mapping and the enabled buttons.
- Rai F2: the console (Microphone group and the Source hint) and the lab say audio is sent for transcription and not recorded, and the transcript text is saved with the session. Checked against `app/live/api.py` / `mic.py` (audio forwarded and dropped, never stored) and `session.py` (transcript events stored in `live_event`).
- Rai F3: hint "Let everyone on the call know it is being transcribed." and a lab step before Start.
- Lead N1: PR checklist corrected; a reload releases the audio socket (`pagehide` → 1000) and **Use microphone** opens a fresh one (1008 "refused" if the server still holds the old one). 1013 is only the resume after a guard close.
**Why:** Reviewer Rejection Protocol on #101. No back-end, §7, CSP or `data/` change; 1009 behaviour unchanged.

### 2026-11-26: M6 — recover from a closed DB pool without an app restart (Backend)
**Source:** inbox note `backend-m6-db-pool-recover.md` (merged by Scribe).
**Date:** 2026-11-26 · **Author:** Backend · **Approved by:** Rob McKenna · **Branch:** squad/m6-live-db-pool-recover

#### Context
The demo PostgreSQL server is stopped daily at about 05:05 UTC by governance automation. `ConnectionPool.open(wait=True)`
timed out, and psycopg_pool closes the pool when `wait()` times out (`PoolTimeout`). A closed pool cannot be re-opened.
`Database` kept the closed pool, so every later call raised `PoolClosed` until the app was restarted.

#### Decision
- `Database._get_pool()` builds a new pool if there is none, or the current one is closed or flagged stale. A double-checked
  `threading.Lock` means concurrent callers build only one pool. A pool is stored only after `open()` succeeds. If `open()`
  fails, the pool is closed and the error goes to the existing `call()` retries.
- `PoolClosed` raised from `pool.connection()` discards that pool by identity. The jittered retry or the next call then
  builds a new one.
- `reconnect_failed=` (psycopg_pool ≥ 3.1, pinned 3.3.3) flags the pool as stale. The callback runs on a pool worker
  thread, so it does not close the pool itself. The next caller replaces it.
- Unchanged: `connect_timeout=10`, a 30 s open wait (now `POOL_OPEN_TIMEOUT_S`), per-attempt pool/statement timeouts,
  ≤2 jittered retries, OTel spans, fresh Entra token per connection. Nothing new is logged.

#### Not in scope
question.closed work, §7/§8 changes, new packages, Azure changes.

### 2026-11-26: `question.closed` implemented (M6, follow-up to #113) (Backend)
**Source:** inbox note `backend-m6-question-closed.md` (merged by Scribe).
- **Date:** 2026-11-26 · **By:** Backend · **Requested by:** Rob McKenna
- **What:** `LiveSession.answer_due` emits `question.closed {question_id}` through `_emit`, under the session lock,
  right after the `question_id` is reserved and before the split (both the normal close and the option J
  early-start replay). No projection branch: no exec frame, `exec_seq` null in `live_event`. Not in either
  connect snapshot or the tracker. The envelope `ts` is the close time (zero of `candidates_emit_ms`).
- **Telemetry:** one span `live.question_closed` with `podium.question_id` and `podium.question_end_ms` only.
- **IR console (minimal, Frontend to review):** on `question.closed` the console adds "Question N · searching" with
  "Searching approved answers…", built from `question_id` only, until `question.detected` brings the parts.
  Hidden when the session ends or the socket drops; not listed in the tracker. No Executive change.
- **Harness:** no change (Tester owns it); the close time is the `question.closed` frame/row `ts`.

### 2026-11-26: Rob's decisions after the J+D Azure rerun (session file `m6-azure-rerun2.md`)
**Source:** inbox note `coordinator-m6-eval-fix-plan.md` (merged by Scribe).
**By:** Rob McKenna (via Copilot)
1. **D off:** `LIVE_SPECULATIVE_PART0` goes false (code default, `.env.example`, `infra/app.tf`). Reason: J+D search p95 was 3054 ms (fail), and E-116 pgvector gave a confident wrong answer only with D on. Before the Terraform apply, confirm the plan shows ONLY that app-setting change; if it also shows the App Service SKU (the governance automation resets it to B1 daily), stop and flag it.
2. **Deliberate gate change (fallback):** single-part questions p95 ≤ 2500 ms, multi-part p95 ≤ 3500 ms (§3.7). Record it as a deliberate gate change in decisions.md and in the eval report. Don't report it as a pass until there are ≥ 100 single-part samples (8-run Azure check).
3. **`question.closed` §7 event:** adopted, because question end to `question.detected` was 1.5–1.7 s at p95, above Lead's 500 ms rule. Timing only: it must not add or change any iPad text.
4. **E-116:** Retrieval investigates pgvector FQ-003 candidate recall and adds a regression test.
5. **Backend DB-pool fix:** a pool that fails to open is dropped, so the app recovers without a restart.
6. **Context:** The subscription-governance automation app (Azure Lighthouse) stops Postgres daily at about 05:05 UTC and resets the plan to B1 at about 05:40 UTC.

### 2026-11-26: Rob's follow-up decisions (gate definition, #114, E-116)
**Source:** inbox note `coordinator-m6-eval-fix-plan.md` (merged by Scribe).
**By:** Rob McKenna (via Copilot)
- **Gate timing:** Rob explicitly approved timing the gate from the question close, which excludes the ~700 ms end-of-speech wait. The eval report shows question-close p95/max (the gate) AND last-word p95/max (user-perceived, about 3.2 s single-part / 4.2 s multi-part). External materials quote last-word latency. An empty multi-part bucket is not valid. Report the max beside the p95. Multi-part is provisional while n < 30. The ~500 ms silence trial is follow-up #117. #113 edits are by a non-Lead, non-Tester agent; Tester re-reviews.
- **#114:** merged (1547b56). Before the Terraform apply, confirm the plan shows only the LIVE_SPECULATIVE_PART0 change; stop and flag if the App Service SKU appears.
- **E-116, option A:**
  - Add the topic words the splitter dropped to part 0's search, only when part 0 has no topic word of its own.
  - Put it behind a config flag, and record it in decisions.md as an R2b exception.
  - Tests first: #116's test becomes a required pass, and the R2b tests cover the no-topic and has-topic cases.
  - Lead reviews.
  - Azure rerun on search and pgvector; it passes only with no new wrong answers and no accuracy drop.
  - Option B (the splitter prompt keeps the topic phrase) is logged as a follow-up for Rai.

### 2026-11-26: Rob approvals
**Source:** inbox note `coordinator-m6-eval-fix-plan.md` (merged by Scribe); recorded 2026-11-26 15:10 (-05:00).
**By:** Rob McKenna (via Squad coordinator)
- Merged #113 (842e4ae), #115 (4ae6891), #116 (17aabc0) after rebase + full mock suite green.
- New §8 setting TOPIC_CARRY_PART0 approved, default true.
- Squad allowed to update data/README.md:64 gate line (one-off); Tester's #113 nits fixed in a follow-up PR.

### 2026-11-26: Rob decisions after Azure rerun 3
**Source:** inbox note `coordinator-m6-eval-fix-plan.md` (merged by Scribe); recorded 2026-11-26 20:51 (-05:00).
**By:** Rob McKenna (via Squad coordinator)
- **Latency gate ACCEPTED as the M6 gate pass:** single-part PASS (search, close p95 1620 ms, max 3430, n=109; last-word p95 2442); multi-part PASS PROVISIONAL (close p95 3059, max 3207, n=27; last-word p95 3761). Fold multi-part samples from the next rerun into the count; clear PROVISIONAL at n>=30, flag if p95 > 3500 ms. Always report question-close and last-word.
- **E-116 option 1:** keep TOPIC_CARRY_PART0 on. Retrieval fixes the parent/follow-up guard so it never swaps to a parent that entered the candidates only via the carry; normal guard behaviour unchanged. Tests first (SIM-A-19 part 0 -> FQ-019-P1 with carry on; keep E-116 test). Lead reviews; Tester grades a short Azure rerun on search + pgvector. Pass = 0 confident wrong, SIM-A-19 strict hit restored, no accuracy drop except demonstrated split variance (E-118/E-120/E-122 splits vs prior runs, none using the carry).
- **Fallback (option 2):** if that can't pass and finish before the 05:05 UTC Postgres stop, set TOPIC_CARRY_PART0=false via Terraform (plan must show only that setting); E-116 abstains; option B follow-up.

### 2026-11-26: Redeploy 9042d15 (LIVE_SPECULATIVE_PART0 off, TOPIC_CARRY_PART0 on) (Infra)
**Source:** inbox note `infra-m6-redeploy-9042d15.md` (merged by Scribe); subscription and resource IDs shortened.
- Approved by Rob McKenna. `az account show` = bcf6ee84-… (demo subscription). `git pull --ff-only` = already up to date; HEAD squad/m6-live @ 9042d15; app/, data/, requirements.txt clean.
- Before changes: Postgres **Ready** (no start needed); App Service plan SKU **B1**.
- State backed up to `infra/terraform.tfstate.pre-m6-9042d15.backup` (hash verified). `init`, `fmt -check` (clean), `validate` (valid).
- `plan -out=m6-9042d15.tfplan`: **0 to add, 1 to change, 0 to destroy**. Only `azurerm_linux_web_app.main`, in place; JSON diff shows only `app_settings`: `LIVE_SPECULATIVE_PART0` "true" → "false", `+ TOPIC_CARRY_PART0 = "true"`. No SKU, TLS, content-filter, name or network changes. Saved plan applied; second plan: **No changes**.
- `./scripts/package-app.sh` (Git Bash): **RuntimeSuccessful**, 1/1 instance; site Running.
- Smoke test: browser-style GET `/` and `/healthz` → **302 to login.microsoftonline.com** (non-browser curl gets 401, normal Easy Auth behaviour).
- App settings checked by name/value: `LIVE_SPECULATIVE_PART0=false`, `TOPIC_CARRY_PART0=true`, `PICK_REASONING_EFFORT=""`.
- After deploy: Postgres Ready, plan SKU B1. `infra/m6-9042d15.tfplan` kept next to the other plan files for the human to tidy.
- 2026-11-27 02:33 UTC, code-only redeploy of squad/m6-live @ 3586e07 (#120 guard fix), no Terraform, no app-setting changes: package-app.sh (Git Bash) **RuntimeSuccessful** 1/1; GET / and /healthz → 302 to Entra; LIVE_SPECULATIVE_PART0=false, TOPIC_CARRY_PART0=true, PICK_REASONING_EFFORT="" unchanged; Postgres Ready.

### 2026-11-26: Redeploy 9b7ee5c (#111 early start, #112 speculative part-0) + chat quota check (Infra)
**Source:** inbox note `infra-m6-redeploy.md` (merged by Scribe); subscription, object, app and tenant IDs shortened or removed.
- Approved by Rob McKenna. `az account show` = bcf6ee84-…. On squad/m6-live @ 9b7ee5c, tree clean for app/, data/, requirements.txt.
- `init`, `fmt -check` (clean), `validate` (valid). State backed up to `infra/terraform.tfstate.pre-m6-9b7ee5c.backup` (hash verified).
- `plan -out=m6-9b7ee5c.tfplan`: **0 to add, 1 to change, 0 to destroy**. Only `azurerm_linux_web_app.main`; JSON diff shows only `app_settings`, adding only `LIVE_SPECULATIVE_PART0 = "true"` (67 unchanged, no changed values). Saved plan applied; second plan: **No changes**.
- Azure: `LIVE_SPECULATIVE_PART0=true`, `PICK_REASONING_EFFORT` still empty, site Running.
- `./scripts/package-app.sh` (Git Bash): **RuntimeSuccessful**, 1/1 instance. Kudu check: `output.tar.zst` in wwwroot contains `./app/retrieval/speculate.py` (so 9b7ee5c code is deployed). Browser-style GET `/` and `/healthz` return **302 to login.microsoftonline.com**.
- Chat quota (read-only, no changes): the chat deployment is `gpt-5.6-luna` (2026-07-09), GlobalStandard, capacity 50, which gives **50 RPM / 50K TPM**. Embedding is `text-embedding-3-small`, GlobalStandard 50 (50 req/10 s, 50K TPM). The westus3 regional quota for GlobalStandard gpt-5.6-luna is 50 / 1000 used (embedding 50 / 2000).
- Azure Monitor over the last 3 days for gpt-5.6-luna: 13,336 requests, of which **795 were 429** (~6%) and 3 were 408. The average is about 369 prompt + 60 generated ≈ 430 tokens/call, so **RPM (50) is the binding limit**, not TPM (50 RPM × 430 ≈ 21.5K TPM). The busiest hour averaged about 44 req/min.
- Load estimate: chat calls per question are about 1 for single-part and up to 5 for a model split (split, 2 picks and up to 2 speculative picks; before #112 it was 3). With about 24% split questions, that averages about 2.0 calls/question, up from about 1.5 (+~30%). Embed and search have plenty of headroom.
- Recommendation for the 7-run rerun: keep chat at or below **~40 RPM** (80% of 50), which is about 20 questions/min in total. Run the 7 runs **one after another with 1 worker**, and never run retrievers or runs in parallel (live replay is already serial). Two or more parallel workers will run into 429s again. No capacity change is needed for a serial rerun. If Rob wants parallel workers, raising gpt-5.6-luna capacity (e.g. 50 → 150; regional headroom 950) is a Terraform capacity change that needs Rob's approval. Not done.

### 2026-11-26: PostgreSQL stopped by subscription governance; start + app restart (Infra)
**Source:** inbox note `infra-m6-redeploy.md` (merged by Scribe); subscription, object, app and tenant IDs shortened or removed.
- Approved by Rob McKenna. `az account show` = bcf6ee84-… (checked before each change).
- The demo PostgreSQL server was **Stopped**. `az postgres flexible-server start` → **Ready**. No other config changes.
- **What stops it:** the caller is a central **subscription-governance automation app** (an app token issued by another tenant, not ours, so `az ad sp/app/user show` on that object ID fails; lookup by app ID works). It acts through an **Azure Lighthouse** delegation (managed by another tenant, **Contributor** on the subscription). There is also a second governance delegation (Contributor). [Object, app and tenant IDs and the internal wiki link removed by Scribe.] Nothing in our subscription drives it: there are no AutoShutdown tags, Automation accounts or runbooks, Logic Apps, Start/Stop VMs v2 or matching policy assignments. This is central automation outside our control.
- **Daily schedule (activity log, last 30 days, UTC):** ~01:15 raiPolicies write (fails); **~05:05–05:08 PostgreSQL `stop`** (seen 11-21, 22, 23, 26; on the other days the server was probably already stopped); ~05:37–05:52 App Service plan reset to B1 (+ site write); ~08:39 re-applies PG `require_secure_transport=on` / `ssl_min_protocol_version=TLSv1.2` (both are dynamic, so no restart). **Next likely stop: 2026-11-27 ~05:05 UTC.** Long Azure runs should start after ~06:00 UTC and finish before ~05:00 UTC the next day; otherwise re-start the server first.
- **App impact:** at 05:07:55 the app's lazy pool was opening just as the server stopped. `psycopg_pool.ConnectionPool.wait()` closes the pool on timeout, but `Database._get_pool` keeps the closed pool, so every later call raised `PoolClosed` until a process restart (logs: PoolTimeout → PoolClosed at 05:08). Follow-up for Backend (not done): drop `self._pool` when `open()` fails so the app recovers by itself.
- **App restart (approved):** `az webapp restart` at 06:02:40Z → site **Running**. Browser-style GET `/` → **302 to login.microsoftonline.com** (a non-browser client gets 401, as expected). Telemetry after the restart: `postgres.purge_before` (startup retention purge) **succeeded at 06:03:57Z** (1.9 s); no PoolClosed/PoolTimeout and no exceptions. The `az webapp exec` SELECT 1 check was not needed. No Terraform, code or config changes; nothing disabled or deleted.

### 2026-11-26: E-116 diagnosis — pgvector part 0 misses FQ-003: the dropped topic preamble is never carried to part 0 (M6) (Retrieval)
**Source:** inbox note `retrieval-m6-e116.md` (merged by Scribe); log path removed; the decision itself is the "E-116 — exception to #76 R2b" entry.
**By:** Retrieval · **Requested by:** Rob · **Branch:** `squad/m6-live-e116-recall` (base `squad/m6-live`)

**Finding (Azure, read-only, deployed 9b7ee5c, 2026-11-26 ~12:40 UTC).** Diagnostic scripts ran in the app container
(`az webapp exec --mode execute`, results read over Kudu VFS): 1 split call, 8 embedding calls, read-only SQL. Only IDs,
offsets and scores were printed.
- The live splitter returns E-116 part 0 as the span 17–47 of the normalised question, `was the 88.9 in line with plan`.
  It **drops `on medical cost, `**. Retrieving that span reproduces re-run 2's part-0 candidates exactly:
  FQ-005-P2 0.929577, FQ-011 0.896289, FQ-001-P1 0.896104, FQ-016 0.882961, FQ-013 0.870547.
- The pgvector retriever is not the cause:
  - With the topic in the text (eval part `on medical cost, was the 88.9 in line with plan`), FQ-003 is first in
    full text (ts_rank_cd 0.6), first by vector (distance 0.476), RRF 1.0, and candidate 1 of 5.
  - For the bare span (measured on the near-identical `Was the 88.9 in line with plan?`), FQ-003 is full-text rank 4 (only `88.9` matches) and vector rank 76 of 287 (distance 0.719).
    That gives RRF 0.477, doc rank 13 and about block rank 10, so it is outside k = 5.
- Ruled out:
  - **HNSW:** the `hnsw.ef_search` = 40 index scan returns the same order as an exact scan for every query tried.
  - **k / FETCH_FACTOR (5 × 3):** not the cause.
  - **Per-block aggregation:** not the cause.
  - **Family margin (0.005):** not the cause. It is applied after the pick, and FQ-003 never reaches the candidates.
  - **Embedding:** 1536 dims; all 287 docs (62 block, 225 variant) are embedded.
- **Root cause:** `_with_topic_context` never rewrites the first part (#76 R2b, Lead decision 7135613205). The topic
  carry was added for exactly this case, a preamble the splitter dropped. The splitter dropped "on medical cost", so
  part 0 is retrieved with no topic word. The picker then sees five wrong-family candidates. Abstain is the usual
  outcome (20/21 in re-run 2). In one case it picked FQ-005-P2 at 0.72, and the family gap of 0.033 is above the 0.005 margin.

**Decision (Rob, option A, 2026-11-26) — implemented on #116.** `_with_topic_context` may now carry into the first
part (part 0) behind a new flag, `TOPIC_CARRY_PART0` (proposed default `true`; **new §8 setting, pending Rob's approval**).
- **Narrow:** only when part 0 names no collateral topic of its own and the text before it (`text[0:part0.start]`, the
  dropped preamble) names a non-generic one. Only the SEARCH query changes (`medical: was the 88.9 in line with plan`).
  `part.text`, the published text, the picker question (with **no** carried context for part 0), guards and IR rules are unchanged.
  Single-part questions are still never carried. `false` = R2b exactly.
- **Recorded result:** candidates FQ-003 0.984127, FQ-003-P2 0.940465, FQ-006 0.939351, FQ-005-P2 0.896104,
  FQ-005 0.877878. The FQ-003 family leads by 0.044, above the 0.005 margin.
- **Exception to R2b (#76):** recorded in `.squad/decisions.md` ("E-116 — exception to #76 R2b ...").
- **Wiring:** `app/config.py` (`topic_carry_part0`), `.env.example`, `infra/app.tf` (`TOPIC_CARRY_PART0 = "true"`),
  SQUAD_BOOTSTRAP §8 row and §3.4 bullet, HANDS_ON_LAB Ask section. No threshold, margin or k change.
- **Option D:** off by default (#114). If turned on, it discards its guess whenever part 0 is carried
  (`_use_speculative` requires an uncarried query).
- **Prior Azure evidence (R2, #76 issuecomment-7135344220, C3), carry into the first part ON (picker saw the carried text then):**
  E-116 p1 abstain → FQ-003 on pgvector; SIM-A-19 p1 FQ-019-P1 → FQ-019 (acceptable, strict miss); P6/P12 carried
  with no wrong answer attributed. This fix is narrower: search only, no picker context.
- **Gate after merge:** Azure eval re-run (search and pgvector), no new wrong answers and no accuracy drop; report SIM-A-19 p1 strict.

**Tests (tests first).**
- `test_e116_part0_pgvector_candidates_include_fq003_when_the_splitter_drops_the_topic`: was strict-xfail, now a
  **required pass**. Replays the recorded split and pgvector candidates; FQ-003 is in part 0's candidates and is
  answered; the picker sees the bare part with no context; the published text is unchanged.
- `test_e116_flag_off_part0_is_searched_bare_as_before`: flag off → the recorded bare candidates (old behaviour).
- R2b tests: `test_t1_part_1_without_a_topic_word_is_searched_with_the_dropped_preamble_topic` (search, pgvector),
  `test_t1_part_1_with_its_own_topic_word_is_never_carried` (search, pgvector),
  `test_t1_flag_off_part_1_is_never_carried_even_when_the_splitter_dropped_its_preamble` (search, pgvector); t2 unchanged.
- `test_topic_carry_part0_is_on_across_defaults_section_8_terraform_and_env_example`.
- `test_e116_candidate_selection_keeps_fq003_once_retrieval_sees_the_topic` (unchanged): k, aggregation and the
  family margin keep FQ-003 once retrieval sees the topic.
- **Limit:** a deterministic mock cannot reproduce the live splitter's span choice; the tests use recorded split
  offsets and recorded Azure scores as fixtures.

**Follow-up for Rai (not part of this fix): Option B.** A splitter prompt rule that keeps a lead-in topic phrase
("On X, …") with the part it introduces. That would fix the cause upstream (the shown part would read "on medical
cost, was the 88.9 in line with plan"), but it is a prompt change on model output, so it needs Rai's review and its own
Azure eval. Option C (raise `CANDIDATE_TOP_K` to ~10) stays rejected: FQ-003 would enter at 0.48 against 0.93.

**Housekeeping:** the diagnostic scripts on the app's log share were deleted (2026-11-26).

### 2026-11-26: M6 live latency, pipeline-only (PR D) (Retrieval)
**Source:** inbox note `retrieval-m6-latency.md` (merged by Scribe).
**Superseded in part by:** "2026-11-25: M6 live early start (J) + session warm-up (Backend)" (#111). The "no warm-up ping at session start" point in this entry no longer applies; sessions now warm up at start.
- **Date:** 2026-11-26
- **Owner:** Retrieval
- **Context:** M6 Azure eval D2 gate failed (search p95 6941 ms vs ≤ 2500 ms). Rob approved the pipeline-only
  options (m6-eval-diagnosis §1.3 options 2, 3, 5) with no §7/§8 change. reasoning_effort A/B (option 4) is
  separate and not started.

#### Decisions
1. **Heuristic split first; model splitter only when ambiguous** (§3.4 as written: "heuristics; chat model
   JSON splitter when ambiguous"). `app/retrieval/split_rules.single_question` takes the plainly-one-question
   case: exactly one "?", it ends the utterance, one interrogative at most, no clause-joining conjunction
   (", and", "and is", "or does", "and any", ...), no ";" and no multi-question cue ("two", "first,",
   "separately", "also", ...). Everything else still goes to the model (and falls back to the whole question
   as before).
   - **Never drops content (#106 review B1 / Security N1–N2, Backend fix):** a sentence before the question is
     dropped only when it is a content-free acknowledgement on the explicit allowlist
     `split_rules.ACKNOWLEDGEMENTS` ("Thanks.", "Okay.", "Fair enough.", "That's helpful.", "Understood.", ...).
     Any other earlier sentence (a topic or imperative lead-in such as "Talk about Medicaid." or "On Europe.", or
     a question that speech-to-text ended with ".", e.g. "What is the MBR. How is trend?") sends the utterance
     to the model. So do comma-joined questions that start with an auxiliary ("Is MBR improving, is utilization
     slowing?"); vocatives ("Morgan, could you…") still take the heuristic.
   - The part is the question sentence without those acknowledgements and without a leading "And",
     i.e. exactly `MockSplitter`'s part, so **mock results do not move** (test over every labelled question).
   - No labelled multi-part question in `data/` takes the heuristic path (test). Live script: 13 of 17
     questions skip the model call (S-11, S-16, S-19, S-22 still use it). eval_set: 107 of 123. Measured
          after the B1 fix both on `normalise()`d text (the `RetrievalCore.ask` path) and on raw text. The B1 fix
          alone dropped raw-text live to 12 of 17: S-01's opener "Thanks for taking my question." was not on the
          allowlist (on the `ask` path `normalise()` already strips it, so that path stayed 13 of 17). "thanks for
          taking my question" / "thanks for taking the question" are now on the allowlist, so both measure
          107/123 and 13/17.
   - IR rules still also run on the full question afterwards (`_rule_on_full_question`), unchanged.
   - Span flag `podium.split_heuristic` (no text).
2. **One shared OpenAI client per endpoint** for embed, split, pick (and grade/coach/key points), with
   `keepalive_expiry` 60 s instead of httpx's 5 s, so live calls reuse a warm TLS connection. Transcription
   keeps its own deployment-route client. No warm-up ping at session start (optional in the brief; the pool
   stays warm between questions, and a ping would add a model call per session) — revisit if the Azure re-run
   shows a cold first question.
3. **Live call budget** (`app.resilience.LIVE_BUDGET`, set by `RetrievalCore.ask(mode="live")` via a
   contextvar; other modes unchanged): per-attempt timeout embed 2.5 s, search 2.5 s, chat 6 s; **1 retry**
   (within guardrail 19's max 2) with jitter; Retry-After capped at 1 s. Each limit is ≥ 2.5× the stage's
   measured p95. Worst case per call ≈ 2 × limit + backoff instead of ≈ 3 × 30 s + 2 × 10 s. A call that
   runs out raises; the live session abstains that part and the rest (Rob: search failure mid-call = abstain
   only, #104 behaviour); a picker failure abstains; a splitter failure keeps the whole question.
   These are code constants like `CALL_TIMEOUT_S`, not §8 settings: tunable only by a code change, and picked
   from one Azure run. If the re-run shows abstains from budget timeouts, propose a §8 setting then (Rob).
   - **Search bounds the read (#106 B2, Backend fix):** `client.search(timeout=t)` alone is azure-core's
     RetryPolicy absolute timeout, which only lowers `connection_timeout`; the transport kept the 30 s
     `read_timeout`. The search op now also passes `read_timeout=t` and `connection_timeout=min(10, t)`
     per request (azure-search-documents 12.1.0 forwards call kwargs to `_search_post` → pipeline →
     `RequestsTransport.send`, azure-core 1.41.0 `_requests_basic.py`). Test: a 45 s response through the
     real SDK pipeline is cut at 2 × 2.5 s and the live part abstains.
   - **Retry-After in live (Security N3):** capped at 1 s, so the one retry may reach a throttled (429)
     endpoint before the server asked. Accepted: bounded at 2 requests per call; honouring a longer
     Retry-After would break the live budget and abstain anyway.

#### Expected effect (estimate from the §1.3 model, not measured)
Modelled gate p95 ≈ 3.8 s with #104 (part publishing) plus this PR (the model underestimated the measured p95 by
~1.2 s, so realistically ≈ 4–4.5 s); max ≈ 22 s → ≈ 6–8 s. **D2 (2.5 s)
still needs option 4** (reasoning_effort A/B, approved, not started) per §1.4. Azure re-run needed to measure.

#### Not done / revisit
- **IR-rule pre-check before the split** (diagnosis plan) was deliberately not done: all four SIM-B redirects
  now take the heuristic path, so it would save no model call on the script. IR rules still run per part and on
  the full question.
- **Managed-identity token fetch is not bounded by the live budget** (Lead N2): the first call of a process
  fetches a token in `BearerTokenCredentialPolicy` / `get_bearer_token_provider` before the transport, so
  neither per-attempt limit covers it. If the Azure re-run still shows a slow first question, prefetch a token
  at session start (no model call) rather than a warm-up ping.

#### Not changed
§7 events/order, §8 settings, thresholds, models, SKUs, data/.

### 2026-11-26: LIVE_SPECULATIVE_PART0 off by default (M6, D off) (Retrieval)
**Source:** inbox note `retrieval-m6-spec-off.md` (merged by Scribe); implements "Option D off" (decided by Rob McKenna).
- **Decision (Rob):** `LIVE_SPECULATIVE_PART0` defaults to `false` in `app/config.py`, `.env.example`,
  `infra/app.tf` (the app setting stays, now `"false"`) and the §8 row; §3.4 says it is off by default. The
  option D code path (`app.retrieval.speculate`, `RetrievalCore._speculate` / `_use_speculative`) and its tests
  stay, so `true` turns it back on. Early start (J) is unchanged.
- **Why (M6 Azure re-run 2, Tester, 2026-11-26, squad/m6-live 9b7ee5c, live suite 7 runs, n = 119 each):**

  | | search p50 | search **p95** | search max | over 2500 ms | pgvector p95 |
  |---|---|---|---|---|---|
  | Previous re-run (7f6189c) | 2360 | **3963** | 5339 | – | 3925 |
  | A: J + D | 1594 | **3054** | 3880 | 11/119 | 2939 |
  | B: J only (D off) | 1638 | **3457** | 5741 | 25/119 | 3406 |
  | Gate | | **≤ 2500** | | | |

  - J + D misses the gate by about 550 ms (J alone by about 960 ms). Every sample at or above A's p95 is a
    model-split question whose guess was discarded (S-19 ×5, S-16 ×1).
  - D on added **one confident wrong answer**: E-116, pgvector, run 7, part 0 → FQ-005-P2 at 0.72 (above the
    0.70 threshold). It came from the normal pick after the guess was discarded, but it appeared only with D on
    (0/7 with D off). Read conservatively, Rai's "0 confident wrong" rule flips D to false.
  - D also caused A's only behaviour miss (S-19 part 0 → FQ-019, acceptable but a strict miss, in the one run
    where the guess was used) and costs about +25% chat calls (+80 pick and +80 embed per 7-run live suite).
  - Single-part questions already pass on J alone: search p95 2045 ms (A) / 2243 ms (B), n = 91.
- **Not in this change:** E-116 investigation (separate task), the gate, §3.7 and §7 (Lead is editing those).
- **Infra:** plan/apply at the next redeploy (Infra), with the usual plan summary first; expected one in-place
  app-setting update (`"true"` → `"false"`). No Azure calls were made for this PR.

### 2026-11-26: M6 Azure re-run (7f6189c, #103–#108) by Tester
**Source:** inbox note `tester-m6-azure-rerun.md` (merged by Scribe).
**By:** Tester (requested by Rob McKenna)
**What:**
- Live latency gate (search, scripted, real clock, ×1): n=119, p50 2360, p95 **3963**, max 5339 ms → **FAIL** vs p95 ≤ 2500 (baseline 3512 / 6941 / 22487). pgvector (info) 2193 / 3925 / 4516. Remainder at p95 = 703 ms end-of-question wait + model split (~1.4 s, multi-part) + pick (~1.7 s): needs Rob's §7/§8 call on the timer start / streaming candidates before pick, not more tuning.
- Live correctness: search strict 132/140, lenient 139 (was 123/137); pgvector 108/130 (was 94/122). SIM-A and SIM-B PASS on search; pgvector only noise_still_matched 6/7 (acceptable ID). S-6, S-11, S-19 part 2 fixed on both retrievers. Live confident wrong: 0.
- Static (7 runs): search ask mean strict 139.4/143, pgvector 133.7/143, A/B method 118.6/120 (unset baseline 118).
- Confident wrong: **E-101 → FQ-012 on search ask, runs 3 and 6 (0.93, 0.96)**; the picker chose a lower-scoring family and `family_margin_search=0.0` didn't catch it. A/B method only: E-114 → FQ-013, runs 1 and 4 (0.86, 0.93); the production ask path abstains on E-114 14/14. pgvector: 0.
- #107 margin 0.005: E-095 right 7/7 (gap 0.314). E-116 part 0 abstained 7/7 (FQ-003 not among the candidates); part 1 answered FQ-003 (acceptable ID) 6/7, gap 0.074. **No revert to 0.02.**
- Rai's #108 conditions: (a) **FAIL** (E-101 and E-114 above); (b) PASS (118.6 ≥ 117); (c) PASS (stable outcomes, no flips to wrong); (d) PASS (follow-up abstains: static search 0/196 and pgvector 1/196; live search 0/49 and pgvector 10/49 vs a baseline of 11/49).
- Errors: 0 OpenAI errors or 429s; 2 transient Azure AI Search empty-body errors, recovered on retry; no live time-limit abstains.

**Why:** Gate still FAIL; condition (a) FAIL means `PICK_REASONING_EFFORT=low` should not be signed off as-is. Rob and Rai to decide. Suggest a 7-run A/B on E-101 and E-114 with the effort unset, to show whether `low` causes these or it's picker noise, plus a search-units family guard. Nothing changed or reverted by Tester. Full report: session file `m6-azure-rerun.md` (not committed).

### 2026-11-26: M6 Azure re-run 2 (J + D, 9b7ee5c): gate FAIL; set LIVE_SPECULATIVE_PART0=false; fallback supported
**Source:** inbox note `tester-m6-azure-rerun2.md` (merged by Scribe).
**By:** Tester (requested by Rob McKenna)
**What:** On Azure (06:10–10:24 UTC, after Postgres was restarted), I ran the live suite 7× with D on (A) and 7× with
D off (B; process env only), then the static set 7× plus Rai's items in live mode with D on and off (C). Serial,
at most 40 chat calls/min, **0 429s, 0 PICK_CALL_FAILED**.

**Gate (search, question end + part-0 emit, target p95 ≤ 2500 ms):**
- A (J + D): p95 **3054** ms.
- B (J only): p95 **3457** ms.
- Last re-run: 3963 ms. Both arms FAIL.
- Every sample at or above A's p95 is a model-split question with a discarded guess (S-19, S-16). D's guess
  matched the split 28/56 times.
- Single-part questions pass on J alone: p95 2045 (A) / 2243 (B), n=91.

**Correctness:**
- 0 confident wrong answers in A, B and static C.
- **1 confident wrong in C's live-mode arm with D on:** E-116, pgvector, run 7, part 0 → FQ-005-P2 at 0.72. The
  guess was discarded, so the answer came from the main pick, but it appeared only with D on.
- D also caused the one behaviour failure (S-19 p0 FQ-019 when the guess was used; acceptable, but a strict miss).
- Static strict: search 141.3, pgvector 133.7 (last 139.4 / 133.7). Live strict: search 129/128, pgvector 112/112
  (last 132 / 108).
- Follow-up abstains: static 0/196.
- Rai's items: E-122 part 0 RULE-01 with 0 guesses 14/14. E-118/E-120 collapses abstain or answer an expected
  part. S-22 extra part is FQ-004 only.

**question.detected delay** from the last final: p95 1728 / 1544 ms. It waits for the split on multi-part
questions. That is above 500 ms, so add `question.closed`.

**Why:** Per Rai's rule, read conservatively, D goes false. D doesn't reach the gate, and it adds 25% chat calls.
The data supports the fallback: J + whole-question pick + single-part gate. Whole-question pick is estimated at
about 2009–2243 ms p95. That correctness is not measured yet, and the single-part gate needs n ≥ 100 (8 runs).
Retrieval should also look at the pgvector E-116 → FQ-005-P2 risk.

**Report:** Tester's local session report (not committed). No app-setting, Terraform, capacity or code changes.

_Sanitized copy committed for PR #125 review (Lead item 6): resource names and local paths removed; figures unchanged._

### 2026-11-26: M6 Azure re-run 3 (squad/m6-live 9042d15; D off, TOPIC_CARRY_PART0=true) (Tester)
**Source:** inbox note `tester-m6-azure-rerun3.md` (merged by Scribe).
2026-11-26 20:27–23:30 UTC on the demo app, approved by Rob. The full write-up is Tester's local session report (not committed).

**§3.7 split gate (search, 8 live runs, timed from the question close):**

| Bucket | n | p95 | max | Last-word p95 / max | Result |
|---|---|---|---|---|---|
| Single-part | 109 | 1620 | 3430 | 2442 / 4135 | PASS |
| Multi-part | 27 | 3059 | 3207 | 3761 / 3910 | PASS, PROVISIONAL (n < 30) |

- Close → `question.detected` p95: 716 ms overall (single 124, multi 1332).
- Labelled part count ≠ published: S-22 (1 → 2) in 4/8 runs, S-19 (2 → 1) in 1/8 runs.

**E-116 eval (static, 7 runs; strict mean vs re-run 2):**
- search 139.00 vs 141.29 (−2.29): **FAIL**.
- pgvector 134.29 vs 133.71 (+0.58): PASS.
- Confident wrong: 0 everywhere (static, elive, and live on both retrievers).

**Watch list:**
- E-116: partial. pgvector 0/7 → 4–5/7; search −1 per 7.
- E-119: unchanged. E-122: RULE-01 on part 0 in 28/28.
- E-115, E-117, E-121, E-123: unchanged.
- E-118 and E-120: moved by splitter variance only (not carried; they moved the other way in elive).
- No single-part question got a part-0 carry.

**New regression for Retrieval / Lead:** SIM-A S-19 part 0 is now FQ-019 (acceptable parent) instead of
FQ-019-P1, in 16/16 live runs on both retrievers. The picker still picks FQ-019-P1, but guard 1 (child over
parent margin) swaps it to the parent. The carry puts "Medicaid" into part 0's query, which brings FQ-019 into
the candidates. The same swap happens when the splitter keeps the preamble.
- The app's `noise_still_matched` check fails 0/8.
- S-19 part-1 strict is unchanged (search 2/7, pgvector 7/8).

Suggestion: run guard 1 on the part's uncarried scores, or treat carried words like a context block. Then retest
S-19 and E-116 together.

Postgres and the DB pool stayed up, so the #115 rebuild wasn't exercised. Raw results stayed on the demo app's log share (not committed); my scripts there are deleted. No commits.

_Sanitized copy committed for PR #125 review (Lead item 6): resource names and local paths removed; figures unchanged._

### 2026-11-26: M6 latency gate split — a DELIBERATE GATE CHANGE, not a pass (decided by Rob McKenna)
**By:** Rob McKenna (recorded by Lead; revised by Retrieval after Tester's review) · **Status:** accepted by Rob, including the from-close gate definition (explicit OK, 2026-11-26); wording approved with #113; **passed on Azure 2026-11-27** (reruns 3 + 4; see the 2026-11-27 entry below) · **Refs:** #62, #7 (D2), #117,
Tester `tester-m6-azure-rerun2.md`, Lead `m6-latency-gate-options.md` (options A + E) · **PR:** #113 (contract PR into
`squad/m6-live`)
**Supersedes:** the single D2 gate "p95 question-end → first candidate ≤ 2.5 s, ≥ 100 samples" (SQUAD_BOOTSTRAP
§3.7, the lab's Module 7/8 rows, #62) and the S6 #2 formula `question_end_ms` + `candidates_emit_ms`.
**What:**
- **This is a deliberate gate change.** J + D failed the original gate on Azure (search p95 3054 ms, J only
  3457 ms). Rob replaced the gate instead of building more pipeline work. No report may call the original gate
  passed, and every report states the gate was changed.
- **Sample:** one per detected question, part 0's `candidates_emit_ms`, measured from the question close (J;
  see the next item). The ~700 ms end-of-question wait is out of the sample and is reported as
  `question_end_ms`. Proposals, abstains and rule redirects all count.
- **Buckets** by the part count the server published in `question.detected` (not the script label):
  single-part p95 ≤ **2500 ms**, valid only with **≥ 100 single-part samples**; multi-part p95 ≤ **3500 ms**,
  one sample per multi-part question, n reported. **An empty multi-part bucket (n = 0) is NOT VALID**, not a
  pass (Tester fix (a)), and the multi-part result is labelled **PROVISIONAL while n < 30**. Parts 1+ are
  reported, not gated. The report lists every question whose published part count differs from its labelled
  `parts`, and the single-part p95 bucketed by label.
- **Timed from the question close: a DELIBERATE GATE DEFINITION, with Rob's explicit OK (2026-11-26).** This
  is a **second loosening**, separate from the split: the ~700 ms end-of-question wait (`question_end_ms`, p95
  706–707 ms in re-run 2) is taken out of the gate. On the old wait-inclusive formula, J only, single-part
  search p95 is **2661 ms → fail**; on the from-close metric it is 1960 ms. Rob's J acknowledgement covered only
  how `candidates_emit_ms` is defined; he approved removing the wait from the gate explicitly in this revision.
  In terms of the analyst's last word the budgets are about **3.2 s single-part and 4.2 s multi-part**.
- **Reporting:** for each bucket the report gives n, p50, and **p95 with the max beside it** for both
  - **question-close latency** (part 0's `candidates_emit_ms`): the gate; and
  - **last-word latency** (`question_end_ms` + part 0's `candidates_emit_ms`): what the user perceives.
- **External materials** (customer-facing or demo talk tracks, HANDS_ON_LAB, any latency claim) **quote
  last-word latency, not the gate number** (or both, clearly labelled).
- Scripted mode, Azure, ×1, wall clock, `search` gated (pgvector reported). Nearest-rank p95.
- **Pass needs** both buckets within budget, the single-part minimum and multi-part n ≥ 1. Re-run 2 had too few
  single-part samples (by published count: A 96, B 95), so **the split gate was not passed on re-run 2**. The next check is an
  8-run Azure run with D off (about 108 single-part samples), and it needs Rob's go. (Passed on reruns 3 + 4,
  2026-11-27; `python -m app.eval --suite live` computes this gate.)
- **For reference only, not a pass:** re-run 2 recomputed on this metric (search, part 0 from the close): J + D
  single 1342 / multi 3005 ms; J only single 1960 (max 2580) / multi 3246 ms (max 5040) (n 95 / 24; multi
  PROVISIONAL). Last-word (old formula, published buckets): J + D 2045 / 3708 ms; J only 2661 / 3948 ms.
- **Follow-up (#117):** trial a ~500 ms end-of-question silence threshold, with a mid-sentence-split test, to
  bring last-word latency down without closing questions early.
**Why:** on the from-close metric single-part questions are within budget on J alone (on the old
wait-inclusive formula they are not: 2661 ms). The tail is the model split on multi-part questions, which J and
D cannot hide. Rob accepts a separate, looser budget for multi-part questions and a gate timed from the close
rather than more pipeline work now; last-word latency stays visible in every report and is the number quoted
externally.

### 2026-11-26: `candidates_emit_ms` is measured from the question close (J)
**By:** Rob McKenna (acknowledged with option J; recorded by Lead) · **Status:** accepted
**What:** `candidates_emit_ms` runs from the question close (the silence window ending; `question.closed`) to
the part's `candidates.updated`. It is never negative. Time an early-started run spent before the close is not
counted. Written into SQUAD_BOOTSTRAP §3.7 "Latency stages" (it was only in Backend's inbox note
`backend-m6-early-start.md` item 3). This is the gate sample above. Rob's J acknowledgement covered this
definition only; taking the end-of-question wait out of the gate is his separate, explicit OK recorded in the
gate entry above.

### 2026-11-26: `question.closed` live event (IR only, timing only) — §7 contract change (decided by Rob McKenna)
**By:** Rob McKenna (contract by Lead) · **Status:** accepted by Rob; contract wording approved with #113 (implemented in #119) · **Refs:** Frontend
`frontend-m6-searching.md` "Gap", Tester re-run 2 §6 (`tester-m6-azure-rerun2.md`)
**What:**
- New `ir` stream event `question.closed`, sent at the question close, after the question check and the
  `question_id` reservation and before the split. `data` = `{question_id}` only; the session ID and timestamp
  are the envelope's `session_id` and `ts` (the close time). No text, part, speaker or segment. (Frontend's note
  proposed `speaker_id` and `segment_ids`; Rob chose the minimal payload.)
- **IR / Admin only.** It is never sent to an Executive and changes no Executive or iPad text or state.
  `live_allowlist.json` `exec: never`, not in the Executive projection, no `exec_seq`. Stored in `live_event`
  (D8).
- **Order:** last analyst `transcript.final` → `question.closed` → `question.detected` (same ID) →
  `candidates.updated` per part. Every close is followed by exactly one `question.detected` unless the session
  ends first. It is not in the connect snapshot, not in `tracker.updated`, and not selectable; `/select` on the ID
  stays 409 `unknown_question` until `question.detected`. No new latency stage.
- IR console: "Searching approved answers…" starts at `question.closed` (question number only) instead of at
  `question.detected`.
- Contract files: `tests/contracts/event.question.closed.json`, `live_allowlist.json`, and the §7 table row and
  example (`ir-closed` block).
**Why:** on model-split questions `question.detected` waits for the split, so the console was blank for 0.5–2 s
after the close. Re-run 2: close → `question.detected` p95 1728 ms (A) / 1544 ms (B), above Lead's 500 ms rule.

### 2026-11-26: Option D off — `LIVE_SPECULATIVE_PART0=false` (decided by Rob McKenna)
**By:** Rob McKenna (recorded by Lead) · **Status:** accepted · **Refs:** Tester re-run 2 §2–§3, §8; Retrieval
`retrieval-m6-spec-pick.md` (PR #112)
**Supersedes:** the default `true` in `retrieval-m6-spec-pick.md` and SQUAD_BOOTSTRAP §8.
**What:** the speculative part-0 pick stays in the code behind its switch, but the switch is **off**:
`LIVE_SPECULATIVE_PART0=false` for the demo and as the §8 default. Retrieval owns the §8 row and the §3.4
paragraph (a separate PR); Infra sets the app setting through Terraform (no manual app-setting change).
**Why:** D's guess matched the split only 28/56 times, and when it was discarded the split + pick ran in series
anyway. D caused re-run 2's only behaviour failure (S-19 part 0 → FQ-019), and the run's only confident wrong
answer (E-116 pgvector → FQ-005-P2 at 0.72) appeared only with D on (0/7 with D off). The bar is 0. With the
split gate, J alone is the configuration under test.

### 2026-11-27: M6 latency gate PASSED; E-116 option 1 accepted with a waived search accuracy drop (decided by Rob McKenna)
- **Latency gate (§3.7), Azure, `search`, D off, timed from the question close:** PASS. Reruns 3 + 4 combined:
  single-part n=204, p95 1634 ms, max 3430 (last-word p95 2406, max 4135); multi-part n=51, p95 3059 ms, max 3207
  (last-word p95 3761, max 3910). Multi-part n >= 30, so the PROVISIONAL label is cleared. Counts as the M6 gate pass.
- **E-116 option 1 (`TOPIC_CARRY_PART0=true` + #120 guard fix) ACCEPTED.** Rerun 4 against Rob's criteria:
  (a) 0 confident-wrong answers on every arm: PASS; (b) SIM-A-19 part 0 FQ-019-P1 restored (7/7 on `search`): PASS;
  (c) no accuracy drop: `pgvector` +3.00 (136.71 vs 133.71) PASS; `search` -0.43 (140.86 vs 141.29) FAIL on the letter.
- **Waiver of the -0.43 on `search`:** the loss is 3 strict abstains over 7 runs (E-116 part 0 no-pick 2/7 vs 1/7,
  one E-046 abstain), 0 wrong answers, and it lies inside rerun 2's own run-to-run range (139-143). E-118/E-120/E-122
  split changes net to 0 and none used the carry. Waived by Rob; E-116 part 0 still abstains 2/7 on `search`.
- **Azure AI Search stays the demo default retriever** (tie on wrong answers, higher accuracy).
- **Follow-ups:** SIM-B S-10 `pgvector` abstain regression (Retrieval to investigate); SIM-A S-11 part 1 `search`
  abstain 1/7 (monitor); #120 test for a failed bare search (Lead's nit).
- Evidence: Tester reruns 3 and 4 (`tester-m6-azure-rerun3.md`,
  `tester-m6-azure-rerun4.md`); `python -m app.eval --suite live` computes the same split gate.

### 2026-11-27: Planned transcription session renewal (#79, M6) (Backend)
**Source:** inbox note `backend-m6-renewal.md` (merged by Scribe).
- **Date:** 2026-11-27 · **By:** Backend · **Requested by:** Rob McKenna
- **What:** `RealtimeTranscriber` opens a new realtime transcription session `RENEW_MARGIN_S` (300 s) before the
  service's 60-minute limit (or the `session.created`/`session.updated` `expires_at`, whichever is earlier).
  Make before break: audio keeps flowing to the old session, moves to the new one at the start of the next
  commit window, and the old one closes once its outstanding results arrive (at most `DRAIN_TIMEOUT_S`). The
  new session's finals are held until then, so finals stay in commit order. Input stays `ok`.
- **Failure:** each attempt uses `aretry_call` (timeout, 2 jittered retries, span `voice.live-transcribe.renew`).
  It is retried every `RENEW_RETRY_S` up to `RENEW_ATTEMPTS`, then the transcriber is `degraded` (warning log,
  exception type only). The expiry takes the existing S4-5 reconnect (`reconnecting` → `ok`).
- **No §8 setting, no §7 change:** the timings are module constants in `app/live/mic.py`. A user-visible
  degraded input state would need a §7 `session.state.input` value; not added (Rob to decide).
- **Source:** https://learn.microsoft.com/azure/foundry/openai/how-to/realtime-audio#session-timeout
- **Follow-up:** the 75-minute Azure soak from #79 needs the demo subscription.

### 2026-11-27: M6 PR #125 merge-readiness (Infra)
**Source:** inbox note `infra-m6-merge-readiness.md` (merged by Scribe); resource name removed.
- Head `3cd6648`. Preflight: 0 failures (no storage, hubs or relay). init/fmt/validate/tflint ok; checkov not installed.
- `plan -out m6-main-3cd6648.tfplan`: **No changes**, no drift. Plan B1; LIVE_SPECULATIVE_PART0=false, TOPIC_CARRY_PART0=true, PICK_REASONING_EFFORT="".
- The demo PostgreSQL server was Stopped by governance, so I started it so the refresh could run (same as earlier runs). No config change.
- Diff hygiene clean: only `.env.example` and `infra/terraform.tfvars.example`.
- PR comment: https://github.com/rob-mckenna/podium-earnings-qa/pull/125#issuecomment-7224577371

### 2026-11-27: M6 Azure re-run 4 (E-116 option 1, #120 @ 3586e07) (Tester)
**Source:** inbox note `tester-m6-azure-rerun4.md` (merged by Scribe).
**Date:** 2026-11-27 (02:33–04:30 UTC) · **By:** Tester · **Requested by:** Rob McKenna
**Report:** Tester's local session report, harness and raw results (not committed).

#### Results against Rob's criteria

- **(a) 0 confident wrong: PASS.** Static covered both retrievers with 7 repeats each. Live covered search
  (7 runs) and pgvector (2 runs).
- **(b) SIM-A-19: PASS.**
  - Part 0 is FQ-019-P1 in 7/7 search runs and 2/2 pgvector runs, with 0 guard swaps (re-run 3: FQ-019 8/8).
  - Part 1 is FQ-019 in 5/7 search runs (r3 2/8, r2 2/7) and 2/2 pgvector runs.
- **(c) No accuracy drop vs re-run 2:**
  - **pgvector: PASS**, 136.71 vs 133.71 (+3.00).
  - **search: FAIL (marginal)**, 140.86 vs 141.29 (−0.43). This is not split variance:
    - E-118, E-120 and E-122 net 0 vs re-run 2, and none were carried.
    - The residual is 3 parts over 7 runs: E-116 part-0 no-pick 2/7 vs 1/7 (carry, same as re-run 3) and one
      E-046 picker abstain.
    - Neither is on #120's code path.

#### Overall verdict

**FAIL on the letter of (c), search.** (a) and (b) pass, and #120 works as intended. **Rob to decide whether to
waive the −0.43 as picker noise.** It is inside re-run 2's own run-to-run range (139–143).

#### Split gate

- **The multi-part PROVISIONAL label clears.** Search multi-part combined with re-run 3: n 51, p95 3059 ms,
  max 3207, last-word p95 3761 / max 3910.
- Single-part combined: n 204, p95 1634.

#### New watch items

- SIM-B S-10 abstains 2/2 on pgvector (FQ-009-P1 15/15 before).
- SIM-A S-11 part 1 abstains 1/7 on search.

Both are abstains, not wrong answers, and neither is on the carry path.

No repo commits. My scripts on the app were deleted.

_Sanitized copy committed for PR #125 review (Lead item 6): resource names and local paths removed; figures unchanged._

### 2026-11-28: Guardrail 8 revised — one network-isolated state-only storage account (#145) (decided by Rob McKenna)
**Supersedes in part:** HR-07 ("no blob backend for state").
- **Why:** guardrail 8 was overstated. Its basis is "no public network access on storage", and a network-isolated
  account meets that.
- **Rule:** no storage accounts for app data or features. **One** state-only account is allowed, and only if all of these hold:
  - public network access is disabled;
  - it has a private endpoint and a `privatelink.blob.core.windows.net` DNS zone linked to the VNet;
  - shared key access is disabled (Entra only; backend `use_azuread_auth = true`);
  - blob versioning and soft delete are on;
  - it has a `CanNotDelete` lock.
- **Where it's built:** a separate root, `bootstrap/state/`, never in `infra/`. The `scripts/preflight.sh` storage check on
  `infra/` and guardrail 16 are unchanged.
- **Running Terraform:** from a GitHub Actions self-hosted runner, a small Linux VM in a tools subnet with no public IP and a
  managed identity, started on demand. Agents may trigger the plan workflow; only Rob runs the apply workflow.
- **Migration:** run `terraform init -migrate-state` from the verified backup, then confirm the plan shows no changes. Keep
  the backup until two plans in a row come back clean.
- **Until then:** local state, a backup before every apply, one Terraform process at a time, and never `-lock=false`.
- **Rejected:**
  - `pg` backend: Postgres stops every night, state would sit alongside app data, and Terraform would still need to run inside the VNet.
  - HCP Terraform: state would leave the tenant.
- **Policy check (Infra, read-only, 2026-11-28): CLEAR.** No Deny policy affects the account, and there are no
  exemptions. Three Modify policies set `publicNetworkAccess=Disabled`, `allowSharedKeyAccess=false` and
  `allowBlobPublicAccess=false`. `bootstrap/state/` must set all three explicitly to avoid plan drift. No policy covers
  blob private endpoints, private DNS zones or resource locks. The full table is on #145.
- **Scheduling:** this doesn't block M7. Building it waits for Rob's go.

### 2026-11-28: M7 plan v2 approved, D1–D9 as recommended (decided by Rob McKenna)
**By:** Rob McKenna (via Coordinator)
**What:** Approved Lead's M7 plan v2 on #8 (issuecomment-7233808038) with every decision at Lead's recommended default:
- **D1:** Admin-only eval API: start (202), list and detail; 409 when busy or a live session is on; 422 for bad input.
- **D2:** New settings: pacer of 40 chat calls/min for retrieval and grading only, never live; run timeout 14400 s; default 1 repeat.
- **D3:** Eval tables store IDs, scores, flags and timings only, no text; not purged.
- **D4:** No Foundry cloud evaluations or datasets.
- **D5:** "Targets met" is fixed before the Azure run. Abstain precision keeps its 95% target and the expected miss (about 0.55–0.67) is reported, not tuned.
- **D6:** Eval returns 409 during a real live session; the eval's own sessions are exempt via a server-side origin flag.
- **D7:** #78 and key-points metrics are out of M7; #117 is a separate PR; the #122 fix doesn't block S8.
- **D8:** The low-support flag is indicator-only.
- **D9:** New baseline on the committed 133 parts; M6 scores are kept as history.
**Also:** #79 closed after the Azure soak passed; #7 (M6) closed.

### 2026-11-28: Coordinator log (Rob McKenna approvals)
- #147 (M7 S1) merged into `squad/m7-eval` as `939fcfe`. Lead approved it after Backend's fix; Tester was locked out.
- §6 `eval_run` gains `progress_done` and `progress_total` (Rob approved; the S1 inbox note is `backend-m7-s1-progress-cols.md`).
- S5 includes Lead's #147 items 1–3: an atomic busy check, stopping a run promptly when another process marks it interrupted, and a clean exit code when the queued→running move fails. Items 4 and 5 are tracked in #148.
- #145: option 1 (a network-isolated, state-only storage account) chosen, and guardrail 8 revised. Details are in #145 issuecomment-7242865582.

### 2026-11-28: M7 S2/S5 merged; Rob's decisions on mock ceiling, item_ids, retention, degraded, margin rule, state RG (decided by Rob McKenna)
- **Merged into `squad/m7-eval`:** #150 (S2) as `66e3efe`, then #151 (S5) as `a2c2e0f`. #149 (guardrail 8) targets `main`, so Rob merges it.
- **Mock confident-wrong ceiling:** on mock, only these items may be confident-wrong: **E-032, E-049, E-059, E-094, E-095, E-101**.
  A mock run passes only if its confident-wrong items are all on that list; any other item fails it. The list does not grow
  without Rob's approval. The Azure target stays 0, and the mock is not tuned to the eval set.
- **§7 `item_ids`:** omitted (absent) means all items; `null` stays invalid. A test checks that clients handle the field
  being absent.
- **Retention (L3):** the `ATTEMPT_RETENTION_DAYS` default changes from 90 to **30** days for the demo; production retention is
  set by the customer's IR/Legal. Code, `infra/app.tf`, §6/§8, `HANDS_ON_LAB.md` and #130 are aligned. Supersedes
  "default 90" in the #34/#52 and #53 entries.
- **`degraded` (transcription renewal failure):** option A. No §7 value, and the state stays internal only (warning log).
  If the iPad or IR console ever shows it, it comes back to Rob for a §7 value.
- **Reverting `FAMILY_MARGIN_PGVECTOR` to 0.02:** option B. Revert only if a confident-wrong on a pgvector part is *caused* by
  the margin. "Caused" means the wrong answer disappears when that item is rerun at the previous margin (0.02).
  This narrows the 2026-11-25 rule ("any confident wrong"). Made precise by rule G below.
- **Terraform state resource group:** a separate group, **`rg-podium-tfstate`** (same subscription, westus3, `CanNotDelete`
  lock), not `rg-podium-demo-ciy9j`. Infra is checking whether the nightly cost automation touches it.
- **Backend's S5 questions, accepted as Security recommended and documented:**
  - an unregistered suite returns 422 `invalid_request`;
  - live sessions that are only `created` block eval runs (D6);
  - CLI `--store` runs don't see live sessions;
  - the per-run timeout keeps counting while a run is paused;
  - item worker threads are non-daemon.
- **Follow-up PR approved:** explicit S2 import in the API, log the exception class only in the start path, skip the rate-limit
  waits in mock, and Retrieval's three S2 notes.

### 2026-11-28T16:40-05:00: Margin revert rule G for S8 (Rob)
**By:** Rob McKenna (via Copilot)
**What:**
- The S8 wrong answer itself is the evidence.
- Rerun the item at margin 0.02 with the same number of repeats S8 used.
- It counts as "caused by the margin" only if no repeat at 0.02 gives a wrong answer; then revert the margin to 0.02. A different wrong answer at 0.02 still counts as wrong.
- If the margin didn't cause it, S8 still fails the Azure target of 0 wrong answers, and the item gets its own root-cause issue. It never passes silently.
- Update the helper and its tests before S8.
- Lead's view on D, E and H is accepted:
  - D: stored as "≤ 6" plus a check that fails any item outside the six.
  - E: §7 says requests may leave `item_ids` out and run summaries return `item_ids: null`.
  - H: the shutdown cancellation is tracked in #154.
**Refs:** #153 (merged into squad/m7-eval as f288551); #154; https://github.com/rob-mckenna/podium-earnings-qa/issues/154#issuecomment-7246140702
**Merged to main:** #149 as f904886, #152 as 2f226cb.

### 2026-11-28T18:27-05:00: Retention applied, #155 merged, S8 report flag, /healthz (Rob)
**By:** Rob McKenna (via Copilot)
**What:**
- **Retention on Azure:** Rob approved the saved plan, and Infra applied it (0 added, 1 changed, 0 destroyed). The App Service reads `ATTEMPT_RETENTION_DAYS=30` and restarted cleanly. The state was backed up first (`terraform.tfstate.pre-152-20261128T213643Z.backup`). #130 is updated.
- **`/healthz` check:** Rob signs in and checks it himself (option 1). `/healthz` stays behind Easy Auth; do not exclude it or make it public.
- **#155 (rule G helper and tests):** Lead approved it, with 1704 passed and 6 xfailed. It merged into `squad/m7-eval` as `88c14fe`.
- **S8 report:** flag every item where reverting to 0.02 turns a wrong answer into a decline (abstain). Rule G counts that abstain as "not wrong", so the flag stops the change in behaviour going unnoticed.
- **Nightly cost automation and `rg-podium-tfstate`:** it is safe, with mitigations (#145 issuecomment-7244748557).
  - Build the state account so it already complies with the storage Modify policies.
  - Run no Terraform between 05:00 and 06:00 UTC.
  - Turn on versioning and soft delete, and keep a local `terraform state pull` copy after each apply. These cover the risk that the subscription is cancelled again.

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
**Amended 2026-11-24:** the `playwright` MCP server is approved for UI checks; see Active Decisions "2026-11-24: Playwright MCP approved for UI checks".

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
