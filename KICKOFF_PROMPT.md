# Kickoff prompt (paste into `copilot --agent squad`)

Copy everything between the lines into the Squad session after the team is cast.

---

I'm starting a new project. Read `SQUAD_BOOTSTRAP.md` end to end first, then `data/README.md` and
`HANDS_ON_LAB.md`. These files are the source of truth.

**What we're building:** Podium — a lightweight, demo-ready proof of concept of an earnings-call Q&A
assistant. It recognises which IR-approved answer an analyst's question maps to and shows that approved
text verbatim, applies deterministic IR redirect rules, or abstains. Two modes share one retrieval core:
Practice (executive types/speaks a question) and Live (streaming transcript → ranked candidates → IR
confirms/overrides → executive iPad view updates in real time). Data is synthetic (Contoso Health,
fictional) and is already in `data/`. `infra/` is empty: you will write the Terraform for a
network-isolated, keyless, storage-account-free Azure environment to the requirements in §9. It uses a
Microsoft Foundry resource with a Foundry project — never a hub or hub-based project (§2.6, §3).

**Team:** Propose a small team (5–7) matching §11 of the bootstrap: Lead/Architect, Backend, Frontend,
Infra, Tester/Eval, Security reviewer, plus Scribe. Put each member's preferred model in their charter's
`## Model` section as listed in §11.

**Hard rules (from §2 — restate them in `.squad/decisions.md` as the first decisions):**
1. Retrieve, don't generate — the LLM only picks among candidate IDs; answer text always comes from SQL by ID.
2. IR rules run before retrieval and are deterministic.
3. Abstain below threshold; never guess.
4. Keyless (DefaultAzureCredential) and private endpoints only.
5. No Azure Storage accounts, no Foundry Agent Service, no multi-agent runtime in the app.
6. Foundry resource + Foundry project only — no hubs, no `azurerm_ai_foundry*`, no `MachineLearningServices` resources.
7. Synthetic data only; generic copy.
8. The squad writes the Terraform; agents never run `terraform apply/destroy` or mutating `az` commands — humans deploy.
9. Everything must run offline with `MOCK_AZURE=true`.

**First session deliverables (stop after these and wait for my review):**
1. The team roster and routing.
2. A milestone plan for M0–M6 (§10) broken into GitHub issues with acceptance criteria, owners and
   dependencies. Create the issues if `gh` is authenticated; otherwise write them to `docs/plan.md`.
3. Decisions log seeded with the hard rules and any open questions (e.g., Speech SDK Entra auth
   approach, SQL driver choice, SignalR client token flow, azurerm version and Foundry role names) with a
   proposed answer for each.
4. Then start two streams in parallel, one PR each, and summarise what to review:
   - **M0** (scaffold + mock mode) on branch `squad/m0-scaffold`: repo layout, config, adapter Protocols
     with mock implementations, `/healthz`, pytest + ruff passing, `scripts/run-local.sh`.
   - **M2** (infrastructure) on branch `squad/m2-infra`: the Infra member writes `infra/` exactly to §9
     (variables and outputs named as listed), `infra/README.md` and `scripts/package-app.sh`, runs
     `terraform init -backend=false`, `fmt` and `validate`, and the static checks in §9.5. The Security
     reviewer reviews it against guardrails 4–6 before I run `plan`.

Work in parallel where it is safe (e.g., Frontend can build static pages against the mock API contract
in §7 while Backend builds the pipeline). Verify current SDK APIs before coding. Keep `HANDS_ON_LAB.md`
accurate whenever behaviour changes. Ask me before changing scope, contracts, the §9 variable/output names,
SKUs or network posture.

---

## Follow-up prompts (use one per milestone)

- `Team, M0 is merged. Start M1 (Practice mode) per §10. Pipeline unit tests first. PR when done.`
- `Team, here is my terraform plan output (below). Fix any errors or policy denials in infra/ without changing variable/output names, re-run fmt/validate and the §9.5 checks, and update the PR.` (paste the plan summary or error)
- `Team, M2 is applied; terraform output is below. Start M3: Azure adapters, seed and /api/diag/network. Do not run az or terraform commands that change Azure.` (paste `terraform output`)
- `Team, start M4. Run eval in mock mode, then give me the commands to run it against Azure. Tune the threshold and normalisation to meet the targets in data/README.md; report before/after.`
- `Team, start M5 (Live mode). Simulation path first over the memory and websocket transports, then SignalR, then microphone.`
- `Team, start M6. Walk HANDS_ON_LAB.md step by step against the app and the deployed infra, fix every mismatch, polish the iPad views, and update README.`
