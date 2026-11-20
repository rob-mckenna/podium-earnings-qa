# Podium — Earnings Call Q&A Assistant (POC kit)

Everything needed to have a GitHub Squad team build a lightweight, demo-ready POC on a
network-isolated, keyless Azure environment.

| File | Purpose |
|---|---|
| `SQUAD_BOOTSTRAP.md` | Source of truth for the squad: scope, guardrails, architecture, contracts, milestones, team and models |
| `KICKOFF_PROMPT.md` | Prompt to start the squad + one follow-up prompt per milestone |
| `HANDS_ON_LAB.md` | Demo delivered as a hands-on lab, with expected results and a 10-minute talk track |
| `data/` | Synthetic data: 30 approved focus questions, 150 variants, 6 IR rules, live script, 70-item eval set |
| `scripts/preflight.sh` | Tooling, policy, provider and model-availability checks; once the squad has written `infra/`, also checks it has no storage accounts and no hub resources |
| `squad-config/config.example.json` | Per-agent model pinning template for `.squad/config.json` |

**The squad builds the code and the infrastructure.** There is no Terraform in this kit: the Infra member
writes `infra/` to the requirements in `SQUAD_BOOTSTRAP.md` §9 (milestone M2), the Security reviewer
approves it, and you run `terraform plan` / `apply`. The design uses a **Microsoft Foundry resource with a
Foundry project** — no hub or hub-based project anywhere — and zero storage accounts.

---

## Get started with the latest GitHub Squad

### 1. Prerequisites
- Node.js **22.5+** and npm **10+** (`node -v`, `npm -v`)
- Git and the GitHub CLI (`gh`)
- GitHub Copilot CLI: `npm install -g @github/copilot` (requires a Copilot plan; your org must allow Copilot CLI)

### 2. Install (or update) the Squad CLI — pick one
```bash
npm install -g @bradygaster/squad-cli          # all platforms
winget install --id bradygaster.Squad --exact  # Windows
brew install --cask bradygaster/squad/squad    # macOS
```
Already installed? Update: `npm install -g @bradygaster/squad-cli@latest` (or `winget upgrade --id bradygaster.Squad --exact` / `brew upgrade --cask squad`), then check with `squad update-check`.

### 3. Create the repo and add this kit
```bash
gh auth login && gh auth status                 # "Logged in to github.com"
gh repo create podium --private --clone && cd podium
# copy the contents of this kit into the repo root, then:
git add . && git commit -m "Podium POC kit: bootstrap, kickoff, data, lab"
git push -u origin HEAD
```

### 4. Initialise Squad
```bash
squad init            # guided setup (recommended here so the team follows SQUAD_BOOTSTRAP.md)
squad doctor          # verify setup
```
✓ `.squad/team.md` exists.

### 5. Start the session
```bash
copilot --agent squad
```
- Type `/model` and choose **Claude Opus 5.5** for the planning/kickoff session.
- `--yolo` skips per-tool approvals and makes Squad much faster. Use it only in a terminal that is
  **not** signed in to Azure with rights to change resources (humans deploy; agents don't).

### 6. Kick off
Paste the prompt from `KICKOFF_PROMPT.md`. Squad proposes a team; review it and type `yes`.

### 7. Pin models per agent
Say, for example: `use claude-opus-5.5 for <Lead>`, `use gpt-5.3-codex for <Tester>` — or copy
`squad-config/config.example.json` into `.squad/config.json` with the cast names.
Then commit the team: `git add .squad && git commit -m "Cast squad" && git push`.

### 8. Keep it current
```bash
npm install -g @bradygaster/squad-cli@latest && squad upgrade   # never touches your team state
```

---

## Recommended GitHub Copilot models

| Work | Model | Why |
|---|---|---|
| Kickoff, architecture, reviews, security gate | **Claude Opus 5.5** | Squad's premium tier; strong at long-running, multi-step agentic work and error recovery |
| Writing code (backend, frontend, Terraform) | **Claude Sonnet 5.5** | Squad's standard tier; completes tasks in fewer steps and tool calls |
| Tests and evaluation harness | **GPT-5.3-Codex** | Built for agentic coding; a different model family gives a real second opinion |
| Scribe / mechanical work | **Claude Haiku 5.5** | Squad's fast tier |
| Alternative for hard debugging | **GPT-6.2 Sol** | Advanced reasoning for complex coding, if your org enables it |

Notes:
- Run Squad in **Copilot CLI**: per-agent model selection works there; VS Code runs every agent on one session model.
- Avoid Claude Fable models for this work: Anthropic retains prompts and outputs by default, and they are off by default for enterprises.
- Avoid preview, evaluation and HydraFusion models; they can be disabled by policy.
- Available models depend on your Copilot plan and org policy.

## Models used by the app (in Foundry)

| Deployment | Use | Lifecycle |
|---|---|---|
| `gpt-5.6-luna` (2026-07-09) | Intent classification / re-ranking among candidate IDs only | GA; retires 2028-01-11 |
| `text-embedding-3-small` (1) | Hybrid-search vectors | GA; retires 2028-02-09 |

Both are deployed on the **Foundry resource** (not a hub) and are Terraform variables (`chat_model`, `embedding_model`) in the `infra/` the squad writes.
