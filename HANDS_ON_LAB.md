# Hands-on lab — Podium: earnings-call executive preparation and live-call assist

**Duration:** ~2 hours (prerequisites 15 · deploy 30 · isolation 10 · collateral 10 · Ask 10 · Flash cards 10 ·
Rehearsal 10 · Live 15 · Evaluation 10 · mock fallback 5)
**Audience:** solution architects, IR technology teams, security reviewers
**You will:** deploy the network-isolated, keyless environment the squad wrote in Terraform; prove nothing is
publicly reachable except the signed-in web app; ingest IR collateral and view it with highlights; practise
with Ask, Flash cards and a voice rehearsal; run a simulated live earnings call with an IR console and an
executive iPad view; and measure accuracy and latency.

> All company names, people, analysts and figures are fictional (Contoso Health, 4Q FY2026).
> Steps marked **(you or the squad)** change Azure or Entra ID: run them yourself, or ask the squad to run them
> from the Squad session (guardrail 12; you approve each `apply`). Steps marked **(human)** are run only by you.

---

## Architecture at a glance

```
iPad (Executive) ─┐                              ┌─► Foundry resource + project: chat, embeddings, realtime voice,
Laptop (IR)  ─────┼─HTTPS/WSS─► App Service ─────┤   transcription, (gpt-live-1), Document Intelligence, Speech  [private]
Browser (Admin) ──┘  Entra sign-in, roles        ├─► Azure AI Search: hybrid + semantic + synonym map             [private]
                     (only public surface)       ├─► PostgreSQL Flexible Server: blocks, PDF, page images, pgvector [private]
                                                 └─► Key Vault (optional)                                         [private]
```

Design principle: **approved collateral is the only source of truth.** Practice may grade and coach — always
citing approved blocks. Live never generates: it shows approved text verbatim after a human confirms.

---

## Module 0 — Prerequisites (15 min)

| Need | Check |
|---|---|
| Azure subscription: Owner, or Contributor + User Access Administrator | `az account show` |
| Rights to create an Entra app registration and assign app roles (or a colleague who has them) | Entra admin center |
| Azure CLI 2.70+, Terraform 1.9+, Git, `gh`, `zip`, `curl`, Python 3.12 | `az version`, `terraform version` |
| Developer tooling from **approved feeds only**: `.npmrc` from `.npmrc.example` (registry `<approved-npm-registry-url>`), Copilot CLI `<approved-copilot-cli-version>`, Squad CLI `<approved-squad-cli-version>`, `PIP_INDEX_URL=<approved-python-index-url>` | `npm config get registry`, `copilot --version`, `squad --version` |
| Model quota in your region for chat, embeddings, realtime voice, transcription (and `gpt-live-1` if used) | `./scripts/preflight.sh` |
| iPad (or a second browser window) and two test users: **exec-demo** (Executive) and **ir-demo** (IR + Admin) | |

```bash
git clone <your-repo-url> podium-earnings-qa && cd podium-earnings-qa   # M2 merged: infra/ exists
./scripts/preflight.sh <subscription-id> eastus2
```

**Windows: run every step from a bash shell on Windows: Git Bash or MSYS2 (MINGW64/UCRT64), not WSL bash** (and not
a separate PowerShell window): `az`, `terraform`, `gh`, `git`, the `./scripts/*.sh` scripts and
`copilot --agent squad`. The tested setup is MSYS2 UCRT64. Keep PowerShell 7 installed, because Copilot CLI uses it
internally on Windows. For a PowerShell script such as `Reconcile-PodiumRepo.ps1`, run
`pwsh -File ./Reconcile-PodiumRepo.ps1 ...` from the bash shell. The scripts do not set `MSYS_NO_PATHCONV` script-wide; prefix it (`MSYS_NO_PATHCONV=1 az ...`) only on
an `az` command that passes a `/subscriptions/...` resource ID.

**MSYS2 PATH:** set the Windows user environment variable `MSYS2_PATH_TYPE=inherit` so the shell sees the Windows
`PATH` (Git Bash does this by default). Open a new terminal after any `PATH` change and restart Copilot.

**Squad CLI on Windows:** `winget install --id bradygaster.Squad --exact` may not add `squad.exe` to `PATH`. If
`command -v squad` finds nothing in the bash shell, locate it:

```bash
find "$LOCALAPPDATA/Microsoft/WinGet/Packages" -maxdepth 3 -iname squad.exe
```

Then add the folder containing `squad.exe` to the Windows user `PATH` (Start > Edit environment variables for your
account > Path > New). Do the same for Python 3.12 and its `Scripts` folder if the python.org/winget installer did
not add them. Do not edit `PATH` in `~/.bashrc` with a Windows path. Without it the `squad_state` MCP server fails to start (`squad.exe: program not found`). Verify with
`squad --version` and `/mcp` showing `squad_state` connected.

### Multiple tenants / subscriptions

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

✅ **Checkpoint:** preflight shows tools ok, approved registry/versions reported, the app has no
`package.json`/`node_modules`/CDN scripts, providers registered, every model listed for your region, and
"no storage accounts", "no hub resources", "no relay service" for `infra/`.

---

## Module 1 — Deploy the squad-written Terraform (30 min)

1. **(you or the squad) App registration with app roles.** Create the registration and its three app roles:
   ```bash
   cat > app-roles.json <<'EOF'
   [
     {"allowedMemberTypes":["User"],"displayName":"Executive","value":"Executive","description":"Executive practice and live view","isEnabled":true,"id":"<new-guid-1>"},
     {"allowedMemberTypes":["User"],"displayName":"IR","value":"IR","description":"Investor Relations console","isEnabled":true,"id":"<new-guid-2>"},
     {"allowedMemberTypes":["User"],"displayName":"Admin","value":"Admin","description":"Ingestion, evaluation, diagnostics","isEnabled":true,"id":"<new-guid-3>"}
   ]
   EOF
   az ad app create --display-name "podium-earnings-qa" --sign-in-audience AzureADMyOrg \
     --enable-id-token-issuance true --app-roles @app-roles.json --query appId -o tsv
   ```
   Note the `appId` (→ `entra_auth_client_id`). Generate the GUIDs with `uuidgen`.
2. **Configure variables:**
   ```bash
   cd infra && cp terraform.tfvars.example terraform.tfvars
   ```
   Set `subscription_id`, `entra_auth_client_id`, required `tags`; keep `name_prefix = "podium"`. Set
   `voice_model` / `transcribe_model` to names and versions preflight listed (`transcribe_model` must be a REST transcription model such as `gpt-transcribe`; `gpt-realtime-whisper` is realtime-only and is the `realtime_transcribe_model` default for live mode). Optional: `enable_gpt_live = true`
   (region must offer `gpt-live-1`), `allowed_ip_cidrs`. If your subnet has no egress path, discuss
   `route_all_outbound_through_vnet` with the squad first (see `infra/README.md`).
3. **(you or the squad) Deploy:**
   ```bash
   terraform init
   terraform plan -out tfplan        # errors? paste them into the Squad session (KICKOFF_PROMPT.md "Plan errors")
   terraform apply tfplan            # ~20-30 minutes; model deployments are created one after another
   terraform output
   ```
4. **(you or the squad) Finish the app registration:** add the redirect URI and assign users.
   ```bash
   APP_URL=$(terraform output -raw app_url)
   az ad app update --id <appId> --web-redirect-uris "$APP_URL/.auth/login/aad/callback"
   ```
   Entra admin center → Enterprise applications → podium-earnings-qa → Users and groups: assign
   exec-demo → Executive, ir-demo → IR and Admin.
5. **Grant consent once.** Assignment is required on the enterprise app (`appRoleAssignmentRequired=true`), so
   users can't consent for themselves. Without consent, sign-in stops at Entra's **"Need admin approval"** page
   (AADSTS90094). Running `admin-consent` without an admin role fails with `Authorization_RequestDenied`.
   - **Preferred (tenant admin):** a **Cloud Application Administrator**, **Application Administrator** or
     **Privileged Role Administrator** grants tenant-wide consent:
     ```bash
     az ad app permission admin-consent --id <app-id>
     ```
     or Entra admin center → Enterprise applications → podium-earnings-qa → Permissions → **Grant admin consent**,
     or `https://login.microsoftonline.com/<tenant-id>/adminconsent?client_id=<app-id>`.
   - **No admin available (app owner):** the CLI must be signed in as the app-registration **owner**. Check the
     user, not just the subscription:
     ```bash
     az ad signed-in-user show --query userPrincipalName -o tsv
     az ad sp update --id <app-id> --set appRoleAssignmentRequired=false
     # each user who already has an app role signs in once and accepts consent (openid profile email)
     az ad sp update --id <app-id> --set appRoleAssignmentRequired=true
     az ad sp show --id <app-id> --query appRoleAssignmentRequired -o tsv   # true
     ```
     Users sign in again to verify. This creates **per-user** (Principal) grants only: every new user needs an
     app role **and** their own consent (repeat the toggle) or a tenant-wide admin grant.

   See [Unexpected error when performing consent](https://learn.microsoft.com/entra/identity/enterprise-apps/application-sign-in-unexpected-user-consent-error),
   [Grant tenant-wide admin consent](https://learn.microsoft.com/entra/identity/enterprise-apps/grant-admin-consent)
   and [Configure enterprise application properties](https://learn.microsoft.com/entra/identity/enterprise-apps/add-application-portal-configure).

✅ **Checkpoint:** `terraform output` shows `app_url`, `foundry_project_endpoint`, `postgres_fqdn`,
`private_endpoint_ips` (foundry, search, postgres) and `storage_accounts_created = 0`.

---

## Module 2 — Verify isolation (10 min)

Run from your laptop (outside the VNet):

```bash
RG=$(terraform output -raw resource_group)
SEARCH=$(terraform output -raw search_service)
FOUNDRY=$(terraform output -raw foundry_account)
PGFQDN=$(terraform output -raw postgres_fqdn)

# 1. Data planes are unreachable from the internet
curl -s -o /dev/null -w "%{http_code}\n" "https://$SEARCH.search.windows.net/indexes?api-version=2024-07-01"   # 403
nslookup "$PGFQDN"                                                                                               # resolves to a privatelink name

# 2. Public access disabled everywhere
az search service show -g "$RG" -n "$SEARCH" --query publicNetworkAccess -o tsv                               # Disabled
az cognitiveservices account show -g "$RG" -n "$FOUNDRY" --query "properties.[publicNetworkAccess, disableLocalAuth]" -o tsv   # Disabled  true
az postgres flexible-server show -g "$RG" -n "${PGFQDN%%.*}" --query "network.publicNetworkAccess" -o tsv    # Disabled

# 3. Zero storage accounts, zero hubs
az storage account list -g "$RG" --query "length(@)" -o tsv                                                   # 0
az resource list -g "$RG" --resource-type Microsoft.MachineLearningServices/workspaces --query "length(@)" -o tsv   # 0

# 4. The Foundry project exists (child of the Foundry resource)
az rest --method get \
  --url "https://management.azure.com$(az cognitiveservices account show -g "$RG" -n "$FOUNDRY" --query id -o tsv)/projects?api-version=2025-06-01" \
  --query "value[].name" -o tsv                                                                                  # the Podium project

# 5. Every resource type in the group
az resource list -g "$RG" --query "[].type" -o tsv | sort | uniq -c
```

Open `app_url` in a private window: you are redirected to Entra sign-in. In the portal, Search explorer fails
from your browser — it is outside the network. That is the point.

✅ **Checkpoint:** 403 from Search, `Disabled` everywhere, local auth disabled, 0 storage accounts, 0 hubs,
1 Foundry project, sign-in required.

---

## Module 3 — Deploy, ingest the collateral, use the viewer (10 min)

```bash
cd .. && ./scripts/package-app.sh          # (you or the squad) written by the squad in M2; zip deploy with Entra auth
```

On Windows, run it from your bash shell (not WSL bash or PowerShell).

The demo runs on **B1 without always-on** (the first request after idle is slow), and a nightly governance job stops
PostgreSQL (~05:05 UTC). Before a demo, start it and wait for `Ready`:
`az postgres flexible-server start -g <resource group> -n <postgres server name>`.

Sign in as **ir-demo** (Admin role) and call the admin API, or use the CLI from inside the VNet. There is no
Admin page yet: readiness is `GET <app_url>/readyz`, network diagnostics `GET <app_url>/api/diag/network`,
and ingest and seed are `POST <app_url>/api/admin/ingest` and `POST <app_url>/api/admin/seed` (readiness needs the Admin or IR
role; diag, ingest and seed need the Admin role). CLI: `az webapp ssh -g $RG -n $(terraform -chdir=infra output -raw app_name)`,
then `python -m app.ingest && python -m app.seed`. Re-ingesting an unchanged PDF is a no-op; after a chunker or
detection fix, run `python -m app.ingest --force` to create a new current version from the same PDF.

| Step | Expected |
|---|---|
| Readiness | Green: Search, PostgreSQL, chat, embeddings, Document Intelligence, voice, transcription |
| Network diagnostics | Every dependency host resolves to a `10.40.1.x` address, `private: true` — same as `private_endpoint_ips` |
| Ingest | 1 document, 43 pages; 32 focus-question blocks (26 standard + 6 redirects), 30 "if pressed" children, 5 placemats, 12 internal spans (11 notes + the cover legend); detection method `style` (or `marker` if background colour is not returned — see decisions log) |
| Seed | Index `podium-collateral` + synonym map `podium-synonyms`; 225 variants; 6 IR rules; 10 reminders; 5 personas |

Open **Viewer** → page 20 (FQ-003, 2 of 2):

| As | Expected |
|---|---|
| ir-demo (IR) | The grey line "[Internal] Actuarial range for Q1 MBR …" is visible and labelled *Internal* |
| exec-demo (Executive, iPad) | The same region is masked "Internal — hidden"; `GET /api/blocks/FQ-003` returns no `internal_notes`; requesting `?variant=full` returns 403 |

Click page 5 (Health Benefits placemat) → topic links jump to the detail pages.

✅ **Checkpoint:** counts match, internal text visible only to IR/Admin, placemat links work.

---

## Module 4 — Ask mode (10 min)

Sign in as **exec-demo** on the iPad → **Ask a question** (`/static/ask.html`). Type or paste a question and press **Ask** (or Ctrl/⌘+Enter). Ask each question; compare with the expected result. The
answer text must equal the approved bullets in `data/focus_questions.json`, and the page must be highlighted.

| # | Ask exactly | Expected | Shows |
|---|---|---|---|
| 4.1 | `What is your adjusted EPS guidance for fiscal 2027 and what are the key assumptions?` | **FQ-001**, page 8 highlighted, high confidence | Exact match |
| 4.2 | `Was the 88.9 MBR a surprise or in line with plan?` | **FQ-003**, page 19 | Paraphrase never indexed |
| 4.3 | `Was the fourth-quarter MCR in line with your expectations?` | **FQ-003** | Synonym map (MCR ↔ MBR ↔ medical cost ratio) |
| 4.4 | `Where did DCP end the year?` | **FQ-003-P2** "If pressed on prior-period development and reserves", page 20 | Synonym + if-pressed child |
| 4.5 | `Are you looking to sell the retail business?` | **FQ-R01**, badge **Deterministic · RULE-01** | IR rule before any model call |
| 4.6 | `How is January tracking?` | **FQ-R05**, **RULE-05** | Quiet-period protection |
| 4.7 | `What is your international expansion strategy in Europe?` | **Abstain** — "No approved answer." (nothing guessed; route to IR) | Never guesses |
| 4.8 | `Two quick ones on capital - first, how much buyback is assumed in the guide, and second, does that change your path to three times leverage?` | Two parts: **FQ-013** and **FQ-015** | Multi-part split |
| 4.9 | After 4.1, ask `What would put you at the low end of the EPS guide?` | **FQ-001-P1** (context = FQ-001) | Follow-up → if-pressed child |

Each answer shows the approved bullets verbatim, a **Confidence** badge (plus a **Swapped by guard** label when a
retrieval guard answered a different block than the picker chose, followed by the picked block ID, for example
"Swapped by guard · picked FQ-001-P1"; shown to IR and Admin only, and the confidence is the picker's score for
that original pick, so the badge then names it, for example "Confidence 87% · for FQ-001-P1"; tap or press Enter on
the label to read that explanation, tap again to hide it). IR and Admin
may see "Weak retrieval match · check before confirming" on an answer whose search score is low. It is a prompt to
read the answer before confirming, not a verdict, and Executives never see it. Then the page image with the block
highlighted (Executives always get the redacted image; IR gets a **Show internal** toggle), **If pressed**
follow-ups, **See placemat**, and **Alternative candidates** (select one to switch the displayed block; **Back to
best match** returns). A multi-part question shows one section per part; a later part that names no topic of its own (for
example "is acuity stabilizing?") is searched using the topic said earlier in the question ("On Medicaid - …"), and
the model choosing among candidates sees the part as asked, with that topic only as labelled context it may ignore.
The part text shown stays as asked. A single-part question is never changed this way, and generic
words from a greeting ("congrats on the quarter", "thanks for the results") are never carried. If the splitter drops a
topic preamble from the first part ("On medical cost, was the 88.9 in line with plan?" becomes "was the 88.9 in line
with plan"), and that part names no topic of its own, the first part is searched with that topic too
(`TOPIC_CARRY_PART0=true`, the default). The model still sees the first part exactly as asked, with no added topic
context, and an if-pressed follow-up it picks is not swapped to its parent block when only the added topic
brought the parent in. With `TOPIC_CARRY_PART0=false` the first part is never changed. After an answer, the **Follow-up to …**
checkbox sends that block as context (4.9). Before the seed has run, Ask shows a "not seeded" message (HTTP 503).

Expand **Timings** for 4.2 (`rules_ms`, `embed_ms`, `search_ms`, `pick_ms`, `pg_ms`, `total_ms`). Voice input
is not in the Ask page yet (`POST /api/practice/transcribe` exists; the microphone button arrives later).

Each asked question is logged to `match_log` (question text, candidate IDs, scores, timings) for audit and
evaluation. **Retention:** `match_log` rows from Ask and Rehearsal (and, from M6, Live) are deleted after
`ATTEMPT_RETENTION_DAYS` (default 30) days, by the same startup-then-daily purge as practice attempts. Rows the
evaluation suite writes (`mode` = `eval`, synthetic questions from `data/` only) are kept for Module 8.

✅ **Checkpoint:** 9/9 outcomes; no answer text differs from the approved text; Executive never sees internal text.

---

## Module 5 — Flash cards and answer grading (10 min)

**Practice** (`/static/practice.html`, linked from Home and Ask) → section *Health Benefits* → **Get card** until
you reach card **FQ-003** (or filter by executive; *Weakest first* serves your lowest-scoring cards). Paste each
answer from `data/practice_answers.jsonl` and press **Grade my answer** — or choose **Voice**, record, then check and
edit the transcript before grading — and compare the scorecard. **Next card** loads another. Voice recordings are
sent as WebM, MP4, Ogg, MP3 (`audio/mpeg`) or WAV, which is what Edge, Chrome, Safari and Firefox record; any other
type returns HTTP 415.

| Answer | Expected scorecard |
|---|---|
| **PA-005** (voice paraphrase: "eighty-eight point nine percent …") | All 4 key points **covered** — a correct paraphrase with spoken numbers is not penalised |
| **PA-006** ("came in at 88.6%") | KP1 **incorrect** — figure check: expected 88.9%, found 88.6%; others covered |
| **PA-007** (omits "no moderation assumed") | KP4 **missing** (required); score 3/4 |
| **PA-008** (vague MBR, contradiction on moderation) | KP1 **partial**, KP4 **incorrect** with a verbatim evidence quote |

Then card **FQ-006** with **PA-016** ("a little over 26 million … grow meaningfully") → KP1 **partial**, not
incorrect (approximation within precision), and KP2 **incorrect** (contradiction). Each point links to its page; coaching tips are labelled **AI coaching** and
cite block IDs/pages.

The grader's verdicts always pass deterministic guards: a model `incorrect` needs a verbatim evidence quote and
becomes **partial** when that quote states the key point's approved figures correctly; a `covered` on a key
point without figures needs a quote that shares a content word with it, else it is **partial**. Coaching tips
may only state figures the card's key points approve (`$1.2B` and `1.2 billion dollars` count as the same
figure; page numbers and years are not figures); other tips are dropped, and if none are left the scorecard
shows no coaching. Set `COACHING_FIGURE_POLICY=drop_all` to drop every tip that states a figure. A tip can still
pair an approved figure with the wrong metric: `python -m app.practice.grading_eval --coach --out eval.json`
counts these (`coaching.wrong_metric_suspects`) and lists each kept figure tip per answer for review.

✅ **Checkpoint:** wrong figure caught, omission caught, paraphrase accepted.

Each graded answer is stored as a `practice_attempt` row and deleted after `ATTEMPT_RETENTION_DAYS` (default
30) days; the app purges at startup and then daily. 30 days is the demo default; in production the customer's
IR/Legal sets the retention period.

**IR key-point review (IR or Admin):** the grader scores against each card's stored key points. On the Practice page, switch the mock role to IR on Home, open a card and use **Key-point review** → **Load key points for this card**. Edit the text or **Required** and press **Save changes**, or press **Approve as is**; the reviewer and time are shown. The next grade uses the reviewed text. Executives do not see the section and the API returns 403. (API: `GET /api/flashcards/FQ-003/key-points`; `PATCH .../key-points/FQ-003-KP1` with `{"text": "...", "required": true}`, an empty body approves as is.)

---

## Module 6 — Rehearsal voice simulation (10 min)

**Rehearsal** → persona **Avery Chen (Fabrikam Securities)**, section *Enterprise*, provider **realtime**.

1. The analyst asks about the 2027 EPS range. The side panel shows FQ-001's approved bullets and figures
   ($7.40–$7.60, 87.0%–87.5%, ~$2.0 billion) from PostgreSQL.
2. Answer aloud. The analyst follows up on the top versus bottom of the range (FQ-001-P1).
3. The coach returns a scorecard (same grader as Module 5) and grounded tips with page citations.
4. If `gpt-live-1` is deployed: switch provider to **gpt-live** and repeat. Interrupt the analyst mid-question —
   full duplex means it listens while speaking. Transcripts stream; turn ends are inferred by the app.

**Rehearsal page (`/static/rehearsal.html`).** Pick a persona (`GET /api/rehearsal/personas`), sections and
provider, then start. Answer by typing (Ctrl+Enter) or with the microphone (**Use microphone**; **Push to talk** or
**Mute**; **Release microphone** frees it). Analyst audio plays when the server sends it; in mock mode tick *Speak
analyst text aloud* for the browser voice. The transcript labels the analyst **AI analyst (simulated)** and the coach
**AI coaching**; the side panel shows the approved bullets and figures from the server for each question the analyst asks, and "No approved answer" when Podium finds none (it never keeps the previous answer). The server looks up each analyst question itself from the analyst's transcript (the model has no lookup tool); feedback such as "Thanks, that's helpful." leaves the panel as it is, and each answer is graded against the question it answered. If the socket drops, the page reconnects to the same session (backoff 1 s, 2 s, 4 s, then 8 s) for up to the server's
60 s resume window and restores the transcript and scorecards; after that, or on close code 1008, it offers *Start a
new rehearsal*. The 30-minute limit and a 409 provider error show a clear message.

**Backend API.**
`POST /api/rehearsal/sessions` with `{"persona_id": "AN-1", "sections": ["Enterprise"], "provider": "realtime"}`
returns `{session_id, persona, provider, ws_url, max_minutes, labels, resume_grace_s}`; `provider` defaults to `VOICE_PROVIDER`. A provider
that is unknown or not deployed returns `409` with the reason (no silent fallback). Then open the WebSocket
`/ws/rehearsal/{session_id}` (owner only; Admin cannot join someone else's session; one connection at a time; 30
minutes maximum in total). If the socket drops, reconnect to the same URL within `resume_grace_s` (60 s,
`REHEARSAL_RESUME_GRACE_S`): the first frame is `session.resumed` with the turns so far, the analyst is re-primed
with recent turns as text, and an unanswered question is asked again; after the grace it closes with 1008 and reason `session_unavailable` (the same for an unknown, finished, expired, busy or
another user's session; the socket is accepted first so the browser sees the code).
Browser frames: `audio` (base64 PCM16 mono 24 kHz), `text` (a typed answer, used in mock mode
and tests) and `end`. Server frames: `transcript` (analyst "AI analyst (simulated)" and coach "AI coaching" are
labelled), `figures.panel`, `scorecard` (labelled "AI coaching"), `status`, `audio`/`audio.clear`, `error`,
`heartbeat` (every `WS_HEARTBEAT_S`, 20 s; ignored by the page) and
`session.closed`.

**Socket guard (every app WebSocket, `app/ws_guard.py`):** the handshake must carry an `Origin` of the app's own host
(`WEBSITE_HOSTNAME` on App Service, where the request `Host` header is not trusted; the request host locally) or one
listed in `WS_ALLOWED_ORIGINS`, and a principal with an allowed role, else the socket is accepted and closed
`1008 session_unavailable`. A frame over `WS_MAX_FRAME_BYTES` (1 MiB) closes `1009 too_big` and nothing after it is
read. More than `WS_MAX_FRAMES_PER_S` (50 per second, burst `WS_FRAME_BURST` 100) frames or more than
`WS_MAX_BYTES_PER_S` (512 KiB per second, text counted in UTF-8 bytes) closes `1013 rate_limited`. A route may set
lower caps of its own, never higher. The rate state belongs to the session and user, not the socket, so a reconnect
does not get a fresh burst. After 1009/1013 the page reconnects and resumes like any other drop; a reconnect within
1 s of the close, or while the closed socket is still being torn down, is closed `1013` again and the page retries.

Each turn is stored as it happens (`rehearsal_session`, `rehearsal_turn`). **Retention:** sessions
and their turns are deleted `ATTEMPT_RETENTION_DAYS` (default 30) days after they started, open or ended;
there is no per-user delete feature. The realtime model receives only the question bank (block IDs, topics, questions and follow-up triggers) and
grading results (score and per-point verdicts), never figures or answer text. In mock mode the analyst is driven by typed text:
it picks questions from the question bank and the real grader scores each answer. The `gpt-live` provider is built
and tested offline against a fake server only; it is not deployed.

✅ **Checkpoint:** persona voice works through the app (browser holds no Azure token), figures on screen come
from the approved block, feedback cites pages.

---

## Module 7 — Live call assist (15 min)

Setup: **IR console** (`live-ir.html`, linked from Home for IR and Admin) on the laptop as ir-demo; **Executive
view** (`live-exec.html`) on the iPad as exec-demo. IR creates a session: **Script → SIM-A**, speed ×1, **Who
confirms → IR**, then **Create session**; **Copy** the Executive view link (or **Preview** it) and open it on the
iPad, then press **Start**. The console URL (`live-ir.html#session=…`) lets a second IR or Admin join the same
session. The console lists who is viewing. Reminder cards appear on the IR console; the iPad shows a card only after IR
taps **Show to executive**. The **Analyst**, **Executive**, **Operator** and **Follow-up** buttons tell Podium who
is speaking when the script or the audio gets it wrong. Each proposal is labelled **Podium proposal**; tap it to read
that an AI model picked the block from the approved answers (or that an IR rule did, labelled **IR rule · RULE-xx**)
and that the text is the approved collateral, word for word. It shows its **Confidence** (and the tap-to-show guard
and weak-retrieval labels from Module 4; after a guard swap the badge names the block the confidence belongs to, for
example "Confidence 87% · for FQ-001-P1"). An abstain reads "No approved answer — IR alerted" with the hint "Podium
found no approved answer above the 70% threshold and did not guess. Use Override… to choose one, or answer without
the iPad."; any near misses are listed as *Closest approved answers (not proposed)*. As soon as the analyst's
question ends, the console adds the question, by number only, reading "Searching approved answers…" with a small
spinner; once Podium has split the question it shows the question's words and its parts, and each part reads
"Searching approved answers…" (its heading says *searching*) until its proposal or abstain arrives. It never
shows answer text or candidates while searching, and nothing changes on the iPad. A screen reader hears
"Question N: searching approved answers." once, and only if the
lookup is still running after a moment. If the console loses its connection the searching line goes; after the
reconnect it comes back for parts still being looked up. A part with no proposal that is not being looked up (for
example one IR already overrode) reads "No Podium proposal yet." Each part of a multi-part
question appears as soon as its own lookup finishes;
if a lookup fails partway, the parts already shown stand and the rest abstain. A lookup that does not answer within
a few seconds counts as failed, so the part shows "No approved answer — IR alerted" instead of stalling the call. On a narrow screen (iPad
landscape or smaller) the reminders sit under the transcript, and the transcript follows new lines only while you
are at its end; it never scrolls the page. Errors from the **Override…** dialog appear inside the dialog. The iPad
shows only the approved bullets, the redacted page with the block highlighted and, under a **Reminders from IR**
heading, the cards IR chose to show; if its connection drops it shows "Connection lost. The answer below may be out
of date. Reconnecting…", dims the answer, and redraws itself when it reconnects. A link to a session that has ended
(or never existed) reads "This live session isn't available. It may have ended. Ask IR for a new link."
Optional: create a second session with **Who confirms → Executive**. When a proposal is ready the iPad keeps the previous
answer and shows only a small banner with the question number and part ("Question 2 · Part 1 · Podium proposal
ready") and **Confirm**, never the analyst's words; the approved text appears only after the tap. Clearing or
taking offline another part leaves the iPad as it is; only the part on display clears it. IR can still act on
any question that is open, not only the
latest one. Reload either page mid-call: it redraws the display, the open candidates and the reminder cards.

| Moment in SIM-A | Expected |
|---|---|
| Operator intro, then Avery Chen asks about the EPS range | Transcript streams; about 0.7 s after she stops, the console shows the question as searching, and candidates follow her last word within the single-part budget of about 3.2 s (p95; M6 Azure reruns 3 + 4 measured last-word p95 of 2406 ms single-part and 3761 ms multi-part against the 3.2 / 4.2 s budgets); **FQ-001** proposed. Click **Confirm** → iPad shows FQ-001 within ~300 ms |
| "What gets you to the top end versus the bottom end?" then "how much of that lands in the first half?" | Follow-up → **FQ-001-P1**; nested follow-up → **FQ-001-P2** |
| Taylor Brooks' two-part medical cost question, then crosstalk | Two parts: **FQ-003** and **FQ-003-P1**; the "Sorry - go ahead" crosstalk is not treated as a question; reminder **Medical cost ratio** |
| Riley Park: selling season + 340B contract pharmacy | **FQ-007** and **FQ-025-P1**; reminder card **340B** on the console; tap **Show to executive** and it appears on the iPad |
| Jamie Rivera on a noisy line: Medicaid | **FQ-019-P1**, then **FQ-019** or **Abstain** (the noisy second part may fall below 70%; Podium never guesses); reminder **Medicaid** |
| Casey Novak: stars, then MA margin target | **FQ-004**, then **FQ-005-P1**. **Override drill:** click **Override…**, pick **FQ-005** (or tap it under *Other approved answers*) and click **Show this answer** — the iPad switches |

Run **SIM-B**: press-report question → **FQ-R01** (deterministic, rule fires mid-sentence); GLP-1 interruption →
**FQ-009-P1** + reminder **GLP-1**; Europe → **Abstain**, click **Take offline** (the iPad clears quietly; it
never shows "offline" text);
regional client → **FQ-R04**.

Open **Discussion tracker** (open vs answered questions) and **Audit** (**Load selection audit**): every proposal vs IR selection with
actor, role, action and latency.

**Microphone source:** create a session with **Source → Microphone** (there is no script or speed choice; **Who
confirms** still applies). Before you press **Start**, tell everyone on the call that it is being transcribed (the
console reminds you: "Let everyone on the call know it is being transcribed."). Audio is sent for transcription and is
not recorded; the transcript text is saved with the session. Press **Start**; the browser asks for the microphone on
that click. The session panel
shows a red **Microphone on** badge while the microphone is held, the connection state ("Not connected yet…",
"Live: your microphone is being sent for transcription.", or "Not connected. Reconnecting the microphone in N s…")
and the transcription input (*unavailable*, *reconnecting* or *ok*). **Turn microphone off** releases it; **Use
microphone** takes it again while the session runs (for example after a reload). If the browser blocks the
microphone, the console says so: allow it in the site settings and press **Start** again (the session stays
*created*), or **Use microphone** if the session is already running. Only one console can
send audio per session; a second one reads "The microphone could not connect. Another console may already be
sending audio…". **Stop**, or the end of the session, releases the microphone. Read an analyst line aloud;
the transcript arrives after each pause (the app commits the audio itself; there is no server VAD). Press
**Analyst** first: microphone transcripts carry no speaker, so IR's speaker buttons say who is talking. In mock
mode each pause transcribes as the next SIM-A line, so any speech works. A microphone session shows the input as
*unavailable* until the microphone is connected and transcription is up. If transcription drops, the console
shows the input as *reconnecting* (it retries with backoff) and audio is dropped until it is back. A call can
outlast the service's 60-minute transcription session: about 5 minutes before the limit the app opens a new
session and moves the audio to it at the next pause, with no gap, so the input stays *ok*. If renewal keeps
failing, the app logs a warning and the expiry falls back to *reconnecting*. Each
detected question is logged to `match_log` with mode `live` and deleted after `ATTEMPT_RETENTION_DAYS`
(Module 4). The session itself (`live_session`), its event log including partial transcripts (`live_event`)
and the Audit rows (`selection_audit`) are deleted after the same window; transcripts never appear in the logs.
**Transcript retention:** transcripts are stored in PostgreSQL only and are kept for `ATTEMPT_RETENTION_DAYS`
(default 30) days from the session's `created_at`, open or ended, then removed by the same startup-then-daily
purge as practice attempts.

| Measure | Target |
|---|---|
| Analyst's last word → first candidate, single-part questions (p95; what you see) | about 3.2 s |
| Analyst's last word → first candidate, multi-part questions (p95; what you see) | about 4.2 s |
| Gate: question close → first candidate, single-part questions (p95, ≥ 100 samples) | ≤ 2.5 s |
| Gate: question close → first candidate, multi-part questions (p95, ≥ 1 sample; provisional below 30) | ≤ 3.5 s |
| IR click → iPad render | < 300 ms |

The question closes about 0.7 s after the analyst's last word (the end-of-question wait, reported separately
as `question_end_ms`). The gate is timed from the close, so it leaves that wait out; the last-word rows add it
back and are the numbers to quote when you demo or describe Podium. `python -m app.eval --suite live` reports,
for each bucket, n, p50, and p95 with the max beside it for both, plus the end-of-question wait and any question
whose published part count differs from the script label. Single-part and multi-part go by how many parts
Podium published for the question. This split target is a deliberate change from the original single 2.5 s
target (Rob, M6). It was **met** on Azure on 2026-11-27 (`search`, reruns 3 + 4 combined, timed from the close):

| Bucket | n | Gate p95 (max) | Last-word p95 (max) |
|---|---|---|---|
| Single-part | 204 | 1634 ms (3430) | 2406 ms (4135) |
| Multi-part | 51 | 3059 ms (3207) | 3761 ms (3910) |

Multi-part n ≥ 30, so the result is no longer provisional. The same reruns accepted the E-116 topic carry with a
waiver: `search` accuracy came in 0.43 below re-run 2 (140.86 vs 141.29; 0 wrong answers, inside re-run 2's
own 139–143 range), and E-116 part 0 still abstains in 2 of 7 runs on `search`.

✅ **Checkpoint:** 17 questions (20 sub-questions) handled, reminders shown, override reflected, audit complete.

---

## Module 8 — Evaluation dashboard and A/B retriever (10 min)

**Admin → Evaluation → Run all** with retriever **both**.

| Metric | Target |
|---|---|
| Top-1 accuracy, in-scope (paraphrase, synonym, follow-up, redirect) | ≥ 90% |
| Abstain precision | ≥ 95% |
| Redirect recall | 100% |
| Grading: `missing` recall | ≥ 90% |
| Grading: false-incorrect on correct paraphrases | ≤ 5% |
| Live: p95 analyst's last word → first candidate (what you see; budget) | single-part about 3.2 s; multi-part about 4.2 s |
| Live gate: p95 question close → first candidate | single-part ≤ 2.5 s (≥ 100 samples); multi-part ≤ 3.5 s (≥ 1 sample; PROVISIONAL while n < 30) |

Compare **search** vs **pgvector**: synonym recall and multi-part coverage usually favour Azure AI Search
(semantic ranker + synonym map); discuss what it would take to augment an existing pgvector app instead. Change
`MATCH_CONFIDENCE_THRESHOLD` to `0.50`, re-run retrieval, and discuss the abstain-precision trade-off that IR owns;
set it back to `0.70`. In Application Insights, follow one `practice.ask` request across its spans. In the demo,
query access is open, so Logs and Application Insights work from the Azure portal outside the VNet with Entra
sign-in plus RBAC (e.g. Reader / Log Analytics Reader on the resource group); ingestion stays private-only and
local auth is disabled. In production (CVS), set AMPLS query access to PrivateOnly, disable public query on the
workspace and Application Insights, and query over a private network path or jumpbox (see `infra/README.md`,
Monitoring).

✅ **Checkpoint:** targets met at 0.70; you can explain the A/B result and the threshold trade-off.

---

## Module 9 — Offline mock-mode fallback (5 min)

If Azure, the network or the venue Wi-Fi fails, run the identical demo on a laptop:

```bash
python3.12 -m venv .venv && source .venv/bin/activate
pip install --index-url <approved-python-index-url> -r requirements.txt
./scripts/run-local.sh            # MOCK_AZURE=true AUTH_MODE=mock → http://localhost:8000
```

Use the role switcher (Executive / IR / Admin). Ingestion uses `data/collateral_layout.json`; in mock mode
`./scripts/run-local.sh` defaults `INGEST_ON_STARTUP=true`, so collateral is ingested automatically at startup.
The voice coach is text-driven; SIM-A and SIM-B replay exactly as in Module 7.

✅ **Checkpoint:** Modules 3–8 behaviours reproduce offline (mock metrics are reported separately).

---

## Clean up

```bash
cd infra && terraform destroy        # (human)
az ad app delete --id <appId>        # (human) optional
```

---

## 15-minute demo talk track

| Min | Show | Say |
|---|---|---|
| 0–1 | Architecture + Admin → Network diagnostics | "Everything except the signed-in web app is private and keyless — and there isn't a single storage account." |
| 1–3 | Viewer page 20 as IR, then as Executive | "IR's collateral is the source of truth. Internal notes never reach the executive or any model." |
| 3–5 | Ask 4.2, 4.3, 4.5, 4.7 | "It matches meaning and finance vocabulary, rules fire before AI, and when it isn't sure it says so." |
| 5–7 | Flash card FQ-003 with PA-006 and PA-005 | "Grading catches a wrong figure but accepts a correct paraphrase — measured on labelled answers." |
| 7–9 | Rehearsal with Avery Chen (realtime, then gpt-live) | "A realistic analyst by voice; numbers always come from the approved page on screen." |
| 9–13 | Live SIM-A (first two analysts) + override; SIM-B rumor | "IR stays in control: the executive sees only approved text that IR confirmed, in well under a second." |
| 13–15 | Evaluation A/B + audit log | "Accuracy, abstention, grading and latency are measured, and every decision is auditable." |

---

## Troubleshooting

| Symptom | Fix |
|---|---|
| `terraform apply` fails on a model deployment | Region/quota or model name/version: rerun preflight; change `location` or the model variable |
| Plan or apply errors in `infra/` | Paste the error into the Squad session ("Plan errors" prompt); the Infra member fixes it |
| Someone suggests creating a hub to unlock a Foundry feature | Don't: hubs are the legacy model and bring a storage account the policy blocks. Use the Foundry project; log the gap |
| Policy denial during apply | Read the policy name in the error; add required `tags` or adjust the matching variable after a decision |
| Sign-in loop or 401 | Redirect URI missing (Module 1 step 4), ID tokens not enabled, or the user has no app role |
| Entra shows "Need admin approval" at sign-in | No consent yet while assignment is required — Module 1 step 5 (tenant admin grant, or owner toggle if no admin). `admin-consent` returning `Authorization_RequestDenied` means you lack an admin role |
| Executive sees "Access denied" on Admin/IR pages | Expected — role-based UI; sign in as ir-demo |
| App is slow on the first request, or readiness is red for PostgreSQL the morning of a demo | The demo runs on **B1 without always-on** (first request after idle is slow), and a nightly governance job stops PostgreSQL (~05:05 UTC). Start it and wait for `Ready`: `az postgres flexible-server start -g <resource group> -n <postgres server name>`, then `az postgres flexible-server show -g <resource group> -n <postgres server name> --query state -o tsv`. The app rebuilds its database pool on the next request once the server is back, so no app restart is needed. Open the app a few minutes before you present |
| Readiness red for PostgreSQL right after deploy | Entra admin/role propagation: wait 5 minutes, restart the app |
| Diagnostics shows a public IP for a host | Private DNS zone link missing (BYO VNet): link the zone or fix `existing_private_dns_zone_ids` |
| Build fails installing packages / sign-in fails with route-all on | No egress path from `snet-app`: see `infra/README.md` egress notes |
| Ingest reports detection method `marker` | DI did not return background colour for the API version used; the `[Internal]` fallback is active — expected and safe |
| Ingest reports `internal_unclassified` > 0 | Grey highlight found that overlaps no paragraph text (a count only, never text); check the PDF for stray highlight. Any grey over paragraph text, or `[Internal]` anywhere in it, hides the whole paragraph (fails closed) |
| Live view not updating | WebSockets blocked by a proxy: try a hotspot; the views reconnect automatically |
| No sound in Rehearsal on iPad | Tap the page once (Safari audio unlock); check mic permission |
| `gpt-live` option missing | `enable_gpt_live = false` or region lacks the model; use `realtime` |
| Need to inspect Search/PostgreSQL directly | By design not from a laptop; use the Admin pages or SSH into the app |
| `npm`/`npx` suggested by anyone for the app | Not allowed: the front end is vanilla JS with no build step |
