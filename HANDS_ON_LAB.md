# Hands-on lab — Podium: Earnings Call Q&A Assistant

**Duration:** ~90 minutes (deploy 30 · practice 15 · live 20 · evaluation 10 · reuse & clean-up 15)
**Audience:** solution architects, IR technology teams, security reviewers
**You will:** deploy the network-isolated, keyless environment the squad wrote in Terraform; prove nothing is publicly
reachable except the web front end; rehearse executive Q&A; run a simulated live earnings call with an
IR override; and measure accuracy and latency.

> All company names, people and figures in this lab are fictional (Contoso Health, Q4 FY2026).

---

## Architecture at a glance

```
iPad (exec view) ─┐                         ┌─► Foundry resource + project (gpt-5.6-luna, embeddings, Speech) [private]
Laptop (IR)   ────┼─HTTPS─► App Service ────┼─► Azure AI Search (hybrid + semantic)                [private]
                  │   (only public surface) ├─► Azure SQL (approved answers, rules, audit)          [private]
                  │                         ├─► SignalR (server/REST)                               [private]
                  └──── SignalR client ◄────┘   Key Vault                                           [private]
```

Design principle: **retrieve, don't generate.** The model only chooses among approved answers;
the text on screen is always the IR-approved answer.

Foundry uses the current resource model: a **Foundry resource** with a **Foundry project** as its child.
There is no hub, no hub-based project and no storage account.

---

## Module 0 — Prerequisites (10 min)

| Need | Check |
|---|---|
| Azure subscription with Owner (or Contributor + User Access Administrator) | `az account show` |
| Azure CLI 2.70+ , Terraform 1.9+ | `az version`, `terraform version` |
| Git, `zip`, `curl` | |
| Model quota in your region for `gpt-5.6-luna` and `text-embedding-3-small` (Global Standard) | `./scripts/preflight.sh` |
| iPad or second browser window for the executive view | |

```bash
git clone <your-podium-repo> && cd podium      # the repo the squad built (M2 merged: infra/ exists)
./scripts/preflight.sh <subscription-id> eastus2
```

✅ **Checkpoint:** preflight shows all tools ok, providers registered, both models listed for your region,
"no storage accounts", "no hub resources", and your public IP.

---

## Module 1 — Deploy the isolated environment (25 min)

The Terraform in `infra/` was written by the squad (milestone M2) to `SQUAD_BOOTSTRAP.md` §9. You deploy it.

1. Configure variables:
   ```bash
   cd infra
   cp terraform.tfvars.example terraform.tfvars
   ```
   Set `subscription_id`, `allowed_ip_cidrs = ["<your-ip>/32", "<ipad-hotspot-ip>/32"]`, and any tags
   your subscription policy requires.
2. Deploy:
   ```bash
   terraform init
   terraform plan -out tfplan
   terraform apply tfplan
   terraform output
   ```
3. While it deploys (~15–25 min), review `infra/README.md` and note:
   - Foundry is a **Foundry resource + Foundry project** (`Microsoft.CognitiveServices/accounts/projects`) — no hub;
   - every backing service has public network access **disabled** and keys **disabled**;
   - the app reaches them via VNet integration → private endpoints → private DNS;
   - **no storage account** is created (output `storage_accounts_created = 0`).

✅ **Checkpoint:** `terraform output app_url` returns a URL; `private_endpoint_ips` lists 5 private IPs
(foundry, search, sql, keyvault, signalr).

---

## Module 2 — Prove the isolation (10 min)

Run these from your laptop (outside the VNet):

```bash
RG=$(terraform output -raw resource_group)
SEARCH=$(terraform output -raw search_service)

# 1. Data planes are not reachable from the internet
curl -s -o /dev/null -w "%{http_code}\n" "https://$SEARCH.search.windows.net/indexes?api-version=2024-07-01"   # expect 403

# 2. Public access is disabled on every service
az resource list -g "$RG" --query "[].{name:name, type:type}" -o table
az search service show -g "$RG" -n "$SEARCH" --query publicNetworkAccess -o tsv                                 # Disabled
az sql server show -g "$RG" -n "$(terraform output -raw sql_server_fqdn | cut -d. -f1)" --query publicNetworkAccess -o tsv   # Disabled

# 3. No storage accounts
az storage account list -g "$RG" -o tsv | wc -l                                                                  # 0

# 4. Foundry project, not a hub
FOUNDRY=$(terraform output -raw foundry_account)
az resource list -g "$RG" --resource-type Microsoft.MachineLearningServices/workspaces -o tsv | wc -l             # 0 (no hub)
az rest --method get --url "https://management.azure.com$(az cognitiveservices account show -g "$RG" -n "$FOUNDRY" --query id -o tsv)/projects?api-version=2025-06-01" --query "value[].name" -o tsv   # the Podium project
```

In the Azure portal, open the Search service → **Search explorer**. It fails — the portal runs from your
browser, which is outside the network. That is the point.

✅ **Checkpoint:** 403 from Search, `Disabled` for public access, 0 storage accounts, 0 hubs, 1 Foundry project.

---

## Module 3 — Deploy the app and seed the data (10 min)

```bash
cd ..
./scripts/package-app.sh          # written by the squad in M2
```

The app seeds itself on first start **from inside the VNet** (SQL schema, Search index, 150 question
variants with vectors, 30 approved answers, 6 IR rules). Then open:

| Page | URL | Who |
|---|---|---|
| Home | `<app_url>/` | Everyone |
| Practice | `<app_url>/practice.html` | Executive |
| Executive live view | `<app_url>/exec.html` | Executive (iPad) |
| IR console | `<app_url>/ir.html` | IR lead (laptop) |
| Admin | `<app_url>/admin.html` | Presenter |

On **Admin**, click **Readiness** and **Network diagnostics**.

✅ **Checkpoint:** Readiness is green for Search, SQL, Foundry and SignalR. Network diagnostics shows every
dependency host resolving to a `10.40.1.x` address with `private: true` — the same IPs as
`terraform output private_endpoint_ips`.

---

## Module 4 — Practice mode (15 min)

Open **Practice**. Ask each question and compare with the expected result.

| # | Ask exactly | Expected | What it shows |
|---|---|---|---|
| 4.1 | `Where do you see adjusted earnings per share landing in 2027?` | **FQ-001** FY2027 EPS guidance, high confidence | Semantic match to an approved answer |
| 4.2 | `Was the 88.9 MBR a surprise or in line with plan?` | **FQ-003** Medical cost trend | Paraphrase never seen in the index |
| 4.3 | `Are you looking to sell the retail business?` | **FQ-R01** redirect, badge **Deterministic · RULE-01** | IR rule fires before any AI call |
| 4.4 | `How is January tracking on utilization?` | **FQ-R05** redirect, **RULE-05** | Quiet-period protection |
| 4.5 | `What is your international expansion strategy in Europe?` | **Abstain** — "No approved answer — IR alerted" | The system refuses to guess |
| 4.6 | `Two quick ones on capital - how much buyback is in the guide, and does that change your path to three times leverage?` | **FQ-013** first, **FQ-015** in alternatives | Multi-part question handling |

For each result, expand **Timings** and note `total_ms`. Then confirm that the answer text exactly
matches `approved_answer` for that ID in `data/focus_questions.json`.

**Try it yourself:** speak question 4.2 using the microphone button. Speech-to-text runs server-side
through the private endpoint.

✅ **Checkpoint:** 6/6 expected outcomes; no answer text differs from the approved text.

---

## Module 5 — Live earnings call simulation (20 min)

Setup: **IR console** on the laptop, **Executive view** on the iPad (or a second window).

1. In the IR console, create a session: **Simulation → Rehearsal A – core topics**, gate **IR**.
   On the iPad, join the same session code.
2. Click **Start**. Watch the transcript stream word by word, candidates re-rank as the analyst speaks,
   and a proposal appear when the question ends.
3. For each question, click **Confirm**. The executive view updates almost instantly (SignalR push —
   no polling).
4. **Override drill** (question 2, medical cost): instead of confirming FQ-003, pick **FQ-005** (MA margin
   recovery) and click **Override**. The iPad switches immediately. Click **Override** again back to FQ-003.
5. Run **Rehearsal B – curveballs**:
   - Sale-of-clinics rumor → **FQ-R01** proposed as deterministic (rule fires mid-sentence);
   - "Europe" question → **Abstain**; click **Clear** so the executive sees "Take offline".
6. Open **Admin → Audit log**: every confirm/override/clear is recorded with who, when, from → to and
   latency.

| Measure | Target |
|---|---|
| First candidate after analyst starts speaking | < 2 s |
| Proposal after question ends | < 1.5 s |
| IR click → iPad update | < 300 ms |

✅ **Checkpoint:** 15 questions processed, overrides reflected on the iPad, audit log complete.

---

## Module 6 — Evaluation (10 min)

**Admin → Run evaluation** (70 held-out questions in `data/eval_set.jsonl`).

| Metric | Target |
|---|---|
| Top-1 accuracy (paraphrase + multi-part) | ≥ 90% |
| Abstain precision (never answers an out-of-scope item) | 100% |
| Redirect recall | 100% |
| p95 practice latency | < 2.5 s |

Then change `MATCH_CONFIDENCE_THRESHOLD` (App Service → Environment variables) to `0.50` and re-run.
Discuss: accuracy may rise, but does abstain precision drop? This is the governance trade-off IR owns.
Set it back to `0.70`.

Open **Application Insights → Transaction search** and follow one `practice.ask` request across
rules → embed → search → classify → SQL spans.

✅ **Checkpoint:** targets met at 0.70; you can explain the threshold trade-off.

---

## Module 7 — Reuse in another environment (5 min)

The squad's Terraform deploys into a landing zone by changing only variables (names fixed in §9.3 of the bootstrap):

```hcl
existing_vnet_id              = "/subscriptions/.../virtualNetworks/<spoke>"
create_private_dns_zones      = false
existing_private_dns_zone_ids = { search = ".../privatelink.search.windows.net", ... }
route_all_outbound_through_vnet = true
entra_auth_client_id          = "<app-registration-client-id>"
```

Replace `data/` with real IR-approved content (same schema) and re-run seed. No code changes.

---

## Module 8 — Clean up (5 min)

```bash
cd infra && terraform destroy
```

---

## 10-minute demo talk track

| Min | Show | Say |
|---|---|---|
| 0–1 | Architecture slide / Admin → Network diagnostics | "Everything except the web front end is private and keyless — and there isn't a single storage account." |
| 1–4 | Practice 4.1, 4.2, 4.3, 4.5 | "It matches meaning, not keywords. Rules fire before AI. When it's not sure, it says so." |
| 4–8 | Live Rehearsal A (2 questions) + override drill | "IR stays in control: the executive sees only what IR confirms, in under a second." |
| 8–9 | Rehearsal B rumor question | "Disclosure rules trigger mid-sentence, deterministically." |
| 9–10 | Evaluation results + audit log | "Accuracy, abstention and latency are measured, and every decision is auditable." |

---

## Troubleshooting

| Symptom | Fix |
|---|---|
| `terraform apply` fails on a model deployment | Region/quota: change `location` or `chat_model`/`embedding_model` in tfvars; rerun preflight |
| Plan or apply errors in `infra/` | Paste the error into the Squad session with the "terraform plan" follow-up prompt in `KICKOFF_PROMPT.md`; the Infra member fixes it |
| Someone suggests creating a hub to "unlock" a Foundry feature | Don't: hubs are the legacy model and bring a storage account the policy blocks. Use the Foundry project; record any real gap in `.squad/decisions.md` |
| Policy denial during apply | Read the denied policy name in the error; add required `tags`, or set the matching variable (e.g., `signalr_allow_public_client_connections = false` + `LIVE_TRANSPORT=websocket`) |
| App 403 from your iPad | Add the iPad's public IP to `allowed_ip_cidrs`, `terraform apply` |
| Readiness red for SQL right after deploy | Role/identity propagation: wait 5 minutes, restart the app |
| Diagnostics shows a public IP for a host | Private DNS zone link missing (BYO VNet): link the zone to the VNet or fix `existing_private_dns_zone_ids` |
| Live view not updating | Check `LIVE_TRANSPORT`; corporate proxies may block WebSockets — use a hotspot |
| Need to inspect Search/SQL data directly | By design you can't from a laptop; use the app's Admin pages, or add a jumpbox/Bastion in `snet-ops` |
