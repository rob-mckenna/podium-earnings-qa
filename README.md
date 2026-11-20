# Podium — earnings-call executive preparation and live-call assist (POC kit)

Everything a GitHub Squad team (an AI agent team in GitHub Copilot CLI) needs to build a full, demo-ready
**Podium** application on a network-isolated, keyless Azure environment — under organizational package
restrictions (no npm in the app, approved feeds only).

| File | Purpose |
|---|---|
| `SQUAD_BOOTSTRAP.md` | Source of truth: mission, guardrails, architecture, contracts, data model, Terraform requirements, milestones M0–M8, team and models |
| `KICKOFF_PROMPT.md` | Prompt to start the squad + one follow-up prompt per milestone (incl. pasting `terraform plan` errors and `terraform output`) |
| `HANDS_ON_LAB.md` | Hands-on lab of the full solution with expected results, a 15-minute talk track and troubleshooting |
| `data/` | Synthetic collateral and labelled data: 43-page focus-questions PDF, 32 focus questions + 30 "if pressed" children, synonyms, IR rules, reminders, personas, live script, 123-item retrieval eval set, 60 labelled practice answers — see `data/README.md` |
| `scripts/generate_synthetic_data.py` | Regenerates `data/` deterministically (Python stdlib + reportlab) |
| `scripts/preflight.sh` | Pre-deployment checks (read-only except optional provider registration): tooling and approved versions, npm-free app, policy assignments, providers, model availability, and (once written) `infra/` static checks |
| `squad-config/config.example.json` | Per-agent model pinning template for `.squad/config.json` |
| `.github/copilot-instructions.md` | Guardrails summary used by Squad and by the Copilot coding agent fallback |
| `.github/mcp.json` | Shared MCP servers for the squad (Microsoft Learn, Azure MCP, Terraform) — see `SQUAD_BOOTSTRAP.md` §12 |
| `.npmrc.example` | Developer-tooling npm config pointing at the approved feed (the app itself has no npm) |
| `.gitignore` | Terraform state, tfvars, `.env`, virtualenvs, caches, `node_modules/` |

**The squad builds the code and the infrastructure.** There is no application code and no Terraform in this
kit: the Infra member writes `infra/` to `SQUAD_BOOTSTRAP.md` §9 (milestone M2), the Security reviewer approves
it, and the Infra member runs `terraform plan` / `apply` from the Squad session after you approve (guardrail 12).
Only you run `terraform destroy`. The design uses a **Microsoft Foundry resource with a Foundry
project** — never a hub — zero storage accounts, and native WebSockets for real time.

---

## Get started (npm-restricted organizations)

### 1. Prerequisites
- Git, GitHub CLI (`gh`), Azure CLI 2.70+, Terraform 1.9+, Python 3.12 — from your organization's software catalog.
- **Windows: run everything from a bash shell on Windows: Git Bash or MSYS2 (MINGW64/UCRT64), not WSL bash** (and
  not a separate PowerShell window): `az`, `terraform`, `gh`, `git`, the `.sh` scripts and
  `copilot --agent squad`. The tested setup is MSYS2 UCRT64. Keep PowerShell 7 installed, because Copilot CLI
  uses it internally on Windows. If a step needs a PowerShell script such as `Reconcile-PodiumRepo.ps1`, run it
  from the bash shell with `pwsh -File ./Reconcile-PodiumRepo.ps1 ...`.
- **MSYS2 PATH:** set the Windows user environment variable `MSYS2_PATH_TYPE=inherit` so the shell sees the Windows
  `PATH` (Git Bash does this by default). Open a new terminal after any `PATH` change and restart Copilot.
- **Squad CLI on Windows:** `winget install --id bradygaster.Squad --exact` may not add `squad.exe` to `PATH`.
  If `command -v squad` finds nothing in the bash shell, locate it:
  ```bash
  find "$LOCALAPPDATA/Microsoft/WinGet/Packages" -maxdepth 3 -iname squad.exe
  ```
  Then add the folder containing `squad.exe` to the Windows user `PATH` (Start > Edit environment variables for
  your account > Path > New). Do the same for Python 3.12 and its `Scripts` folder if the python.org/winget
  installer did not add them. Do not edit `PATH` in `~/.bashrc` with a Windows path. Without it the `squad_state` MCP server fails to start (`squad.exe: program not found`). Verify with
  `squad --version` and `/mcp` showing `squad_state` connected.
- For the squad's MCP servers: .NET 10 SDK (Azure MCP via `dotnet dnx`) and Docker (Terraform MCP) — no npm needed.
- Node.js and npm **only as developer tooling** for Copilot CLI and Squad CLI, at the versions your platform team
  approves. The Podium app never uses npm.
- Approved feed values from your platform team (keep these placeholders until you have them):

| Placeholder | Used for |
|---|---|
| `<approved-npm-registry-url>` | Installing Copilot CLI and Squad CLI |
| `<approved-copilot-cli-version>` | Pinned GitHub Copilot CLI version |
| `<approved-squad-cli-version>` | Pinned Squad CLI version |
| `<approved-python-index-url>` | `PIP_INDEX_URL` for all Python packages (local and App Service build) |
| `<approved-container-registry>` | Base image in the squad's `Dockerfile` (production path) |

### 2. Point npm at the approved feed (user level)
```bash
cp .npmrc.example ~/.npmrc        # then replace the placeholders; add the auth line your feed requires
npm config get registry           # must print <approved-npm-registry-url>
```

### 3. Install the pinned, approved CLIs
```bash
npm install -g @github/copilot@<approved-copilot-cli-version> --ignore-scripts
npm install -g @bradygaster/squad-cli@<approved-squad-cli-version> --ignore-scripts
copilot --version && squad --version
```
If a CLI does not work with `--ignore-scripts`, ask the platform team to approve its install scripts rather than
working around the policy. Upgrade only to versions your organization has approved. If either CLI is not approved,
use the [fallback](#fallback-github-copilot-coding-agent).

### 4. Create the repo and add this kit
```bash
gh auth login && gh auth status
gh repo create podium-earnings-qa --private --clone && cd podium-earnings-qa
unzip ../podium-poc-kit.zip -d .          # kit contents go in the repo root (includes .github/, .gitignore, .npmrc.example)
chmod +x scripts/*.sh
git add . && git commit -m "Podium POC kit: bootstrap, kickoff, lab, synthetic data"
git push -u origin HEAD
```
Recommended names: repository **`podium-earnings-qa`**; Terraform `name_prefix` default **`podium`**.

### 5. Prepare the squad's MCP servers
The repo ships `.github/mcp.json` (Microsoft Learn, Azure MCP, Terraform MCP). Copilot CLI loads
it automatically inside the repo once you confirm folder trust.
```bash
az login                                     # demo subscription only
docker pull hashicorp/terraform-mcp-server   # or your approved mirror (update .github/mcp.json)
```
After starting Copilot CLI in step 6, run `/mcp list` and check that `mslearn`, `azure-mcp` and `terraform` are
connected. Details, rules and the optional Playwright server: `SQUAD_BOOTSTRAP.md` §12.

### 6. Initialise Squad and start the session
```bash
squad init            # guided setup so the team follows SQUAD_BOOTSTRAP.md
squad doctor
```
Start the session signed in to the **demo** subscription, with the destructive commands blocked (deny rules win
over every allow rule, including `--yolo`). On Windows run this from your bash shell, after switching to the right
window profile (see [Multiple tenants / subscriptions](#multiple-tenants--subscriptions)):
```bash
az account set --subscription "<demo-subscription-id>"
copilot --agent squad \
  --deny-tool='shell(terraform destroy)' --deny-tool='shell(az group delete)'
```
- Type `/model` and choose **Claude Opus 5.5** for the planning/kickoff session; `/permissions assisted` reduces
  prompts for safe commands.
- The squad deploys (guardrail 12): approve `terraform apply` and other Azure-changing commands at the prompt. To
  let `apply` run unprompted, add `--allow-tool='shell(terraform:*)'`. Avoid `--yolo` in a terminal signed in to
  Azure; if you use it, keep the two `--deny-tool` rules.
- Test the deny rules once: ask an agent to run `terraform destroy -help`; it must be refused.
- Resume later with `copilot --agent squad --resume` plus the same flags (flags are not saved with the session).

### 7. Kick off and pin models
Paste the prompt from `KICKOFF_PROMPT.md`. Review the proposed team and type `yes`. Pin models per agent
(`use claude-opus-5.5 for <Lead>`, …) or copy `squad-config/config.example.json` into `.squad/config.json` with
the cast names, then `git add .squad && git commit -m "Cast squad" && git push`.

### 8. Preflight before the first deployment
The Infra member runs it before the first `apply` (M2); you can also run it yourself:
```bash
./scripts/preflight.sh <subscription-id> eastus2
```

---

## Multiple tenants / subscriptions

Use **one bash window per tenant/project**, each with its own Azure CLI profile via `AZURE_CONFIG_DIR`, so the
scripts, Terraform and azure-mcp all read the same sign-in. Add a function to `~/.bashrc`:

```bash
podium-az() {   # usage: podium-az [--login]
  export AZURE_CONFIG_DIR="C:/azconfig/<name>"
  [ "${1:-}" = "--login" ] && az login --tenant <tenant-id>
}
```

- Use a drive-letter path (`C:/azconfig/<name>`), never `/c/...`: Windows programs (`az`, Copilot, azure-mcp)
  cannot read MSYS paths when path conversion is off.
- Switch the window first (`podium-az`), then `cd` to the repo and launch `copilot --agent squad --continue`, so
  azure-mcp and Terraform inherit that window's profile.
- Verify: `az account show --query id -o tsv` (expected `<subscription-id>`), and `/mcp show azure-mcp` in Copilot.
- Do not set `AZURE_CONFIG_DIR` as a Windows user/system environment variable. Do not put `AZURE_TENANT_ID` or
  `AZURE_SUBSCRIPTION_ID` in `~/.copilot/mcp-config.json`; keep only `AZURE_TOKEN_CREDENTIALS=AzureCliCredential`
  there.

---

## Fallback: GitHub Copilot coding agent

If Squad CLI or Copilot CLI is not approved, the same kit drives the **Copilot coding agent** on GitHub:

1. Keep `.github/copilot-instructions.md` in the repo root — it carries the guardrails the agent follows.
2. Create one issue per milestone M0–M8 with the acceptance criteria from `SQUAD_BOOTSTRAP.md` §10
   (e.g. `gh issue create --title "M0 Scaffold + mock mode" --body-file <criteria.md>`).
3. Assign each issue to **Copilot** (M0 and M2 first, in parallel). Review each pull request like a squad PR;
   for M2, paste `terraform plan` errors as PR comments.
4. The coding agent has no Azure access, so in this fallback you run `terraform plan/apply`, `package-app.sh` and
   every command that changes Azure.
5. Configure `mslearn` (and optionally `terraform`) in the repository's coding agent MCP settings (§12.3); give the
   coding agent no Azure credentials.

---

## Recommended GitHub Copilot models (for the squad)

| Work | Model | Why |
|---|---|---|
| Kickoff, architecture, reviews, security gate | **Claude Opus 5.5** | Strong at long-running, multi-step agentic work and error recovery |
| Backend (incl. voice/realtime), frontend, Terraform | **Claude Sonnet 5.5** | Completes coding tasks in fewer steps and tool calls |
| Tests and evaluation harness | **GPT-5.3-Codex** | Built for agentic coding; a different model family gives a real second opinion |
| Scribe / mechanical work | **Claude Haiku 5.5** | Fast tier |
| Alternative for hard debugging | **GPT-6.2 Sol** | Advanced reasoning, if your org enables it |

- Run Squad in **Copilot CLI**: per-agent model selection works there.
- Avoid preview and evaluation models; they can be disabled by policy. Available models depend on your Copilot
  plan and org policy.

## Models used by the app (deployed on the Foundry resource)

| Deployment (Terraform variable) | Use | Notes |
|---|---|---|
| `gpt-5.6-luna` `2026-07-09` (`chat_model`) | Pick among candidate IDs, split multi-part questions, decompose key points, grade and coach (Practice only) | Never writes answer text |
| `text-embedding-3-small` `1` (`embedding_model`) | Vectors for Azure AI Search and pgvector | 1536 dimensions |
| Realtime voice (`voice_model`) | Rehearsal analyst persona and coach (turn-based, default) | Verify the current gpt-realtime name/version at build time |
| Transcription (`transcribe_model`) | Live call and practice voice answers, server-side VAD | Verify the current model at build time |
| `gpt-live-1` `2026-09-10` (`enable_gpt_live`) | Optional full-duplex rehearsal | GA; regions include East US 2, Sweden Central, Central US |
| Document Intelligence prebuilt-layout | Collateral ingestion | Same Foundry resource, keyless |
| Azure AI Speech (`enable_speech_diarization`) | Optional diarization + phrase list | Same Foundry resource |

All are reached through private endpoints with Entra ID tokens; local auth is disabled.
