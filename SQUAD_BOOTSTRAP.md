# SQUAD_BOOTSTRAP.md — Podium: Earnings Call Q&A Assistant (POC)

> Read this file completely before proposing a plan. It is the source of truth for scope,
> architecture, contracts and guardrails. Record any deviation in `.squad/decisions.md`
> with a rationale **before** acting on it.

---

## 1. Mission

Build **Podium**, a lightweight, easily demoable proof of concept that helps executives prepare for
and run the Q&A portion of a quarterly earnings call.

Podium does **not** write answers. It **recognises** which IR-approved answer an analyst's question
maps to and shows that approved text verbatim — or deterministically redirects, or abstains.

Two modes share one retrieval core:

| Mode | User | What happens |
|---|---|---|
| **Practice** | Executive (iPad or browser) | Type or speak a question → top match + alternatives + confidence, approved answer shown verbatim |
| **Live** | IR lead (laptop console) + Executive (iPad view) | Streaming transcript of the analyst's question → progressively ranked candidates → IR confirms/overrides → executive view updates in real time |

The demo company, people and numbers are **fictional** (Contoso Health, Q4 FY2026). Data lives in `data/`.

---

## 2. Non-negotiables (guardrails)

1. **Retrieve, don't generate.** The LLM may only classify/re-rank among candidate IDs returned by
   search and must return structured JSON (`focus_question_id | null`, `confidence`, `rationale`).
   The answer text shown to a user ALWAYS comes from SQL by ID. Never display model-written prose as an answer.
2. **Deterministic IR rules run first.** `ir_rules.json` keyword rules are evaluated before retrieval.
   A rule hit returns its redirect focus question with `rule_id` and `deterministic: true`. No LLM call.
3. **Abstain explicitly.** Below `MATCH_CONFIDENCE_THRESHOLD` (default 0.70), or when the model returns
   `null`, the response is `abstained: true` — "No approved answer — IR alerted". Never guess.
4. **Keyless and private.** Use `DefaultAzureCredential` (user-assigned identity via `AZURE_CLIENT_ID`).
   No API keys, connection strings with secrets, or SAS tokens anywhere. All backing services are reached
   over private endpoints.
5. **No storage accounts.** Do not add any feature that needs an Azure Storage account
   (blob indexers, Functions, Agent Service standard setup, Bicep/ARM deployment scripts,
   a blob Terraform backend). Subscription policy disables public access on storage.
6. **Foundry projects only — never hubs.** Use the current Microsoft Foundry resource model: one
   **Foundry resource** (`Microsoft.CognitiveServices/accounts`, kind `AIServices`, project management
   enabled) with a **Foundry project** as its child (`Microsoft.CognitiveServices/accounts/projects`).
   Do **not** create or reference hub-based projects: no `Microsoft.MachineLearningServices/workspaces`
   (kind `Hub` or `Project`), no `azurerm_ai_foundry` / `azurerm_ai_foundry_project`, no
   `azurerm_machine_learning_workspace`, no `azure-ai-ml` SDK, no project connection strings. See §3.
7. **No Foundry Agent Service, no multi-agent runtime** in the app. This is a fixed, testable pipeline.
8. **Synthetic data only.** Never add real company names, real people, or real financials. Keep all
   copy generic ("the company", "Contoso Health").
9. **The squad writes the Terraform; humans deploy it.** Agents author everything in `infra/` (§9) and
   may run `terraform init -backend=false`, `terraform fmt`, `terraform validate` and (if installed)
   `tflint`/`checkov`. `terraform plan` only when the human asks. Agents **never** run `terraform apply`,
   `terraform destroy`, or any `az` command that changes Azure.
10. **Offline-first developer loop.** `MOCK_AZURE=true` must run the whole app locally with no Azure
   access (in-memory store, lexical search, rule-based classifier, text-only live simulation) so tests
   and rehearsals never depend on the cloud.
11. **Human approval gates.** Open a PR per milestone; the human reviews and merges. Log decisions.

---

## 3. Architecture

```mermaid
flowchart LR
  subgraph Clients
    EX[Executive view<br/>iPad Safari]
    IR[IR console<br/>laptop]
  end
  subgraph Public[Only public surface]
    APP[App Service<br/>FastAPI + static UI<br/>IP allow-list / Entra]
  end
  subgraph VNet[VNet - private endpoints]
    FDY[Foundry resource + Foundry project<br/>gpt-5.6-luna, text-embedding-3-small,<br/>Speech - no hub]
    SRCH[Azure AI Search<br/>hybrid + semantic]
    SQL[(Azure SQL<br/>approved answers, rules,<br/>audit log)]
    SIG[SignalR<br/>server/REST private]
    KV[Key Vault]
  end
  EX -- HTTPS --> APP
  IR -- HTTPS --> APP
  APP -- VNet integration --> FDY & SRCH & SQL & SIG
  SIG -. client connections .-> EX & IR
```

### Microsoft Foundry resource model (no hubs)

| Layer | Use | Resource type |
|---|---|---|
| **Foundry resource** | Model deployments (`gpt-5.6-luna`, `text-embedding-3-small`), Speech, networking, RBAC, private endpoint | `Microsoft.CognitiveServices/accounts` — kind `AIServices`, `allowProjectManagement: true`, custom subdomain, managed identity, public access + local auth disabled |
| **Foundry project** | Evaluations, tracing and project-scoped access for Podium | `Microsoft.CognitiveServices/accounts/projects` (child of the resource; needs no storage account or Key Vault) |
| ~~Hub / hub-based project~~ | **Not used** — legacy model built on Azure Machine Learning workspaces that also provisions storage and Key Vault | ~~`Microsoft.MachineLearningServices/workspaces`~~ |

Endpoints the app uses (all resolve to the resource's private endpoint):

- Models: `https://<resource>.openai.azure.com/openai/v1/` (OpenAI v1 API, Entra token, scope
  `https://cognitiveservices.azure.com/.default`) — `AZURE_OPENAI_ENDPOINT`.
- Project: `https://<resource>.services.ai.azure.com/api/projects/<project>` — `FOUNDRY_PROJECT_ENDPOINT`,
  used with the current Foundry SDK (`azure-ai-projects` 2.x, `AIProjectClient(endpoint=..., credential=...)`)
  for evaluations/tracing only. Never use the hub-era `from_connection_string` pattern.
- Speech: the resource's custom-domain endpoint — `FOUNDRY_ACCOUNT_ENDPOINT` (below).

Use the **new Foundry portal** (not "Foundry (classic)") when browsing the project; with public access
disabled the portal works only from a network path into the VNet, which is expected.

### Matching pipeline (shared by both modes)

```
question text
  └─► normalise (lowercase, strip filler: "thanks for taking the question", "good morning", ...)
       └─► IR rules (keywords, lowest priority number wins) ──hit──► redirect FQ-Rxx  (deterministic)
            └─miss─► embed (text-embedding-3-small)
                 └─► Azure AI Search hybrid (BM25 + vector) + semantic ranker, top 10 variants
                      └─► aggregate by focus_question_id (max score), keep top 5 candidates
                           └─► LLM classify/re-rank (gpt-5.6-luna, JSON schema, candidates only)
                                └─► confidence >= threshold ? answer from SQL by ID : abstain
```

Return per-stage timings (`rules_ms`, `embed_ms`, `search_ms`, `llm_ms`, `sql_ms`, `total_ms`).

### Live mode

- **Audio paths:** (a) browser microphone → AudioWorklet 16 kHz mono PCM → WebSocket `/ws/audio` →
  Speech SDK `PushAudioInputStream` (server side, via the Foundry resource's private endpoint);
  (b) **simulation** → `live_simulation_script.json` replayed as progressive partial transcripts at the
  script's words-per-second (no audio; the reliable demo path).
- **Progressive matching:** on partial transcripts (debounce ~600 ms or every 6 new words) run rules +
  search only and emit `candidates.updated`; on the final utterance run the full pipeline and emit
  `answer.proposed`.
- **IR gate (default):** the executive view shows a proposal only after IR clicks **Confirm** or
  **Override** (`answer.pinned`). An `auto` session flag may push high-confidence proposals directly.
- **Transport abstraction:** `LIVE_TRANSPORT=signalr | websocket | memory`.
  - `signalr`: Azure SignalR **Serverless** via REST with Entra (scope `https://signalr.azure.com/.default`).
    `POST {endpoint}/api/hubs/{hub}/:generateToken?userId=...` (api-version `2022-11-01`) mints the client
    token returned by `GET /api/live/negotiate`; broadcast with `POST /api/hubs/{hub}/groups/{session}/:send`.
    Browsers use the `@microsoft/signalr` client (vendor the minified file under `app/static/vendor/`).
  - `websocket`: App Service native WebSockets fallback (single instance).
  - `memory`: tests / `MOCK_AZURE`.
- **Events:** `transcript.partial`, `transcript.final`, `candidates.updated`, `answer.proposed`,
  `answer.pinned`, `session.state`. Every event carries `session_id`, `seq`, `ts`.
- **Audit:** every confirm/override is written to SQL `override_log` (who, when, from_id, to_id, latency).

### Speech with Entra auth on a private, custom-domain resource

Use the Foundry resource's custom-domain endpoint (`FOUNDRY_ACCOUNT_ENDPOINT`). Prefer the Speech SDK's
token-credential constructor if the installed SDK supports it; otherwise use the documented
Entra token format `aad#{SPEECH_RESOURCE_ID}#{access_token}` (scope
`https://cognitiveservices.azure.com/.default`) with the custom-domain endpoint. Refresh before expiry.
Never use region-only endpoints (they bypass the private endpoint).

---

## 4. Repository layout (target)

```
.
├── SQUAD_BOOTSTRAP.md          # this file
├── KICKOFF_PROMPT.md
├── HANDS_ON_LAB.md             # demo lab (keep in sync with the app)
├── README.md
├── data/                       # synthetic data (read-only for agents unless asked)
├── infra/                      # Terraform — written by the squad (see §9)
├── scripts/                    # preflight.sh (provided); package-app.sh, run-local.sh, run-eval.sh (squad)
├── app/
│   ├── main.py                 # FastAPI app object `app` (startup cmd: uvicorn app.main:app)
│   ├── config.py               # pydantic-settings; reads env vars in §8
│   ├── pipeline/               # normalise.py, rules.py, retrieve.py, classify.py, matcher.py
│   ├── adapters/               # azure + mock implementations behind Protocols
│   │   ├── search_azure.py / search_mock.py
│   │   ├── store_sql.py / store_memory.py
│   │   ├── llm_foundry.py / llm_mock.py
│   │   ├── speech_azure.py
│   │   └── transport_signalr.py / transport_ws.py / transport_memory.py
│   ├── seed.py                 # idempotent: create SQL schema + Search index, load data/
│   ├── eval.py                 # runs eval_set.jsonl, returns metrics
│   ├── diag.py                 # /api/diag/network: DNS -> private IP proof
│   └── static/                 # index.html, practice.html, exec.html, ir.html, admin.html, css, js, vendor/
├── tests/                      # pytest; all run with MOCK_AZURE=true
└── requirements.txt
```

---

## 5. Tech stack

- Python 3.12, FastAPI, Uvicorn (single process — live session state is in memory for the POC).
- `azure-identity`, `openai` (OpenAI v1 client against the Foundry resource's `/openai/v1/` endpoint with an
  Entra bearer-token provider), `azure-ai-projects` 2.x (project endpoint; evaluations/tracing only),
  `azure-search-documents`,
  `mssql-python` (Entra `ActiveDirectoryDefault`/MSI; fall back to `pyodbc` + ODBC Driver 18 if needed),
  `azure-cognitiveservices-speech`, `httpx`, `azure-monitor-opentelemetry`, `pydantic-settings`.
- Front end: plain HTML/CSS/vanilla JS, **no build step**. iPad-first: large type, high contrast,
  44 px touch targets, landscape layout, works in Safari. Dark navy + Microsoft-blue palette
  (`#0B1F3A`, `#0078D4`, accent `#50E6FF`).
- Tests: `pytest`, `httpx` test client. Lint: `ruff`.
- Pin exact versions in `requirements.txt`; verify each package's current API before coding.

---

## 6. Data model

**Azure SQL (authoritative)**

| Table | Key columns |
|---|---|
| `executive` | `id`, `name`, `title` |
| `focus_question` | `id`, `type` (standard/redirect), `topic`, `segment`, `owner_executive_id`, `canonical_question`, `approved_answer`, `key_points_json`, `disclosure_status`, `version`, `approved_by`, `approved_on` |
| `question_variant` | `variant_id`, `focus_question_id`, `text`, `source` |
| `ir_rule` | `id`, `name`, `action`, `redirect_to`, `priority`, `keywords_json` |
| `match_log` | `id`, `ts`, `mode`, `session_id`, `question`, `result_id`, `abstained`, `rule_id`, `confidence`, `timings_json` |
| `override_log` | `id`, `ts`, `session_id`, `actor`, `from_id`, `to_id`, `action` (confirm/override/clear) |

**Azure AI Search index `focus-questions`** (one document per variant)

| Field | Type | Notes |
|---|---|---|
| `id` | string key | variant_id |
| `focus_question_id` | string, filterable, facetable | |
| `text` | string, searchable (en.microsoft) | variant phrasing |
| `topic`, `segment` | string, searchable, filterable | |
| `type` | string, filterable | standard / redirect |
| `text_vector` | Collection(Single), dims = `EMBEDDING_DIMENSIONS`, HNSW | pushed by the app |

Semantic configuration: title = `topic`, content = `text`. **Never** store `approved_answer` in Search.

---

## 7. API contract

| Method | Path | Purpose |
|---|---|---|
| GET | `/healthz` | Liveness (no dependencies) |
| GET | `/readyz` | Checks Search, SQL, Foundry, SignalR; returns per-dependency status + latency |
| GET | `/api/diag/network` | For each dependency host: resolved IPs + `private: true/false` |
| POST | `/api/admin/seed` | Idempotent schema + index + data load (also runs on startup if `SEED_ON_STARTUP=true` and index is empty) |
| GET | `/api/focus-questions` | List (id, topic, owner, type) |
| POST | `/api/practice/ask` | `{question, executive_id?}` → `MatchResult` |
| GET | `/api/live/negotiate` | SignalR client URL + access token (or WS URL) for `session_id` + role |
| POST | `/api/live/sessions` | Create session `{mode: "simulation"|"microphone", script_id?, gate: "ir"|"auto"}` |
| POST | `/api/live/sessions/{id}/start` / `stop` | Control simulation |
| POST | `/api/live/sessions/{id}/pin` | IR confirm/override `{focus_question_id, action}` |
| WS | `/ws/audio?session_id=` | Microphone PCM stream |
| WS | `/ws/live?session_id=&role=` | Fallback transport |
| POST | `/api/eval/run` | Runs `eval_set.jsonl`; returns metrics + per-item results |

`MatchResult`:
```json
{
  "question": "...",
  "abstained": false,
  "deterministic": false,
  "rule_id": null,
  "match": {"focus_question_id": "FQ-003", "topic": "...", "owner": "Elena Ortiz",
            "approved_answer": "...", "key_points": ["..."], "confidence": 0.91,
            "rationale": "short model rationale (never shown as an answer)"},
  "alternatives": [{"focus_question_id": "FQ-005", "topic": "...", "score": 0.62}],
  "timings": {"rules_ms": 1, "embed_ms": 80, "search_ms": 120, "llm_ms": 650, "sql_ms": 15, "total_ms": 880}
}
```

## 8. Configuration (env vars — set on App Service by the squad's Terraform)

`AZURE_CLIENT_ID`, `AZURE_TENANT_ID`, `FOUNDRY_ACCOUNT_ENDPOINT`, `AZURE_OPENAI_ENDPOINT`,
`FOUNDRY_PROJECT_ENDPOINT`, `CHAT_DEPLOYMENT`, `EMBEDDING_DEPLOYMENT`, `EMBEDDING_DIMENSIONS`,
`SPEECH_REGION`, `SPEECH_RESOURCE_ID`, `SEARCH_ENDPOINT`, `SEARCH_INDEX`, `SQL_SERVER`, `SQL_DATABASE`,
`LIVE_TRANSPORT`, `SIGNALR_ENDPOINT`, `SIGNALR_HUB`, `SEED_ON_STARTUP`, `MATCH_CONFIDENCE_THRESHOLD`,
`MOCK_AZURE`, `APPLICATIONINSIGHTS_CONNECTION_STRING`, `OTEL_SERVICE_NAME`.
Provide `.env.example` for local mock mode. Never commit `.env`.

---

## 9. Infrastructure (Terraform — the squad writes it)

`infra/` starts empty. The **Infra** member writes it to the requirements below; the **Security reviewer**
approves the PR; the **human** runs `plan` and `apply`. The app and the hands-on lab depend on the exact
variable and output names listed here, so keep them.

### 9.1 Providers and conventions

- Terraform ≥ 1.9. `hashicorp/azurerm` at a current release that includes `azurerm_cognitive_account_project`
  (check the registry for the latest stable major before pinning); `Azure/azapi` only for settings azurerm
  cannot express; `hashicorp/random` for a name suffix.
- **Local state** by default (`.gitignore` state, `.terraform/`, `*.tfvars`). Document options that respect
  the storage policy: a storage backend reached over a private endpoint from inside the network, or
  HCP Terraform. Never create a storage account for state.
- Files: `providers.tf`, `variables.tf`, `main.tf`, `network.tf`, `ai.tf`, `data.tf`, `app.tf`, `rbac.tf`,
  `outputs.tf`, `terraform.tfvars.example`, `README.md`.
- Names: `<name_prefix>-<environment>-<suffix>` (lowercase; respect each service's length rules). Every
  resource gets `tags`.

### 9.2 Resources and required posture

| Resource | Requirements |
|---|---|
| Resource group | One per deployment |
| **Foundry resource** | `azurerm_cognitive_account`: kind `AIServices`, SKU `S0`, `project_management_enabled = true`, `custom_subdomain_name`, system-assigned identity, `public_network_access_enabled = false`, `local_auth_enabled = false`, network ACL default `Deny` |
| **Foundry project** | `azurerm_cognitive_account_project` under the Foundry resource (display name "Podium earnings Q&A"). **No hub**, no `azurerm_ai_foundry*`, no `Microsoft.MachineLearningServices/*` |
| Model deployments | `azurerm_cognitive_deployment` on the Foundry resource: chat `gpt-5.6-luna` (version `2026-07-09`) and embeddings `text-embedding-3-small` (version `1`), SKU `GlobalStandard`; model name/version/capacity are variables; create them **sequentially** (`depends_on`), the service rejects concurrent deployment writes |
| Azure AI Search | Basic SKU, semantic ranker `free`, `public_network_access_enabled = false`, `local_authentication_enabled = false` (Entra only) |
| Azure SQL | Logical server with **Entra-only** auth and public access disabled; the app's user-assigned identity is the Entra admin (so the app creates its own schema); database S0 |
| Azure SignalR (`enable_live_mode`) | Standard_S1, **Serverless** mode, local auth disabled; network ACL: private endpoint allows server connections, REST and client; public endpoint allows **client connections only** when `signalr_allow_public_client_connections = true` (browser clients), otherwise deny all |
| Key Vault (`enable_key_vault`) | RBAC authorization, purge protection, 7-day soft-delete, public access disabled (reserved for production; the POC is keyless) |
| App Service | Linux plan (default B2), Python 3.12, startup `uvicorn app.main:app --host 0.0.0.0 --port 8000`, HTTPS only, WebSockets on, FTP/basic-auth publishing off, user-assigned identity, regional VNet integration, `vnet_route_all_enabled = var.route_all_outbound_through_vnet` (default `false` so the build can reach PyPI without a NAT gateway), inbound IP allow-list from `allowed_ip_cidrs`, optional Entra sign-in (Easy Auth) when `entra_auth_client_id` is set, all §8 env vars set |
| Network | VNet with three subnets — `snet-app` (delegated to `Microsoft.Web/serverFarms`), `snet-private-endpoints`, `snet-ops` (reserved for an optional jumpbox) — plus an NSG; or bring your own via `existing_vnet_id` |
| Private endpoints | Foundry resource (`account`), Search (`searchService`), SQL (`sqlServer`), Key Vault (`vault`), SignalR (`signalr`) |
| Private DNS zones | `privatelink.cognitiveservices.azure.com`, `privatelink.openai.azure.com`, `privatelink.services.ai.azure.com` (all three on the Foundry endpoint), `privatelink.search.windows.net`, `privatelink.database.windows.net`, `privatelink.vaultcore.azure.net`, `privatelink.service.signalr.net` — created and linked unless `create_private_dns_zones = false`, then use `existing_private_dns_zone_ids` |
| Monitoring | Log Analytics workspace + workspace-based Application Insights |
| Identity + RBAC | One user-assigned identity for the app. App roles: Foundry resource → `Cognitive Services OpenAI User`, `Cognitive Services Speech User`, `Foundry User` (formerly `Azure AI User` — use the role definition ID if the new name has not reached your tenant); Search → `Search Index Data Contributor`, `Search Service Contributor`; SignalR → `SignalR REST API Owner`; Key Vault → `Key Vault Secrets User`. Deployer: `Foundry User` on the resource, `Key Vault Administrator` |

**Zero storage accounts.** Nothing in `infra/` may create or require one.

### 9.3 Variables (keep these names)

`subscription_id`, `location` (default `eastus2`), `name_prefix` (default `podium`), `environment` (default
`demo`), `tags`, `vnet_address_space`, `subnet_cidrs`, `existing_vnet_id`, `create_private_dns_zones`,
`existing_private_dns_zone_ids`, `route_all_outbound_through_vnet`, `allowed_ip_cidrs`,
`entra_auth_client_id`, `app_service_sku`, `python_version`, `search_sku`, `sql_database_sku`,
`enable_live_mode`, `signalr_allow_public_client_connections`, `enable_key_vault`, `chat_model`,
`embedding_model` (objects: name, version, sku, capacity; embedding also `dimensions` = 1536).

### 9.4 Outputs (keep these names — the lab uses them)

`resource_group`, `app_name`, `app_url`, `foundry_account`, `foundry_project`, `foundry_project_endpoint`,
`search_service`, `sql_server_fqdn`, `signalr_hostname`, `private_endpoint_ips` (map: foundry, search, sql,
keyvault, signalr), `storage_accounts_created` (always `0`), `deploy_command`.

### 9.5 Definition of done for `infra/`

1. `terraform fmt -check` and `terraform validate` pass.
2. Static checks pass (add them to `scripts/preflight.sh` and CI):
   `grep -RE --include="*.tf" "azurerm_storage_account|Microsoft.Storage/storageAccounts" infra/` → no hits;
   `grep -RE --include="*.tf" "azurerm_ai_foundry|machine_learning_workspace|MachineLearningServices" infra/` → no hits.
3. Every data-plane service has public access disabled and key/local auth disabled.
4. `infra/README.md` covers deploy, outputs, bring-your-own VNet/DNS, remote-state options, policy notes
   (if a policy denies public SignalR, set `signalr_allow_public_client_connections = false` and use
   `LIVE_TRANSPORT=websocket`), and destroy (Key Vault purge protection keeps the name for 7 days).
5. `scripts/package-app.sh` zips `app/`, `data/`, `requirements.txt` and runs Entra-authenticated
   `az webapp deploy --type zip` using the Terraform outputs (no storage account, no publishing credentials).
6. The human's `terraform plan` shows no policy denials; any change to names, SKUs or network posture has a
   decision entry and human approval.

---

## 10. Milestones and acceptance criteria

| # | Milestone | Done when |
|---|---|---|
| M0 | Scaffold + mock mode | Repo layout, config, adapters with Protocols, `MOCK_AZURE=true` app starts, `/healthz`, CI-style `pytest` + `ruff` pass |
| M1 | Practice mode | `/api/practice/ask` + `practice.html`; all 4 behaviours in `data/README.md` demonstrable in mock mode |
| M2 | Infrastructure (Terraform) — *can run in parallel with M0/M1* | `infra/` meets every requirement in §9; `fmt`/`validate` clean; static checks pass (no storage accounts, no hub resources); `infra/README.md` and `scripts/package-app.sh` written; human runs `plan` + `apply` successfully |
| M3 | Azure adapters + seed | Search/SQL/Foundry adapters, `seed.py` idempotent, `/readyz`, `/api/diag/network` shows private IPs when deployed |
| M4 | Evaluation | `/api/eval/run` + admin page: top-1 accuracy, abstain precision, redirect recall, p50/p95 latency; meets targets in `data/README.md` on Azure |
| M5 | Live mode | Simulation path end-to-end (IR console + exec view, confirm/override, audit log) over `signalr` and `websocket`; microphone path working in Chrome and Safari |
| M6 | Polish + lab | Visual polish for iPad, `HANDS_ON_LAB.md` steps verified against the running app and the deployed infra, `scripts/run-local.sh`, `scripts/run-eval.sh`, README updated |

Each milestone = one PR with: summary, screenshots/GIF of UI changes, test results, eval results (M3+),
and an updated decisions log.

---

## 11. Suggested team and models

| Role | Focus | Model (GitHub Copilot CLI) |
|---|---|---|
| Lead / Architect | Plan, contracts, reviews, decisions | Claude Opus 5.5 |
| Backend | FastAPI, pipeline, Azure adapters, seed | Claude Sonnet 5.5 |
| Frontend | iPad-first UI, live views, microphone capture | Claude Sonnet 5.5 |
| Infra | Authors all Terraform (§9), `infra/README.md`, `package-app.sh`; keeps preflight in sync | Claude Sonnet 5.5 |
| Tester / Eval | pytest, eval harness, latency checks | GPT-5.3-Codex (cross-family second opinion) |
| Security reviewer | Keyless, private, no storage, no hubs — guardrails 1–9; reviews every infra PR | Claude Opus 5.5 |
| Scribe | Logs, decisions | Claude Haiku 5.5 |

Keep the team small (5–7). Do not use preview/evaluation models for this work.

---

## 12. Working agreements

- Small PRs, one milestone each; branch `squad/m<N>-<slug>`.
- Tests first for the pipeline (rules, aggregation, threshold/abstain, JSON-schema parsing).
- Every external call has a timeout, a retry with jitter (max 2), and emits an OpenTelemetry span.
- Log questions and results to `match_log`; never log tokens or credentials.
- Prefer boring, well-documented SDK calls; verify current SDK signatures before use.
- If blocked by Azure access, continue in mock mode and record the blocker in `.squad/decisions.md`.

## 13. Out of scope (POC)

Multi-tenant auth, Entra role-based authoring UI for IR content, Teams/Copilot integration, speaker
diarization tuning, multi-instance scale-out, disaster recovery, production change control for answers.
