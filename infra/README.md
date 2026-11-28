# Podium infrastructure (Terraform)

This folder deploys the Podium demo to one resource group, following `SQUAD_BOOTSTRAP.md` §9. It creates:

- a Foundry resource and a Foundry project (no hub);
- the model deployments;
- Azure AI Search;
- PostgreSQL Flexible Server;
- a Linux App Service with Easy Auth;
- an optional Key Vault;
- the network: a VNet, private endpoints and private DNS;
- monitoring: Log Analytics, Application Insights and an Azure Monitor Private Link Scope (AMPLS).

The design has these properties:

- **Keyless.** Every data plane, including Log Analytics and Application Insights, has local or key auth
  disabled. The app uses only its system-assigned identity, also for telemetry (`Monitoring Metrics Publisher`
  on Application Insights). The Application Insights connection string is an endpoint and resource identifier,
  not a credential: with local auth off, ingestion without an Entra token is rejected.
- **Private.** Every data plane has public access disabled and is reached through a private endpoint (monitoring
  ingestion too; monitoring query is open in this demo, see the monitoring trade-offs below). Only the web app is public, and it sits behind Entra sign-in.
- **No Azure Storage accounts** (zero), **no hub or `Microsoft.MachineLearningServices` resources**, and **no
  relay or messaging service**. Real time runs on native WebSockets on App Service.

| File | Contents |
|---|---|
| `providers.tf` | Terraform ≥ 1.9, `hashicorp/azurerm = 5.14.0`, `hashicorp/random = 3.9.1`, local state, `resource_provider_registrations = "none"` |
| `variables.tf` | §9.3 variables plus `pip_index_url` (see [Variables](#variables)) |
| `main.tf` | Name suffix, naming and tags, resource group, optional Key Vault |
| `network.tf` | VNet, subnets, NSGs (or bring-your-own), private DNS zones and links, private endpoints |
| `ai.tf` | Foundry resource (`AIServices`, `S0`), Foundry project, sequential model deployments |
| `search.tf` | Azure AI Search (semantic ranker `standard` plan, Entra only). The `free` plan returns a billing error once its monthly allowance is used; `standard` keeps the same free allowance, then bills pay-as-you-go per query, and needs Basic tier or higher |
| `postgres.tf` | PostgreSQL Flexible Server (Entra only, app identity as administrator, `VECTOR`, database `podium`) |
| `app.tf` | App Service plan, web app, all §8 app settings, Easy Auth v2 |
| `rbac.tf` | Role assignments for the app identity and the deployer |
| `monitoring.tf` | Log Analytics workspace, workspace-based Application Insights (both Entra-only, no public ingestion; public query enabled for the demo), AMPLS with both scoped, and its private endpoint |
| `outputs.tf` | §9.4 outputs |
| `terraform.tfvars.example` | Copy to `terraform.tfvars` (git-ignored) |

Names follow `<name_prefix>-<environment>-<suffix>`. The suffix is a 5-character `random_string` held in state.
The resource group is `rg-<name_prefix>-<environment>-<suffix>`.

---

## Prerequisites

- **Tools:** Terraform ≥ 1.9, Azure CLI, `bash` (the scripts are bash), Python 3 (`python3` or `python`; the
  scripts use it to build and check the zip), and optionally `tflint` and
  `checkov`. Providers come from the registry or mirror your organisation allows. `.terraform.lock.hcl` is
  committed, so `terraform init` installs exactly the pinned versions.
- **Windows: run every step from a bash shell on Windows: Git Bash or MSYS2 (MINGW64/UCRT64), not WSL bash**: `az`, `terraform`, `gh`, `git`, the `.sh` scripts
  (`scripts/preflight.sh`, `scripts/package-app.sh`) and `copilot --agent squad`. Do not use WSL bash
  (`C:\WINDOWS\system32\bash.exe`) or a separate PowerShell window: WSL does not see the Windows `terraform` and
  Python, and mixing shells gives `az`, Terraform and azure-mcp different `AZURE_CONFIG_DIR` profiles (see
  "Multiple tenants / subscriptions" in `README.md`). PowerShell 7 must still be installed because Copilot CLI
  uses it internally on Windows. Run any PowerShell script from the bash shell, for example
  `pwsh -File ./Reconcile-PodiumRepo.ps1 ...`.
- **Path conversion:** the scripts do not set `MSYS_NO_PATHCONV` script-wide, because that stops the bash shell
  (Git Bash/MSYS2) converting paths for other arguments. If you run an `az` command that passes a `/subscriptions/...` resource ID
  (`--scope`, `--ids`, `az rest --url`), prefix just that command: `MSYS_NO_PATHCONV=1 az ...`.
  See [What `package-app.sh` needs](#what-package-appsh-needs).
- **Demo subscription:** run `az login`, then `az account set --subscription <id>`. Then confirm
  `az account show --query id -o tsv` matches `subscription_id` in `terraform.tfvars`. Check this before every
  plan, apply or deploy (guardrail 15).
- **Azure rights on the subscription or resource-group scope:**
  - rights to create the resources;
  - rights to create role assignments (`rbac.tf`), for example Owner or Contributor plus Role Based Access
    Control Administrator;
  - with [bring-your-own VNet](#bring-your-own-vnet-and-dns), `subnets/join/action` on the existing subnets.
- **Entra app registration** with the app roles `Executive`, `IR` and `Admin`, and ID-token issuance enabled
  (`HANDS_ON_LAB.md` Module 1, step 1). Its `appId` is `entra_auth_client_id`. See
  [Easy Auth without a client secret](#easy-auth-without-a-client-secret).
- **Approved Python index:** the `<approved-python-index-url>` for `pip_index_url`. It is required.
- **Preflight.** From the repository root, run:

  ```bash
  ./scripts/preflight.sh <subscription-id> [region]
  ```

  It checks:
  - tooling and approved CLI versions;
  - the npm-free app and the Python pins;
  - sign-in and the policy assignments in scope;
  - the `infra/` static checks (see [Policy and static checks](#policy-and-static-checks));
  - model availability in the region.

  It also **registers missing resource providers**, because `providers.tf` sets
  `resource_provider_registrations = "none"` and Terraform never registers providers itself. That registration
  is the only Azure change preflight can make. Set `PREFLIGHT_READ_ONLY=1` to skip it. Use the model names and
  versions it lists for `voice_model` and `transcribe_model` (a REST model such as `gpt-transcribe`; `realtime_transcribe_model` defaults to `gpt-realtime-whisper`).

## Deploy

Run every step from `infra/` unless noted.

```bash
cd infra
cp terraform.tfvars.example terraform.tfvars   # git-ignored; never commit it
```

Edit `terraform.tfvars`:

- Set `subscription_id`, `entra_auth_client_id`, `pip_index_url` and the `tags` your policy requires.
- Set `voice_model` and `transcribe_model` from the preflight output. The `<verify …>` and `<replace …>`
  placeholders fail validation on purpose.
- Settle the [egress decision](#egress-and-route-all-oq-07) before you plan.

```bash
az account show --query "{name:name, id:id}" -o table   # must be the demo subscription
terraform init
terraform fmt -check -recursive
terraform validate
terraform plan -out tfplan
```

Before you apply, review the plan:

- Post the plan summary (add / change / destroy counts) for review. Security reviews the saved plan before the
  first `apply`.
- **Stop and ask the human** if the plan destroys or replaces anything, reaches outside the demo resource group,
  or changes names, SKUs or network posture.
- Check that there are no policy denials.

Then apply **the saved plan only**:

```bash
terraform apply tfplan     # about 20-30 minutes; model deployments are created one after another
terraform output
```

Finish the app registration (`HANDS_ON_LAB.md` Module 1, step 4):

1. Add the redirect URI `$(terraform output -raw app_url)/.auth/login/aad/callback`.
2. Assign users to app roles.

Then deploy the application from the repository root:

```bash
cd ..
./scripts/package-app.sh
```

On Windows, run it from your bash shell in the repository root, as above (not WSL bash or PowerShell; see
[Prerequisites](#prerequisites)).

`package-app.sh` (also the `deploy_command` output) does the following:

1. Checks that `az account show` matches `subscription_id` in `infra/terraform.tfvars`.
2. Zips `app/`, `data/` and `requirements.txt` with `python -m zipfile` (without `__pycache__`, `.pyc` and tool
   caches), then lists the zip and stops before deploying unless all three are at its top level.
3. Runs `az webapp deploy --type zip` with your Entra sign-in. It uses no storage account and no publishing
   credentials.

App Service then builds the app (`SCM_DO_BUILD_DURING_DEPLOYMENT=true`) and installs `requirements.txt` from
`PIP_INDEX_URL`. Re-run the script after each merged app milestone.

### What `package-app.sh` needs

The script stops with an error if any of these is missing:

- `bash` with the usual utilities the script calls (`sed`, `head`, `grep`, `tr`, `du`, `cut`, `mkdir`, `rm`). Git Bash, MSYS2 and
  Linux/macOS shells provide them.
- `az` and `terraform` on the `PATH`, and a working Python 3 (`python3`, or `python` if `python3` is missing or
  is the Windows Store stub). No `zip` tool is needed.
- `az login` done, with the active subscription equal to `subscription_id` in `infra/terraform.tfvars`.
- `infra/terraform.tfvars` present with a `subscription_id = "…"` line.
- The Terraform state from your `apply`: the script reads the `resource_group`, `app_name` and `app_url`
  outputs with `terraform -chdir=infra output`.
- `app/`, `data/` and `requirements.txt` at the repository root.

The script stages the files in `.package/stage/`, writes the zip to `.package/` and deletes both after the deploy.

### Checking the deploy

- `az webapp deploy` can report **"site failed to start"** because of startup attempts made before the new code
  arrived. That alone does not mean the deploy failed. Check the app logs (for example
  `az webapp log tail -g <resource group> -n <app>`, or the log stream in the portal) and `/healthz`.
- `/healthz` sits behind Easy Auth, like every path. Without a session it returns **302** to the Entra sign-in
  page for a browser User-Agent and **401** for plain `curl`. Either response shows the site is up and Easy Auth
  is working; to see the `/healthz` body itself, open `<app_url>/healthz` in a browser after you sign in.

### Ingest and seed

Ingestion and seeding run **inside the VNet**, because the data planes are private. Use either of these:

- the Admin page buttons (`/api/admin/ingest`, `/api/admin/seed`);
- SSH or Kudu on App Service: `python -m app.ingest && python -m app.seed`.

Never open public access to seed.

## Outputs

These names are fixed by §9.4, and the lab depends on them.

| Output | Value |
|---|---|
| `resource_group` | Resource group name |
| `app_name` | App Service name. It is also the PostgreSQL Entra administrator name and `PGUSER` |
| `app_url` | `https://<app default hostname>`. Entra sign-in is required |
| `foundry_account` | Foundry resource (Cognitive Services account) name |
| `foundry_project` | Foundry project name |
| `foundry_project_endpoint` | `https://<foundry>.services.ai.azure.com/api/projects/<project>`, used by `azure-ai-projects` |
| `realtime_transcribe_alt_deployment` | Comparison realtime transcription deployment (#78), empty when `realtime_transcribe_alt_model = null` |
| `search_service` | Azure AI Search service name |
| `postgres_fqdn` | PostgreSQL FQDN. It resolves to a private IP inside the VNet |
| `private_endpoint_ips` | Map `foundry`, `search`, `postgres`, plus `keyvault` when `enable_key_vault = true` |
| `storage_accounts_created` | Always `0` |
| `deploy_command` | `./scripts/package-app.sh` |

None of the outputs is sensitive.

## Variables

The §9.3 names are fixed. `pip_index_url` is the one additive variable.

| Variable | Default | Notes |
|---|---|---|
| `subscription_id` | — (required) | GUID. Must match `az account show` |
| `location` | `eastus2` | Must offer every selected model (preflight checks) |
| `name_prefix` | `podium` | 3-13 characters: lowercase letters, digits and hyphens, starting with a letter |
| `environment` | `demo` | 2-8 lowercase letters or digits |
| `tags` | `{}` | Merged with `workload`, `environment` and `managed-by` on every resource. Add the tags your policy requires |
| `vnet_address_space` | `["10.40.0.0/16"]` | Used only when Terraform creates the VNet |
| `subnet_cidrs` | `{ app = "10.40.0.0/24", private_endpoints = "10.40.1.0/24" }` | Used only when Terraform creates the VNet (also used in its NSG rules) |
| `existing_vnet_id` | `null` | Bring your own VNet (see below) |
| `create_private_dns_zones` | `true` | `false` means you supply `existing_private_dns_zone_ids` |
| `existing_private_dns_zone_ids` | `{}` | Keys: `cognitiveservices`, `openai`, `services_ai`, `search`, `postgres`, `monitor`, `oms`, `ods`, `agentsvc`, `blob`, and `vault` when Key Vault is enabled. Validated when `create_private_dns_zones = false` |
| `route_all_outbound_through_vnet` | `true` | Sets `vnet_route_all_enabled`. Needs an egress path (see [Egress](#egress-and-route-all-oq-07)) |
| `allowed_ip_cidrs` | `[]` | Optional inbound allow-list for the main site, on top of Entra sign-in. Empty means no IP restriction |
| `entra_auth_client_id` | — (required) | GUID of the app registration with the app roles `Executive`, `IR` and `Admin` |
| `app_service_sku` | `B1` | Linux plan. B1 has no always-on, so the site is `always_on = false` and the first request after idle is slow. The demo subscription's governance resets the plan to B1 nightly, so Terraform keeps B1 as the desired state |
| `python_version` | `3.12` | |
| `search_sku` | `basic` | `basic` or `standard` |
| `postgres_sku` | `GP_Standard_D2ds_v5` | General Purpose. Burstable (for example `B_Standard_B2s`) is cheaper where available but was not in westus3 (see [PostgreSQL SKU availability](#postgresql-sku-availability)) |
| `postgres_version` | `16` | |
| `enable_key_vault` | `false` | The design is keyless |
| `chat_model` | `{ name = "gpt-5.6-luna", version = "2026-07-09", sku = "GlobalStandard", capacity = 50 }` | |
| `embedding_model` | `{ name = "text-embedding-3-small", version = "1", sku = "GlobalStandard", capacity = 50, dimensions = 1536 }` | `dimensions` sets `EMBEDDING_DIMENSIONS` |
| `voice_model` | `{ name = "<verify gpt-realtime name>", version = "<verify>", … }` | Validation fails until you set real values from preflight |
| `transcribe_model` | `{ name = "<verify transcription model>", version = "<verify>", … }` | REST (Audio API) transcription, for example `gpt-transcribe` `2026-07-28`; sets `TRANSCRIBE_DEPLOYMENT`. Must support `/audio/transcriptions` (`gpt-realtime-whisper` does not). Validation fails until you set real values from preflight. The default capacity is 10, the whole GlobalStandard `gpt-transcribe` quota in the demo subscription; a larger value fails with `InsufficientQuota`, and capacity 1 returns 429s on back-to-back requests |
| `realtime_transcribe_model` | `{ name = "gpt-realtime-whisper", version = "2026-05-06", sku = "GlobalStandard", capacity = 1 }` | Realtime-only transcription for live mode (M6); sets `REALTIME_TRANSCRIBE_DEPLOYMENT`. Existing state needs a one-time `terraform state mv azurerm_cognitive_deployment.transcribe azurerm_cognitive_deployment.realtime_transcribe` |
| `realtime_transcribe_alt_model` | `null` (not deployed) | Optional comparison realtime transcription deployment (#78), for example `{ name = "gpt-live-transcribe", version = "2026-07-28", sku = "GlobalStandard", capacity = 1 }`; sets `REALTIME_TRANSCRIBE_DEPLOYMENT_ALT` (empty when `null`). Off by default until #78 is decided (#126): the app does not read it yet; live mode keeps `REALTIME_TRANSCRIBE_DEPLOYMENT` |
| `enable_gpt_live` | `false` | Deploys `gpt-live-1` (`2026-09-10`) and sets `GPT_LIVE_DEPLOYMENT` |
| `enable_speech_diarization` | `false` | Sets `SPEECH_DIARIZATION_ENABLED` and `SPEECH_RESOURCE_ID` (the Foundry resource) |
| **`pip_index_url`** | — (**required**) | Not in §9.3. Sets the `PIP_INDEX_URL` app setting (§8) used by the build-time `pip install`. Must be the `<approved-python-index-url>` as an `https://` URL **with no embedded credentials** (`user:pass@` or `token@` is rejected). Credentials would end up in app settings and Terraform state. There is no default, because an empty value would let the build fall back to public PyPI (guardrail 12) |

### PostgreSQL SKU availability

The `variables.tf` default is `GP_Standard_D2ds_v5` (General Purpose). Burstable capacity is not always available at
create time, even when the CLI reports no restriction.

**What happened in the demo subscription (westus3).** Both `B_Standard_B2s` and `B_Standard_B1ms` failed at
create with `SkuNotAvailable`, although `az postgres flexible-server list-skus --location westus3` showed no
restriction for either. The default is therefore `GP_Standard_D2ds_v5`, and the demo deployment uses it. The human
approved this SKU change.

If you hit the same error:

- **Override `postgres_sku` in `terraform.tfvars`** (for example another General Purpose size). A SKU change
  needs human approval (guardrail 15).
- **General Purpose costs more than Burstable.** Check current pricing for your region before you choose it.
- **After a failed create, wait for the server to leave the `Dropping` state before you re-plan.** Azure removes
  the failed server asynchronously, and a new plan or apply while it is still dropping can fail on the name.
  Check with `az postgres flexible-server show -g <resource group> -n <server> --query state -o tsv` until the
  server no longer exists.
- **If the Entra administrator step fails with `AadAuthOperationCannotBePerformedWhenServerIsNotAccessible`**
  right after the server is created, the server was not ready yet. Run `terraform plan -out tfplan` again and
  apply the new saved plan. The expected plan is add-only (the administrator and the resources that depend on
  it); if it destroys or replaces anything, stop and ask the human.

## Nightly governance job (B1, PostgreSQL stop)

The demo subscription runs an automated governance job every night. Observed in the Activity Log: around 05:05 UTC it
**stops the PostgreSQL server**, and around 05:37 UTC it **resets the App Service plan to B1** (which also turns off
always-on). Terraform therefore keeps `app_service_sku = "B1"` and `always_on = false` as the desired state, so a plan
shows no drift. Consequences for the demo:

- The first request after idle is slow (cold start). Open the app a few minutes before you present.
- PostgreSQL is stopped overnight. Start it before a demo and wait for `Ready`:

  ```bash
  az postgres flexible-server start -g <resource group> -n <postgres server name>
  az postgres flexible-server show -g <resource group> -n <postgres server name> --query state -o tsv
  ```

Do not work around the job. Any SKU change needs a saved plan and human approval (guardrail 15).

## Bring your own VNet and DNS

**VNet.** Set `existing_vnet_id` to the full resource ID of an existing VNet. Terraform parses the resource
group and name from the ID and reads two subnets by name. The names are fixed:

| Subnet | Requirements |
|---|---|
| `snet-app` | Delegated to `Microsoft.Web/serverFarms`, used for regional VNet integration. Needs an egress path if `route_all_outbound_through_vnet = true` |
| `snet-private-endpoints` | Hosts the private endpoints. NSG enforcement (`private_endpoint_network_policies = "Enabled"`) is recommended |

When `existing_vnet_id` is set:

- Terraform creates **no** VNet, subnets, NSGs or NSG associations. You own those, including NSG rules that
  allow `snet-app` to reach `snet-private-endpoints` on 443 and 5432.
- `vnet_address_space` and `subnet_cidrs` are ignored.
- The deployer needs `Microsoft.Network/virtualNetworks/subnets/join/action` on both subnets.

**Private DNS zones.** The Foundry endpoint is registered in all three Foundry zones, and the Azure Monitor
endpoint in all five Azure Monitor zones.

| Key | Zone |
|---|---|
| `cognitiveservices` | `privatelink.cognitiveservices.azure.com` |
| `openai` | `privatelink.openai.azure.com` |
| `services_ai` | `privatelink.services.ai.azure.com` |
| `search` | `privatelink.search.windows.net` |
| `postgres` | `privatelink.postgres.database.azure.com` |
| `monitor` | `privatelink.monitor.azure.com` (Azure Monitor global endpoints, Application Insights ingestion and Live Metrics) |
| `oms` | `privatelink.oms.opinsights.azure.com` (Log Analytics, workspace-specific) |
| `ods` | `privatelink.ods.opinsights.azure.com` (Log Analytics ingestion) |
| `agentsvc` | `privatelink.agentsvc.azure-automation.net` (Log Analytics agent service) |
| `blob` | `privatelink.blob.core.windows.net` (Azure Monitor agent solution packs; a **DNS zone only**, no storage account is created) |
| `vault` | `privatelink.vaultcore.azure.net` (only with `enable_key_vault = true`) |

In a landing zone, `privatelink.blob.core.windows.net` and `privatelink.monitor.azure.com` usually already exist
centrally and are shared with other workloads; use `create_private_dns_zones = false` there.

- **`create_private_dns_zones = true`** (the default): Terraform creates the zones in the demo resource group and
  links them to the VNet (yours or its own) with `registration_enabled = false`.
- **`create_private_dns_zones = false`**: set `existing_private_dns_zone_ids` with the keys above. Variable
  validation fails if a key is missing. Terraform attaches each private endpoint's DNS zone group to those zones
  but **does not create VNet links**. The zones must already resolve from the VNet, either through a link or
  through your hub's DNS. In a landing zone with central private DNS, use this mode; creating duplicate zones
  splits name resolution.

See `terraform.tfvars.example` for the shape of the bring-your-own settings.

## Remote state

State is **local** by default (`terraform.tfstate` in `infra/`). The `.gitignore` covers `*.tfstate*`,
`.terraform/`, `*.tfvars` and `tfplan`.

The configuration writes no secrets to state. State still holds resource IDs, principal IDs and the Application
Insights connection string, so keep it private.

**No storage account is ever created in this configuration** (guardrail 8; the preflight `infra/` storage check
stays). The one exception is a single network-isolated, state-only account from its own root
`bootstrap/state/` ([#145](https://github.com/rob-mckenna/podium-earnings-qa/issues/145)).

**Until state is migrated (interim rule):**

- Local state only. Back up `terraform.tfstate` (timestamped copy) before every `apply`.
- One Terraform process at a time against this state; never `-lock=false`.

**Target: `azurerm` backend on the state-only account** (not built yet; tracked in #145). The account has public
network access disabled, a blob private endpoint with `privatelink.blob.core.windows.net` linked to the VNet,
shared key disabled (Entra only), blob versioning and soft delete, and a `CanNotDelete` lock. Terraform runs from
the self-hosted GitHub Actions runner in the tools subnet (no public IP, managed identity, started on demand);
agents may trigger the plan workflow, only the human runs apply. Backend values stay out of git, for example
`backend.hcl` with `terraform init -backend-config=backend.hcl`:

```hcl
# providers.tf would need an empty `backend "azurerm" {}` block; keep values out of git.
resource_group_name  = "<state RG from bootstrap/state/>"
storage_account_name = "<state-only account from bootstrap/state/>"
container_name       = "<container>"
key                  = "podium-demo.tfstate"
use_azuread_auth     = true
```

Migrate with `terraform init -migrate-state` from a verified backup, then confirm a no-change plan. Keep the
backup until two clean plans. Not used: the `pg` backend (the server stops nightly, mixes state with app data)
and HCP Terraform (state leaves the tenant).

## Egress and route-all (OQ-07)

> **Open question OQ-07: the human chooses before the plan review.** Terraform deploys **no NAT gateway and no
> firewall**.

With `route_all_outbound_through_vnet = true` (the §9.3 default), all outbound traffic from the web app follows
the VNet routes of `snet-app`. New subnets may have no default outbound internet access. Two things still need
egress:

- **Easy Auth**, to fetch the Entra OpenID metadata and keys from `login.microsoftonline.com`. Without it, sign-in
  fails.
- **The build-time `pip install`** from `pip_index_url`. Without it, `package-app.sh` builds fail.

Private-endpoint traffic (Foundry, Search, PostgreSQL, Azure Monitor, Key Vault) is not affected. It always uses
the VNet, because the private DNS zones resolve to private IPs.

Choose one option, record it in `.squad/decisions.md`, and approve it before the plan review:

1. **Landing-zone hub firewall (preferred if available).** Use `existing_vnet_id` with a spoke whose `snet-app`
   routes (UDR) to the hub firewall. Allow `login.microsoftonline.com`, `login.windows.net` and the Python index
   host.
2. **NAT gateway on `snet-app`.** This is a **new resource not listed in §9**. It needs a decision entry and human
   approval before anyone adds it to Terraform.
3. **Quick demo: set `route_all_outbound_through_vnet = false`.** Internet-bound traffic (Entra, the Python index)
   then uses App Service's default outbound. Private-endpoint traffic still flows through the VNet.

On a VNet that Terraform creates, `nsg-app` has outbound **allow** rules: 443 and 5432 to the private-endpoint
subnet, 443 to `Internet`, and 53. It has no explicit outbound deny, so the default NSG rules still apply. The
NSG does not create an egress path; routing does.

## Monitoring (keyless and private)

Approved by the human in the M2 plan review (`.squad/decisions.md`, "M2 plan review decisions").

| Resource | Setting |
|---|---|
| Log Analytics workspace | `local_authentication_enabled = false`, `internet_ingestion_access_type = "Disabled"`, `internet_query_access_type = "Enabled"` (demo only) |
| Application Insights (workspace-based) | `local_authentication_enabled = false`, `internet_ingestion_enabled = false`, `internet_query_enabled = true` (demo only) |
| Azure Monitor Private Link Scope (`<base>-ampls`, global) | `ingestion_access_mode = "PrivateOnly"`, `query_access_mode = "Open"` (demo only); the workspace and Application Insights are scoped resources |
| Private endpoint `<base>-pe-monitor` | In `snet-private-endpoints`, subresource `azuremonitor`, registered in the five Azure Monitor zones ([Private DNS zones](#bring-your-own-vnet-and-dns)) |
| Role assignment | App system-assigned identity → `Monitoring Metrics Publisher` on Application Insights |
| App settings | `APPLICATIONINSIGHTS_CONNECTION_STRING` (endpoints and resource ID) and `APPLICATIONINSIGHTS_AUTHENTICATION_STRING = "Authorization=AAD"` (system-assigned form); `APPLICATIONINSIGHTS_STATSBEAT_DISABLED_ALL = "true"` (see trade-offs) |
| Web app tag | The portal adds `hidden-link: /app-insights-resource-id` when Application Insights is linked; the web app's `lifecycle.ignore_changes` keeps Terraform from removing it |

**How the app's telemetry stays private without route-all.** With regional VNet integration the app uses the
VNet's DNS: Azure DNS plus every private zone linked to the VNet. The Azure Monitor names (for example
`<region>.in.applicationinsights.azure.com`) therefore resolve to private IPs in `snet-private-endpoints`.
Those are RFC1918 addresses, so App Service sends them through VNet integration even with
`route_all_outbound_through_vnet = false`. No `WEBSITE_DNS_SERVER`, NAT gateway or route-all change is needed.
`nsg-app` already allows 443 to the private-endpoint subnet, and `nsg-pe` allows 443 from `snet-app`.

**Trade-offs.**

- **Query access mode is `Open` (demo only).** The AMPLS default query mode lets clients outside the VNet query scoped resources, and access still requires Entra RBAC. Production should set `PrivateOnly` and query through a private network path or jump host. For the same reason the workspace (`internet_query_access_type = "Enabled"`) and Application Insights (`internet_query_enabled = true`) allow queries from public networks (demo only); these resource-level settings are independent of the AMPLS mode, and both need to be open for portal queries (Logs, Transaction search) to work from outside the VNet. Ingestion stays private on both. In production set them to `"Disabled"`/`false`: the portal and `az monitor` queries then work
  only from a client that resolves the private zones and reaches the VNet (VPN, ExpressRoute, a jump host);
  from the public internet the resources still appear in the portal, but queries are rejected. Azure Resource
  Manager operations (Terraform, metrics on other resources) are unaffected.
- **AMPLS DNS is shared.** The `privatelink.monitor.azure.com` records cover global Azure Monitor endpoints.
  Inside this VNet, `PrivateOnly` ingestion blocks telemetry to any Azure Monitor resource that is not in this
  AMPLS. That is acceptable for a single-workload demo VNet; in a landing zone, use one hub AMPLS and
  `create_private_dns_zones = false`.
- **`privatelink.blob.core.windows.net` is only a DNS zone.** It carries the solution-pack record that Azure
  Monitor requires. This configuration creates no storage account, and the §9.5 storage check stays clean.
- **The app must authenticate.** Local auth is off, so telemetry sent without an Entra token is rejected. M3
  must configure `azure-monitor-opentelemetry` with `credential=DefaultAzureCredential()` (the app code does
  not do this yet).
- **Statsbeat is disabled.** The Python exporter sends its own usage telemetry ("statsbeat") to a fixed
  Microsoft endpoint (`westus-0.in.applicationinsights.azure.com` outside Europe), not to our Application
  Insights. Usage data collection doesn't support Private Link: inside this VNet that name resolves through
  `privatelink.monitor.azure.com`, which has no record for it, so every attempt failed DNS and logged a
  warning. `APPLICATIONINSIGHTS_STATSBEAT_DISABLED_ALL = "true"` turns it off. Application telemetry is not
  affected.

References:

- https://learn.microsoft.com/azure/azure-monitor/fundamentals/private-link-configure (the five DNS zones)
- https://learn.microsoft.com/azure/azure-monitor/fundamentals/private-link-security (access modes)
- https://learn.microsoft.com/azure/azure-monitor/app/azure-ad-authentication (`Monitoring Metrics Publisher`,
  `APPLICATIONINSIGHTS_AUTHENTICATION_STRING`)
- https://learn.microsoft.com/azure/azure-monitor/app/application-insights-faq#what-usage-data-does-microsoft-collect
  (statsbeat endpoints, no Private Link support, `APPLICATIONINSIGHTS_STATSBEAT_DISABLED_ALL` for Python)
- https://learn.microsoft.com/azure/app-service/overview-vnet-integration#azure-dns-private-zones and
  [#routes](https://learn.microsoft.com/azure/app-service/overview-vnet-integration#routes)

## Easy Auth without a client secret

`app.tf` configures App Service authentication v2 with the Microsoft Entra provider:

- `require_authentication = true` and `unauthenticated_action = "RedirectToLoginPage"`, with no excluded paths;
- the single-tenant v2 issuer `https://login.microsoftonline.com/<tenant>/v2.0/`;
- `client_id = var.entra_auth_client_id`;
- **no `client_secret_setting_name`**;
- a token store using App Service's built-in token cache (no storage account or SAS).

**Default: the ID-token flow.** With no client secret, Easy Auth uses the implicit flow
(`response_type=id_token`). That is enough, because the app needs only the ID token's `roles` claim (through
`X-MS-CLIENT-PRINCIPAL`) and never calls downstream APIs as the user. Roles are still enforced server side.

Set up the app registration as follows:

- Under **Authentication → Implicit grant**, enable **ID tokens only**, not access tokens. With the CLI, use
  `--enable-id-token-issuance true` and do not pass `--enable-access-token-issuance`.
- Add the redirect URI `https://<app>.azurewebsites.net/.auth/login/aad/callback` after `apply`.
- On the enterprise application, set **Assignment required = Yes**, so only users assigned `Executive`, `IR` or
  `Admin` can sign in:

  ```bash
  az ad sp update --id <appId> --set appRoleAssignmentRequired=true
  ```

- **Consent.** When assignment is required, users can't consent for themselves, so the first sign-in shows
  Entra's **"Need admin approval"** page (AADSTS90094) until consent exists. Running `admin-consent` without an
  admin role fails with `Authorization_RequestDenied`. There are two paths.

  **Preferred: a tenant admin grants consent.** A **Cloud Application Administrator**, **Application
  Administrator** or **Privileged Role Administrator** grants tenant-wide consent once, by any one of:

  ```bash
  az ad app permission admin-consent --id <app-id>
  ```

  - Entra admin center → Enterprise applications → podium-earnings-qa → Permissions →
    **Grant admin consent for <tenant>**.
  - Open `https://login.microsoftonline.com/<tenant-id>/adminconsent?client_id=<app-id>`.

  **No admin available: the owner toggles assignment.** Only the app-registration/enterprise-app **owner** can
  do this (Global Reader can't). Confirm the CLI's *user*, since `az account show` alone doesn't prove it:

  ```bash
  az ad signed-in-user show --query userPrincipalName -o tsv      # must be the owner
  az ad sp update --id <app-id> --set appRoleAssignmentRequired=false
  # each user who already has an app role signs in once and accepts consent (openid profile email)
  az ad sp update --id <app-id> --set appRoleAssignmentRequired=true
  az ad sp show --id <app-id> --query appRoleAssignmentRequired -o tsv   # true
  az ad app permission list-grants --id <app-id> --query "[].{type:consentType,scope:scope}" -o table
  ```

  Users then sign in again to verify. This leaves **per-user** (`Principal`) grants only, with no `AllPrincipals`
  grant: every new user needs an app role **and** their own consent (repeat the toggle) or a tenant-wide admin
  grant. Sources:
  [Unexpected error when performing consent](https://learn.microsoft.com/entra/identity/enterprise-apps/application-sign-in-unexpected-user-consent-error),
  [Unexpected consent prompt](https://learn.microsoft.com/entra/identity/enterprise-apps/application-sign-in-unexpected-user-consent-prompt#troubleshooting-steps),
  [Grant tenant-wide admin consent](https://learn.microsoft.com/entra/identity/enterprise-apps/grant-admin-consent),
  [Configure enterprise application properties](https://learn.microsoft.com/entra/identity/enterprise-apps/add-application-portal-configure).

**Secretless alternative (not deployed): a managed identity as a federated identity credential.** Easy Auth can
use a managed identity as a federated credential on the app registration (app setting
`OVERRIDE_USE_MI_FIC_ASSERTION_CLIENTID`). That runs the confidential code flow with no secret. However, it needs
a **user-assigned** managed identity. That is a new resource, and it conflicts with guardrail 7 (system-assigned
identity only), so it needs a decision and human approval first.

**A client secret is the last resort.** If one is unavoidable, it lives in Key Vault (`enable_key_vault = true`)
and the app reads it through a Key Vault reference. The human creates it, and it never goes in tfvars or state
(§9.6).

References:

- https://learn.microsoft.com/azure/app-service/overview-authentication-authorization#client-type-and-oauth-flow-behavior
- https://learn.microsoft.com/azure/app-service/configure-authentication-provider-aad#use-a-managed-identity-instead-of-a-secret

## Policy and static checks

Every change to `infra/` must pass these checks (§9.5). `scripts/preflight.sh` and CI run the greps too.

```bash
terraform fmt -check -recursive
terraform init -backend=false && terraform validate
tflint
checkov -d .        # if installed

# No hits expected (run from the repository root):
grep -RIiE --include="*.tf" "azurerm_storage_account|Microsoft.Storage/storageAccounts" infra/   # storage
grep -RIiE --include="*.tf" "azurerm_ai_foundry|machine_learning_workspace|MachineLearningServices" infra/   # hubs
grep -RIiE --include="*.tf" "signalr|web_pubsub" infra/   # relay
```

Policy notes:

- Preflight lists the policy assignments in scope. Look for `Deny`, `Modify` or `DeployIfNotExists` effects on
  storage, networking, Cognitive Services, Search, PostgreSQL, App Service, Key Vault and tags. Add required tags
  through `tags`.
- `terraform plan` must show no policy denials. If policy requires a change to names, SKUs or network posture, it
  needs a decision entry and human approval before `apply`. Never work around policy outside Terraform.
- Every data plane keeps `public_network_access_enabled = false` and local or key auth disabled
  (`local_auth_enabled`, `local_authentication_enabled`, `password_auth_enabled = false`). Log Analytics and
  Application Insights use `internet_ingestion_*`/`internet_query_*` instead of `public_network_access_enabled`.
- The storage grep matches resource types only. The `privatelink.blob.core.windows.net` DNS zone (AMPLS) does
  not match it and is not a storage account.

## Destroy (human only)

**Teardown is human-only.** Agents never run `terraform destroy`, `az group delete`, or any deletion outside
Terraform.

When the human tears the demo down:

1. Check the subscription with `az account show`.
2. Run `terraform plan -destroy -out destroy.tfplan`, review it, then run `terraform apply destroy.tfplan`.

Before you redeploy, note what destroy leaves behind:

- **Key Vault** (only with `enable_key_vault = true`) has purge protection and 7-day soft delete. The provider is
  set to not purge and not recover (`purge_soft_delete_on_destroy = false`). The vault **name stays reserved for
  7 days**, so a redeploy with the same state suffix fails until then. A new state gets a new random suffix.
- **Foundry resource:** Cognitive Services accounts support soft delete. This configuration leaves the azurerm
  `cognitive_account` feature at its default, which purges on destroy. If the account remains soft-deleted, the
  custom subdomain stays reserved until it is purged (a human action).
- **The resource group:** azurerm keeps its default `prevent_deletion_if_contains_resources = true`. If Azure
  created resources in the group that are not in state (for example an Application Insights smart-detection alert
  rule), destroy stops at the resource group, and the human reviews and removes them.
- **The Entra app registration** and its user assignments are not managed by Terraform. The human removes them
  separately.
- Local `terraform.tfstate`, `tfplan` and `terraform.tfvars` remain on disk and are git-ignored. Delete them when
  you no longer need them.
