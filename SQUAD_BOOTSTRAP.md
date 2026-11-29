# SQUAD_BOOTSTRAP.md — Podium: Earnings-Call Executive Preparation and Live-Call Assist

> Read this file completely before proposing a plan. It is the source of truth for scope,
> architecture, contracts and guardrails. Record any deviation in `.squad/decisions.md`
> with a rationale **before** acting on it.

---

## 1. Mission

Build **Podium**, a full, demo-ready application that helps executives prepare for the Q&A portion of a
quarterly earnings call and assists Investor Relations (IR) during the live call.

**Design philosophy: approved collateral is the only source of truth.**

- **Practice** may *generate* coaching and grading, but every judgement is grounded in, and cites, an
  approved block (ID + page).
- **Live** mode *never* generates answers. It shows approved text verbatim, and a human (IR or the
  executive) confirms what is shown.

| Capability | User | What happens |
|---|---|---|
| **Collateral ingestion + viewer** | Admin, IR | The IR focus-questions PDF is parsed into approved blocks (focus question, "If pressed on …" follow-ups, placemats); internal-only text is detected and redacted; the viewer opens the page and highlights the block |
| **Ask** (practice) | Executive | Type or speak a question → matched approved answer, alternatives, confidence, supporting page highlighted |
| **Flash cards + grading** (practice) | Executive | App shows a focus question → executive answers by voice or text → point-by-point scorecard (covered / partial / missing / incorrect) with page links |
| **Rehearsal simulation** (practice, voice) | Executive | An AI analyst persona asks questions and "if pressed" follow-ups by voice; a coach gives grounded feedback; figures always shown on screen from the approved block |
| **Live call assist** (prototype) | IR (laptop) + Executive (iPad) | Scripted simulation or microphone → transcription → question segmentation → candidate approved blocks → IR confirms/overrides → executive view updates over WebSocket; reminder cards; discussion tracker; full audit |
| **Evaluation** | Admin | Retrieval, grading and latency metrics; A/B of two retrievers; results stored |

The demo company, people and numbers are **fictional** (Contoso Health, 4Q FY2026). Data lives in `data/`
(see `data/README.md`).

---

## 2. Non-negotiables (guardrails)

1. **Approved collateral is the only answer source.** Any answer text shown to a user is read from
   PostgreSQL by block ID — never model-written. Models may only (a) choose among candidate IDs returned
   by retrieval, (b) split a multi-part question into sub-questions, (c) grade and coach in Practice,
   (d) voice an analyst persona in Rehearsal. Model output is always structured JSON validated against
   a schema; an ID outside the candidate set is treated as "abstain".
2. **Live never generates.** No generated prose, grading or coaching appears in live mode. The executive
   view shows only approved text that IR (or the executive) has confirmed.
3. **Deterministic IR rules run first.** `ir_rules.json` keyword rules are evaluated before retrieval. A
   hit returns its redirect block with `rule_id` and `deterministic: true`, with no model call.
4. **Abstain explicitly.** Below `MATCH_CONFIDENCE_THRESHOLD` (default `0.70`), or when the model returns
   `null`, the response is `abstained: true` — "No approved answer — IR alerted". Never guess.
5. **Internal-only text never leaks.** Text detected as internal (grey highlight, or the `[Internal]`
   marker fallback) is excluded from the search index, embeddings and every model prompt, and is never
   returned to the Executive role (API responses *and* page images). IR/Admin may see it, clearly marked.
6. **Figures come from the screen, not from speech.** In Rehearsal and Live, any number the executive
   needs is displayed from the approved block. Never trust a figure spoken by a voice model.
7. **Keyless and private.** `DefaultAzureCredential` with the App Service **system-assigned managed
   identity**. Local/key auth is disabled on every service. No API keys, SAS tokens, passwords or
   connection strings with secrets anywhere (App Insights connection string is not a secret and is allowed).
   All data planes are reached over private endpoints; the only public surface is the web app, behind
   Entra ID sign-in.
8. **No Azure Storage accounts for app data or features.** The basis is the subscription policy that
   disables public network access on storage. The app avoids storage entirely: no blob indexers, no
   Functions, no Agent Service, no ARM/Bicep deployment scripts, no Foundry features that require a storage
   connection. The source PDF ships in the repo and, after ingestion, is stored in PostgreSQL (`bytea`).
   **One exception (#145): a single Terraform-state-only storage account**, created from its own root
   `bootstrap/state/` (never in `infra/`), with public network access disabled; a blob private endpoint and
   `privatelink.blob.core.windows.net` zone linked to the VNet; shared key disabled (Entra only, backend
   `use_azuread_auth = true`); blob versioning and soft delete on; a `CanNotDelete` lock. Terraform runs
   from a self-hosted GitHub Actions runner (small Linux VM in a tools subnet, no public IP, managed
   identity, started on demand); agents may trigger the plan workflow, only the human runs apply.
9. **Foundry projects only — never hubs.** Use the current Microsoft Foundry resource model: one
   **Foundry resource** (`Microsoft.CognitiveServices/accounts`, kind `AIServices`, project management
   enabled) with a **Foundry project** as its child (`Microsoft.CognitiveServices/accounts/projects`).
   Do **not** create or reference hub-based projects: no `Microsoft.MachineLearningServices/workspaces`
   (kind `Hub` or `Project`), no `azurerm_machine_learning_workspace` or the azurerm Foundry hub/project
   resources, no `azure-ai-ml` SDK, no project connection strings. See §3.1.
10. **No Foundry Agent Service, no multi-agent runtime** in the app. Podium is a fixed, testable pipeline
    with explicit function calls.
11. **Organizational package restrictions.**
    - **No npm in the app:** no `package.json`, no `node_modules`, no `npm`/`npx` commands, no CDN
      `<script src="http…">` tags, nothing vendored from npm. Front end = plain HTML/CSS/vanilla JS with
      **no build step**. (PDF.js is an npm package — not allowed; see §3.3.)
    - **Python:** every package pinned to an exact version in `requirements.txt`, installed only from the
      approved index (`PIP_INDEX_URL=<approved-python-index-url>`).
    - **Developer tooling:** Copilot CLI and Squad CLI come only from the org-approved npm feed at approved,
      pinned versions. Upgrade only to approved versions.
12. **The squad writes and deploys the Terraform, with guardrails.** Agents author everything in `infra/` (§9)
    and run `terraform init`, `fmt`, `validate`, `tflint`/`checkov`, `plan` and `apply`, plus the `az` commands
    needed to deploy and operate the demo (`scripts/preflight.sh`, `scripts/package-app.sh`, provider
    registration, the Podium app registration and its user assignments, and any read). Before every command
    that changes Azure or Entra ID:
    - confirm `az account show` is the demo subscription (`subscription_id` in `infra/terraform.tfvars`);
    - apply only a saved plan (`terraform plan -out tfplan`, then `terraform apply tfplan`), after posting the
      plan summary (add / change / destroy counts and any replacements) in the session;
    - **stop and ask the human** if the plan destroys or replaces anything, touches a resource outside the demo
      resource group, or changes names, SKUs or network posture.
    Infrastructure changes go through Terraform only, never ad hoc `az` or MCP edits (no drift).
    **Human only, never an agent:** `terraform destroy`, `az group delete`, deleting resources or role assignments
    outside Terraform, anything outside the demo subscription, and tenant-wide Entra ID settings. The human
    approves each `apply` at the Copilot CLI permission prompt unless they allowed it when starting the session
    (`README.md` step 6).
13. **Offline-first.** `MOCK_AZURE=true` runs the whole app locally with no Azure access and canned model
    behaviour (§3.9). All tests run in mock mode.
14. **Synthetic data only.** Never add real company names, real people or real financials.
15. **Human approval gates.** One PR per milestone; the human reviews and merges. Log decisions.

---

## 3. Architecture

```mermaid
flowchart LR
  subgraph Clients
    EX[Executive<br/>iPad Safari]
    IRC[IR console<br/>laptop]
    ADM[Admin<br/>browser]
  end
  subgraph Public[Only public surface]
    APP[App Service Linux<br/>FastAPI + static UI + WebSockets<br/>Easy Auth: Entra ID, roles Executive/IR/Admin]
  end
  subgraph VNet[VNet - private endpoints only]
    FDY[Foundry resource + Foundry project<br/>chat, embeddings, realtime voice,<br/>transcription, optional gpt-live-1,<br/>Document Intelligence, Speech]
    SRCH[Azure AI Search<br/>hybrid + semantic + synonym map]
    PG[(PostgreSQL Flexible Server<br/>blocks, PDF bytea, page images,<br/>pgvector, sessions, audit, eval)]
    KV[Key Vault - optional]
  end
  EX -- HTTPS / WSS --> APP
  IRC -- HTTPS / WSS --> APP
  ADM -- HTTPS --> APP
  APP -- VNet integration --> FDY & SRCH & PG & KV
```

Browsers talk only to the app (HTTPS + native WebSockets). The app proxies all audio to Foundry; browsers
never connect to Azure AI services directly.

### 3.1 Microsoft Foundry resource model (no hubs)

| Layer | Use | Resource type |
|---|---|---|
| **Foundry resource** | Model deployments, Document Intelligence, Speech, networking, RBAC, private endpoint | `Microsoft.CognitiveServices/accounts` — kind `AIServices`, `allowProjectManagement: true`, custom subdomain, system-assigned identity, public network access + local auth disabled |
| **Foundry project** | Evaluation runs and tracing for Podium | `Microsoft.CognitiveServices/accounts/projects` (child of the resource; needs no storage account or Key Vault) |
| ~~Hub and its projects~~ | **Not used** — legacy model built on Azure Machine Learning workspaces that also provisions storage and Key Vault | ~~`Microsoft.MachineLearningServices/workspaces`~~ |

Endpoints the app uses (all resolve to the Foundry resource's private endpoint):

| Purpose | Endpoint | Env var |
|---|---|---|
| Models (OpenAI v1 API) | `https://<resource>.openai.azure.com/openai/v1/` — Entra token, scope `https://cognitiveservices.azure.com/.default` | `AZURE_OPENAI_ENDPOINT` |
| Realtime voice / transcription | `wss://<resource>.openai.azure.com/openai/v1/realtime?...` (verify query parameters at build time) | derived from `AZURE_OPENAI_ENDPOINT` |
| gpt-live (optional) | `wss://<resource>.openai.azure.com/openai/v1/live/sessions` | derived from `AZURE_OPENAI_ENDPOINT` |
| Document Intelligence, Speech | `https://<resource>.cognitiveservices.azure.com/` (custom subdomain) | `FOUNDRY_ACCOUNT_ENDPOINT` |
| Project | `https://<resource>.services.ai.azure.com/api/projects/<project>` — `azure-ai-projects` 2.x `AIProjectClient(endpoint=..., credential=...)` | `FOUNDRY_PROJECT_ENDPOINT` |

Never use the hub-era `from_connection_string` pattern. Use the **new Foundry portal** (not "Foundry
(classic)") when browsing the project; with public access disabled the portal works only from a network
path into the VNet, which is expected. If a Foundry project feature would require a storage connection,
do not use it — keep the local implementation and log a decision.

### 3.2 Collateral ingestion

```
data/focus_questions.pdf
  └─► sha256 → already ingested? (idempotent; new hash = new document version)
       └─► store PDF bytes in PostgreSQL (document.pdf_bytes, bytea)
            └─► Document Intelligence prebuilt-layout (Foundry resource endpoint, keyless, bytes in request body)
                 └─► structure-aware chunker
                      ├─ one block per focus question  (id, topic, section, pages, speaker, question, answer bullets)
                      ├─ one child block per "If pressed on …:" section (parent_id, trigger, bullets)
                      ├─ placemat blocks (executive summary pages) with links to detail pages
                      └─ internal-only spans (grey background, or "[Internal]" fallback) → block_internal, redacted elsewhere
                 └─► page images: render every page with pypdfium2 → PNG (full) + PNG (internal regions masked)
                 └─► key-point decomposition per block (chat model, JSON; stored; IR-reviewable) — see §3.5
                 └─► embeddings → Azure AI Search index + pgvector table (redacted text only)
```

**Chunker rules (the synthetic PDF follows these conventions; see `data/collateral_layout.json`):**

- A block starts at a `sectionHeading` paragraph of the form `FQ-xxx · Topic` and continues across pages
  labelled `(1 of 2)` / `(2 of 2)`. Page header "Return to Index" and footers are dropped.
- `Speaker: <name> (<title>)` → speaker attribution; `Q: …` → canonical question; bullets after
  "Approved answer" → `answer_bullets`.
- `If pressed on <trigger>:` starts a child block `<parent>-P<n>`; following bullets belong to it.
- **Internal-only detection:** primary — a DI style with a grey `backgroundColor` covering the span (request
  the style/font add-on feature; **validate at build time** that the API version in use returns background
  colour — record the result in decisions); fallback — paragraphs starting with `[Internal]` (the synthetic PDF
  has both). Internal paragraphs are stored only in `block_internal`.
- Placemat pages (`Executive placemat — …`) become `placemat` blocks with `links[]` to detail pages; they are
  shown in the viewer and the Ask results ("see placemat") but are not answer candidates.
- Bounding regions (DI polygons, inches, top-left origin) are kept per paragraph for highlighting.
- Acceptance: on the synthetic PDF the chunker reproduces `focus_questions.json` exactly (block IDs, pages,
  answer bullets, if-pressed children, internal notes) — compare against `podium_ground_truth` in tests.

### 3.3 Document viewer (no PDF.js)

PDF.js is an npm package and is not allowed. Page images are rendered **server-side at ingestion** with a
pinned Python library (`pypdfium2` + `Pillow`) at `PAGE_IMAGE_DPI` (default 110) and stored in PostgreSQL:

- `variant = full` (IR/Admin) and `variant = redacted` (internal regions painted over with a solid box
  labelled "Internal — hidden"). The API chooses the variant from the caller's role; the Executive role can
  never request `full`. The original PDF download is IR/Admin only.
- The viewer is an `<img>` with absolutely positioned highlight `<div>`s computed from the block's polygons
  (`left = x / page_width_in * 100%`, etc.). Thumbnails strip, page navigation, "jump to placemat",
  internal-text toggle (IR/Admin only).

### 3.4 Retrieval core (shared by Ask, Flash cards, Rehearsal tools and Live)

```
question text (+ optional context_block_id from the previous question)
  └─► normalise (lowercase, strip filler: "thanks for taking the question", "good morning", line-noise tags)
       └─► split into sub-questions (heuristics; chat model JSON splitter when ambiguous — spans must be substrings)
            └─► for each sub-question:
                 └─► IR rules (keywords, lowest priority number wins) ──hit──► redirect block (deterministic)
                      └─miss─► embed (text-embedding-3-small)
                           └─► RETRIEVER=search : Azure AI Search hybrid (BM25 + vector), semantic ranker, synonym map
                               RETRIEVER=pgvector: PostgreSQL tsvector + pgvector (cosine), RRF, synonyms.json expansion (a matched synonym limits the keyword leg to its terms/phrases plus figures)
                                └─► aggregate by block_id (max), add children of context_block_id, keep top CANDIDATE_TOP_K (5)
                                     └─► chat model picks among candidate IDs only (JSON: block_id|null, confidence, rationale)
                                          └─► confidence ≥ MATCH_CONFIDENCE_THRESHOLD ?
                                                approved block verbatim from PostgreSQL by ID (+ pages, regions) : abstain
```

- Both retrievers implement the same `Retriever` Protocol (`search(query, k, context) -> list[Candidate]`)
  and index the same documents; this mirrors "augment an existing pgvector app" versus "move retrieval to
  Azure AI Search", and the evaluation compares them (§3.8).
- Return per-stage timings: `rules_ms`, `split_ms`, `embed_ms`, `search_ms`, `pick_ms`, `pg_ms`, `total_ms`.
- **Topic carry (#66, #76 R2b, E-116):** a later part that names no topic of its own is retrieved with the topic words said earlier in the question (including a preamble the splitter dropped); the picker gets the part text plus those words as labelled context. The first part is never carried (R2b) unless `TOPIC_CARRY_PART0=true` (§8, approved by Rob): then a first part with no topic word is searched with the dropped preamble's topic, with no picker context. `text` is never changed.
- **Speculative part 0 (live only, M6 option D, `LIVE_SPECULATIVE_PART0`, off by default):** Rob turned it off
  after the M6 Azure re-run 2 of J + D: search p95 was 3054 ms with D on and 3457 ms with it off (old single
  wait-inclusive gate 2500 ms, missed either way; §3.7 now has the split gate), and D on added one confident
  wrong answer (E-116, pgvector, run 7, part 0 → FQ-005-P2 at 0.72) never seen with D off (numbers in
  [`retrieval-m6-spec-off.md`](.squad/decisions/inbox/retrieval-m6-spec-off.md)). The code path stays; with
  `true`, when the chat model splitter runs,
  part 0 is answered in parallel on at most two guesses of its text: the question body (from the first
  sentence ending in "?") and its first clause (up to the first ", and <question word>"-style join), each
  without a leading "And/So/Also/Then" or "First,/Second,". A guess's answer is used only if the split's part 0
  has exactly the same words (case, punctuation and those leading words may differ), takes no IR rule and no
  topic carry; it is then published as the split's part 0 text. Otherwise part 0 is answered on its own text as
  before and the guess is discarded. A guess whose picker call failed (error, timeout or throttle, not a model
  abstain) counts as discarded too, and a guess that cannot start is skipped. Only the used answer writes a
  `match_log` row; its `split_ms` is the split and its `total_ms` the time from the split's start to part 0
  ready. A discarded guess is never published and writes no `match_log` row; its trace spans and DEBUG pick
  rationale are still emitted (no internal-only text). Every marker but "And" needs a following comma, so
  "So far" keeps "So". Guesses run under the same live call budget.
- The `rationale` is logged, never shown as an answer.

### 3.5 Practice — Ask, Flash cards and grading

- **Ask:** `POST /api/practice/ask` → `AskResult` (§7) with the matched approved block, alternatives,
  confidence, sub-question results, and highlight regions; the UI shows the page image with the block
  highlighted. Voice input: browser records a clip → `POST /api/practice/transcribe` → text → Ask.
- **Flash cards:** the app presents a focus question (filters: section, executive, "weakest first").
  The executive answers by voice (transcribed) or text.
- **Grading** (`POST /api/flashcards/{block_id}/grade`):
  1. Key points and figures were decomposed **at ingestion** (chat model, JSON, stored in `key_point`;
     `data/focus_questions.json` holds the labelled reference used to check the decomposition and used
     directly in mock mode).
  2. The chat model judges each key point: `covered | partial | missing | incorrect`, with an
     `evidence_quote` that must be a verbatim substring of the executive's answer.
  3. A deterministic figure check runs on every key point with figures: normalise spoken numbers
     ("eighty-eight point nine percent" → `88.9%`), units (`$`, billion, million, %, times, days); a
     contradicting figure in the evidence makes the point `incorrect`; an approximation within the stated
     precision ("a little over 26 million" for 26.4 million) is `partial`, not `incorrect`.
  4. Guard against false "incorrect": an `incorrect` verdict needs either a figure conflict or a verbatim
     contradicting quote; otherwise it is downgraded to `partial`. A correct paraphrase must never be marked
     wrong (measured by `data/practice_answers.jsonl`).
  5. Scorecard: per point verdict, required flag, evidence, page link; overall score = covered required
     points / required points. Coaching tips (generated) are labelled **AI coaching**, cite block IDs/pages,
     and are visually distinct from approved text. A tip that states a figure not among the block's approved
     figures is dropped (`COACHING_FIGURE_POLICY`); if none survive, there is no coaching.

### 3.6 Rehearsal simulation (voice)

An AI analyst persona (`data/analyst_personas.json`) asks focus questions and "if pressed" follow-ups; after
each answer a coach gives grounded feedback. Audio path: browser `AudioWorklet` (mic → PCM16 mono 24 kHz,
base64 frames) → app WebSocket `/ws/rehearsal/{session_id}` → server-side adapter → Foundry (keyless) and
back. The browser never receives an Azure token.

`VOICE_PROVIDER=realtime|gpt-live` selects the adapter behind one `VoiceSession` Protocol:

| | `realtime` (default) | `gpt-live` (optional, `enable_gpt_live`) |
|---|---|---|
| Model | realtime voice deployment (`VOICE_DEPLOYMENT`; Terraform `voice_model` — **verify current gpt-realtime name/version at build time**) | `gpt-live-1`, version `2026-09-10`, GA (`GPT_LIVE_DEPLOYMENT`) |
| Interaction | Turn-based with server VAD | Full-duplex: listens and speaks at the same time |
| Endpoint | `wss://<resource>.openai.azure.com/openai/v1/realtime?model=<deployment>` (verify) | `wss://<resource>.openai.azure.com/openai/v1/live/sessions` |
| Session setup | `session.update` with instructions, voice, tools, server VAD | `session.start` with `model`, `instructions`, `audio.output.voice`, `delegation: {type: "client"}` |
| Audio | PCM16 24 kHz mono, base64 | raw mono PCM16 24 kHz, base64 via `session.input_audio.append` |
| Transcripts | input/output transcript events | `session.input_transcript.delta` / `session.output_transcript.delta`; **no authoritative turn-completed event** — the adapter infers turn end (silence + debounce) |
| Tools / context | function tools `doc_search`, `grade_answer` | client delegation: the app runs `doc_search`/`grade_answer` and feeds results via `session.thinking.append` / `session.commentary.append` (≤ 500 tokens each; commentary may be paraphrased by the model, so never put figures only in commentary) |
| Regions | per model availability | includes East US 2, Sweden Central, Central US |

Backend tools (the voice model never sees internal text):

- `doc_search(query)` → retrieval core; returns block IDs, topics and redacted approved bullets.
- `grade_answer(block_id, transcript)` → §3.5 grading; returns verdicts and coaching (Practice only).

The UI shows the persona, live transcript, the current block's approved bullets and figures (from
PostgreSQL), and the scorecard after each answer. Rehearsal transcripts and scorecards are stored.

### 3.7 Live call assist (prototype)

```
input: scripted simulation (default, deterministic) | microphone
  └─► transcription: Foundry realtime transcription model (`gpt-realtime-whisper`), `turn_detection: null` (no
      server VAD); the app finds pauses itself and commits (≥ 700 ms pause, forced after 3 s); auto-reconnect with
      backoff; optional Azure AI Speech (same Foundry resource) for diarization + phrase list
       └─► speaker/turn state machine (operator cue "next question comes from …" → analyst turn; script speaker roles;
           diarization labels; IR "follow-up" button) — executive and operator speech are never matched as questions
            └─► question segmentation: question-end detection (silence ≥ 700 ms + interrogative cues), multi-part split,
                nested follow-ups (context = previous question's block), crosstalk/noise markers
                 └─► retrieval core per sub-question → candidates with confidence (no generated text)
                      └─► IR console: confirm / override (search any block) / clear / "take offline"
                           └─► executive iPad view updates over WebSocket (approved text + page highlight)
  in parallel: keyword-triggered reminder cards (data/reminders.json, cooldown) · discussion tracker of open
  questions · every Podium proposal vs IR selection audited · stage latency measured end to end
```

- **M6 decisions** D1–D11 (Rob, issue #7 comment 7124299210) are referenced below by number.
- **Real-time transport:** native WebSockets from FastAPI (`/ws/live/{session_id}?role=ir|exec`). Single
  instance for the demo (session state in memory, persisted to PostgreSQL). Scale-out path (not deployed):
  Azure Managed Redis pub/sub for multi-instance fan-out (§14).
- **Events** (frozen in M6 S0; envelope, payloads, examples and JSON Schemas in §7 "Live contract" and
  `tests/contracts/`): every frame is `{type, session_id, seq, ts, data}`. Types: `session.state`,
  `transcript.partial`, `transcript.final`, `turn.updated`, `question.closed` (IR only, timing only: the
  question has ended and is being looked up), `question.detected`, `candidates.updated` (per part),
  `selection.made`, `exec.display` (`{question_id, part, block_id, display_id}` — the exec view then fetches the
  approved block from `/api/blocks/{id}` and the redacted page image), `reminder.triggered`, `reminder.shown`,
  `tracker.updated`, `latency.sample`, `viewers.updated`.
- **Two streams, filtered on the server:** each session has an `ir` stream (IR/Admin: every event type) and an
  `exec` stream (Executive view: only `session.state`, `exec.display` and IR-confirmed `reminder.triggered`).
  The filter runs at fan-out, by the socket's `role`, never in the browser; a `role=exec` socket gets the `exec`
  stream whatever roles its principal holds. `seq` counts per session per stream, so the Executive stream has no
  gaps that reveal IR-only traffic.
- **Gate:** default `ir` — the executive view shows a block only after IR confirms or overrides. Optional
  `exec` gate lets the executive confirm the current Podium proposal on the iPad (D11: confirm only, no override
  or search). This is a blind confirm (Rob, #75 Q2 and #7): before the tap the iPad shows only the question
  number and part (from `session.state` display `awaiting_confirm`), as "Question 2 · Part 1 · Podium proposal
  ready", with a **Confirm** button — never the analyst's words or any transcript text. No block ID or approved
  text reaches it until the tap, after which `exec.display` brings the block. There is no automatic push of
  unconfirmed text. While a proposal awaits the tap, the iPad keeps the previous block and shows the prompt as a
  small banner over it (Rob, #75 Lead Q1); the confirmed block replaces it. Which part is awaiting, and what
  happens after a confirm, is the gate `exec` queue (§7).
- **Taking an answer offline** (Rob, #75 Q6) clears the iPad quietly: the Executive stream sees the same
  `cleared` display as a normal clear and never any "taken offline" text; only the IR stream records `offline`.
  A clear or offline changes the iPad only when that part is the one on display (Rob, #75 Lead Q2); on any other
  part it only closes that part on the IR console.
- **Reminders (D5):** keyword-triggered approved reminder cards go to the IR console only. IR taps **Show to
  executive** once (`POST …/reminders/{reminder_event_id}/show`); only then does the Executive stream receive the
  card (title, severity, approved text — no keyword, question or related blocks).
- **Who may join (D10):** any IR or Admin user may open the console and control a session; any Executive with
  the session link may view it. The session ID is unguessable; the console lists connected viewers
  (`viewers.updated`). A per-session Executive allow-list is a production item (§14).
- **Speaker turns (D6):** diarization is an interface plus mock in M6. In microphone mode IR marks who is
  speaking (**Analyst** / **Executive** / **Operator**) and **Follow-up** (`POST …/turn`); with no analyst turn open
  nothing is matched (fail closed).
- **Persistence (D8):** every broadcast event, **including `transcript.partial`**, is stored in `live_event`
  (§6); no audio is stored, transcript text is never logged, and live tables follow the 30-day retention. Live
  mode also writes `match_log` (`question` = the detected question text); #53 purges `match_log` on the same
  `ATTEMPT_RETENTION_DAYS` and is a prerequisite for M6 (Rob, #7).
- **Latency stages:** `asr_final_ms` (speech end → final transcript), `question_end_ms` (last analyst final →
  question close: the end-of-question silence wait), retrieval stages (§3.4), `candidates_emit_ms`,
  `ir_action_ms` (human, reported separately), `exec_render_ms` (client ack: the exec view sends
  `{"type": "ack", "display_id": n}` after rendering; the server measures from its own `exec.display` send
  time, never the client clock).
  - **The question close** is the moment the silence window ends and the question is kept (`question.closed`,
    §7). Retrieval may start earlier, at the last analyst final (M6 option J, Rob); nothing about the question
    is published before the close.
  - **`candidates_emit_ms`** is measured from the question close to that part's `candidates.updated`, never
    negative. Time an early-started run spent before the close is not counted, and the silence wait is not in
    it: the wait is `question_end_ms`, reported separately. (Rob acknowledged this definition with J; using it
    as the gate sample, which takes the wait out of the gate, is the separate decision below.)
  - **Last-word latency** = `question_end_ms` + part 0's `candidates_emit_ms` for the same question: the time
    from the analyst's last word (last analyst final) to the first candidate. This is what the user perceives.
- **Latency gate (D2, gating; a deliberate gate change by Rob, 2026-11-26, replacing the single "p95
  question-end → first candidate ≤ 2.5 s"):** scripted mode on Azure at ×1, wall clock, `search` retriever
  (pgvector is reported, not gated); mic end-to-end is reported only.
  - **Timed from the question close: a DELIBERATE GATE DEFINITION, explicitly approved by Rob (2026-11-26).**
    The gate leaves out the ~700 ms end-of-question wait (`question_end_ms`, p95 706–707 ms in M6 Azure re-run
    2). This is a second loosening on top of the split: on the old wait-inclusive formula, J only, single-part
    search p95 is 2661 ms and fails 2500. In last-word terms the budgets are about **3.2 s single-part** and
    **4.2 s multi-part**. External materials (customer-facing or demo talk tracks, HANDS_ON_LAB, any latency
    claim) quote last-word latency, not the gate number.
  - **Sample:** one per detected question: part 0's `candidates_emit_ms` (part 0 is always published first).
    Proposals, abstains and IR rule redirects all count; a question the session ended on before part 0 was
    published has no sample. Parts 1+ are reported per part index, not gated.
  - **Single-part vs multi-part** is the number of parts the server published in that question's
    `question.detected`, not the script label. Every question lands in exactly one bucket. The report also
    lists each question whose published part count differs from its labelled `parts`, so a split change that
    moves questions between buckets is visible.
  - **Single-part:** p95 ≤ **2500 ms**, valid only with **≥ 100 single-part samples** (7 runs of SIM-A + SIM-B
    give about 95, so the check uses 8 runs).
  - **Multi-part:** p95 ≤ **3500 ms** over every multi-part sample of the same run, one per question (about 3
    per SIM-A + SIM-B run). An empty multi-part bucket (**n = 0**) is **not valid**, never a vacuous pass.
    While **n < 30** the multi-part result is labelled **PROVISIONAL** (at about 24–27 samples nearest-rank p95
    is the 2nd-largest value).
  - **Pass** needs both buckets within budget, the single-part minimum met, multi-part n ≥ 1, and the usual run
    validity (`MOCK_AZURE=false`). Otherwise the gate is *not valid* or *failed*, never passed. p95 is nearest
    rank.
  - **Report, for each bucket (n and p50 too):**
    - **question-close p95 and max** (part 0's `candidates_emit_ms`): the gate;
    - **last-word p95 and max** (`question_end_ms` + part 0's `candidates_emit_ms`): what the user perceives;
    - plus `question_end_ms` on its own, the label-vs-published mismatch list, and the single-part p95 bucketed
      by script label, so a split change that moves slow questions into the looser bucket shows as a number.
  - The split gate was **passed on 2026-11-27** (Azure, `search`, D off, reruns 3 + 4 combined): single-part
    n 204, p95 1634 ms (max 3430); multi-part n 51, p95 3059 ms (max 3207), no longer PROVISIONAL. Last-word
    p95 2406 / 3761 ms. Recorded in `.squad/decisions.md` (2026-11-27). It remains a deliberate gate change:
    the original single 2.5 s wait-inclusive gate was not passed.
- **Low retrieval support (D3, S7 #76):** every AskResult part — and so every `candidates.updated` part —
  carries `low_retrieval_support` (real value for IR/Admin only): `true` when the answered (post-guard) block's
  retrieval score is below the retriever's floor (`LOW_RETRIEVAL_FLOOR_SEARCH` 0.50,
  `LOW_RETRIEVAL_FLOOR_PGVECTOR` 0.60 — kept after the #76 R2 Azure eval; re-derived from labelled data in M7). It is an indicator only; confidence,
  the 0.70 threshold and abstain are unchanged (gating is revisited in M7).
- **Scripted mode** replays `data/live_simulation_script.json` with its timing offsets (speed ×1/×2), emitting
  partial and final transcripts per segment, so demos and tests are deterministic.
- **Microphone mode (Rob, S4):** a session has one audio socket (`/ws/live/{id}/audio`, IR/Admin); a second
  one, from any user, is refused with 1008 and does not retry. Only the same user reconnecting after a guard
  close gets the retryable 1013 (Q7) (Rob, #75 Lead Q3).
  `gpt-realtime-whisper` (like `gpt-live-transcribe`) has no server VAD, so the
  transcription session is configured with `turn_detection: null` and the app detects silence itself on the
  PCM16 frames it forwards. It sends `input_audio_buffer.commit` at each pause of at least
  `LIVE_MIC_COMMIT_SILENCE_MS` (700 ms) and forces a commit when `LIVE_MIC_FORCE_COMMIT_MS` (3000 ms) pass
  without one. Each commit's `conversation.item.input_audio_transcription.completed` becomes `transcript.final`.
  `transcript.partial` exists in microphone mode only if the model emits
  `conversation.item.input_audio_transcription.delta` events, which S4 must verify on Azure; if it does not,
  partials are script-only (D8 storage is unchanged). Question end (`LIVE_QUESTION_END_SILENCE_MS` plus
  interrogative cues) is a separate segmentation rule on the transcript. Renewing the realtime session before
  its 60-minute expiry without losing audio is #79; comparing `gpt-live-transcribe` with `gpt-realtime-whisper`
  behind a config flag is #78.

### 3.8 Evaluation

Admin page + CLI (`python -m app.eval --suite retrieval|grading|live|all --retriever search|pgvector|both`):

| Suite | Data | Metrics |
|---|---|---|
| Retrieval | `eval_set.jsonl` | top-1 / top-3 (in-scope), abstain precision, redirect recall, synonym recall, follow-up accuracy, multi-part coverage (all parts matched), per-stage p50/p95 |
| Grading | `practice_answers.jsonl` | precision/recall for `missing` and `incorrect`, false-incorrect rate on correct paraphrases, wrong-figure detection |
| Live | `live_simulation_script.json` | question detection precision/recall, sub-question match, reminder trigger recall, p50/p95/max question close → first candidate (the gate) and analyst's last word → first candidate, by single-/multi-part bucket (§3.7), `question_end_ms` |
| A/B | retrieval suite on both retrievers | side-by-side table and per-item diffs |

Results are stored (`eval_run`, `eval_result`; §6, API in §7 "Eval contract"). **Metric definitions, pinned
denominators and targets: `app/eval/METRICS.md` (M7 S0).** M7 starts a new baseline, `m7-v1` (D9), on the committed
data only: 123 eval items (133 parts), 60 practice answers, 2 live scripts, pinned with their hashes in
`app/eval/baseline.json`; the M6 static figures are kept as history and not compared. Eval asks use `mode='eval'`
(ask semantics). Where useful, use the Foundry project (`azure-ai-projects`
2.x, `FOUNDRY_PROJECT_ENDPOINT`) for tracing and evaluation runs; local results remain the source of truth.

### 3.9 Offline mock mode (`MOCK_AZURE=true`)

Every adapter is a Protocol with a mock: DI (reads `data/collateral_layout.json`), embeddings (deterministic
hashed bag-of-words vectors), search (lexical BM25 + `synonyms.json` expansion), store (in-memory, or a local
PostgreSQL if `PGHOST` is set), picker (top candidate, calibrated score), splitter (heuristics), grader
(keyword/synonym overlap + the same deterministic figure check), transcription (script text / typed text),
**fake voice coach** (text-driven persona that asks questions from the bank and returns grader output;
optional browser `speechSynthesis` for audio), and the **scripted live session**. Page images are rendered
locally with pypdfium2. Identity: `AUTH_MODE=mock` with a role switcher (`MOCK_ROLE`), disabled when
`MOCK_AZURE=false`.

### 3.10 Identity and roles

- App Service **Easy Auth** with Entra ID (`entra_auth_client_id`); unauthenticated requests redirect to sign-in.
- App roles on the app registration: `Executive`, `IR`, `Admin` (created by a human; see `HANDS_ON_LAB.md`).
- The app reads `X-MS-CLIENT-PRINCIPAL` (base64 JSON), extracts `roles`, and enforces authorization **server
  side** on every route and WebSocket; the UI only hides what the API already forbids.

| Capability | Executive | IR | Admin |
|---|---|---|---|
| Ask, Flash cards, Rehearsal | ✓ | ✓ | ✓ |
| Viewer (redacted pages) | ✓ | ✓ | ✓ |
| Internal-only text, full page images, PDF download | — | ✓ | ✓ |
| Live: executive view | ✓ | ✓ | ✓ |
| Live: IR console (confirm/override), audit | — | ✓ | ✓ |
| Ingest, seed, evaluation, diagnostics | — | — | ✓ |

### 3.11 Speech with Entra auth on a private, custom-domain resource (optional diarization)

When `SPEECH_DIARIZATION_ENABLED=true`, use the Speech SDK's conversation transcription with the Foundry
resource's custom-domain endpoint (`FOUNDRY_ACCOUNT_ENDPOINT`). Prefer the SDK's token-credential
constructor if supported; otherwise use the documented Entra token format
`aad#{SPEECH_RESOURCE_ID}#{access_token}` (scope `https://cognitiveservices.azure.com/.default`) and refresh
before expiry. Never use region-only endpoints (they bypass the private endpoint). Phrase list: executive and
analyst names, section names, synonym terms.

---

## 4. Repository layout (target)

```
.
├── SQUAD_BOOTSTRAP.md  KICKOFF_PROMPT.md  HANDS_ON_LAB.md  README.md
├── .github/copilot-instructions.md   # guardrails summary (Squad and Copilot coding agent)
├── .github/mcp.json                 # shared MCP servers for the squad (§12)
├── .gitignore  .npmrc.example
├── data/                       # synthetic data (read-only for agents unless asked)
├── infra/                      # Terraform — written by the squad (§9)
├── scripts/                    # preflight.sh, generate_synthetic_data.py (provided);
│                               # run-local.sh, run-eval.sh, package-app.sh (squad)
├── app/
│   ├── main.py                 # FastAPI `app` (startup: uvicorn app.main:app)
│   ├── config.py               # pydantic-settings; env vars in §8
│   ├── auth.py                 # Easy Auth principal parsing, role checks, mock auth
│   ├── ingest/                 # pdf_store.py, layout.py, chunker.py, redact.py, render.py, keypoints.py
│   ├── retrieval/              # normalise.py, rules.py, split.py, retriever_search.py, retriever_pgvector.py, picker.py, core.py
│   ├── practice/               # ask.py, flashcards.py, grader.py, figures.py, coach.py
│   ├── rehearsal/              # session.py, voice_realtime.py, voice_gptlive.py, voice_mock.py, tools.py
│   ├── live/                   # session.py, script_player.py, transcribe.py, diarize.py, segmenter.py, reminders.py, tracker.py, ws.py
│   ├── adapters/               # Protocols + azure and mock implementations (llm, embed, di, search, store, speech)
│   ├── eval/                   # retrieval.py, grading.py, live.py, ab.py, __main__.py
│   ├── diag.py                 # /api/diag/network: DNS → private IP proof
│   └── static/                 # *.html, css/, js/ (vanilla), audio-worklet.js — no vendor/ from npm
├── tests/                      # pytest; all run with MOCK_AZURE=true
├── Dockerfile                  # containerisable (production path), not used by the App Service demo deploy
├── requirements.txt            # exact pins; requirements-dev.txt (pytest, ruff, jsonschema)
└── .env.example
```

---

## 5. Tech stack

- Python 3.12, FastAPI, Uvicorn with `websockets` (single process).
- `azure-identity`, `openai` (v1 client against the Foundry resource's `/openai/v1/` endpoint with an Entra
  bearer-token provider; realtime via the SDK's realtime client or `websockets` — verify current API),
  `azure-ai-projects` 2.x (project endpoint; evaluation/tracing), `azure-ai-documentintelligence`,
  `azure-search-documents`, `psycopg` 3 + `psycopg-pool` + `pgvector`, `pypdfium2`, `Pillow`,
  `azure-cognitiveservices-speech` (optional diarization), `httpx`, `python-multipart`,
  `azure-monitor-opentelemetry`, `pydantic-settings`. Dev (`requirements-dev.txt`, never deployed): `pytest`,
`ruff`, `jsonschema` (contract tests).
- **Pin exact versions** (`==`) in `requirements.txt`, resolvable from `<approved-python-index-url>`;
  verify each package's current API before coding. No package that requires Node.js at build or runtime.
- Front end: plain HTML/CSS/vanilla JS, ES modules served as static files, **no build step, no npm, no CDN**.
  iPad-first: large type, high contrast, 44 px touch targets, landscape, Safari. Palette: navy `#0B1F3A`,
  Microsoft blue `#0078D4`, accent `#50E6FF`. Audio capture via `AudioWorklet` (hand-written).
  Charts on the evaluation page with inline SVG.
- Container: `Dockerfile` based on `<approved-container-registry>/python:3.12-slim` (placeholder),
  `PIP_INDEX_URL` build arg, non-root user, `uvicorn app.main:app --host 0.0.0.0 --port 8000`.

---

## 6. Data model

**PostgreSQL (authoritative)** — Azure Database for PostgreSQL Flexible Server, `CREATE EXTENSION vector`.

| Table | Key columns |
|---|---|
| `document` | `id`, `title`, `filename`, `sha256`, `page_count`, `pdf_bytes` (bytea), `version`, `is_current`, `ingested_at`, `di_model`, `internal_detection` (`style`/`marker`), `internal_unclassified` (int: grey style spans overlapping no paragraph text; counts only) |
| `page_image` | `document_id`, `page_number`, `variant` (`full`/`redacted`), `width_in`, `height_in`, `dpi`, `png` (bytea) |
| `block` | `id` (e.g. `FQ-003`, `FQ-003-P1`, `PM-CFO`), `document_id`, `parent_id`, `kind` (`focus_question`/`if_pressed`/`redirect`/`placemat`), `section`, `topic`, `executive_id`, `speaker`, `question`, `trigger`, `answer_bullets` (jsonb), `pages` (int[]), `regions` (jsonb: page + polygon), `placemat_ref`, `links` (jsonb), `content_hash`, `version`, `approved_by`, `approved_on` |
| `block_internal` | `id`, `document_id`, `block_id` (null when unlinked), `paragraph_index`, `text`, `page`, `polygon`, `regions` (jsonb: every page + polygon the paragraph covers), `detected_by` — IR/Admin only; never indexed, embedded or prompted |
| `key_point` | `id` (`FQ-003-KP1`), `block_id`, `text`, `figures` (jsonb), `required`, `source` (`model`/`reference`), `reviewed_by`, `reviewed_at` |
| `question_variant` | `variant_id`, `focus_question_id`, `block_id`, `text`, `source` |
| `retrieval_doc` | `id`, `doc_type` (`block`/`variant`), `block_id`, `parent_id`, `kind`, `section`, `executive_id`, `topic`, `pages`, `text`, `tsv` (tsvector), `embedding` vector(`EMBEDDING_DIMENSIONS`) with HNSW cosine index — the pgvector retriever |
| `ir_rule`, `reminder`, `executive`, `analyst_persona`, `synonym_group` | `id`, `data` (jsonb: the record from `data/`); loaded by the seed |
| `match_log` | `id`, `ts`, `mode` (`ask`/`flashcard`/`rehearsal`/`live`/`eval`), `session_id`, `question`, `sub_index`, `retriever`, `result_block_id`, `abstained`, `rule_id`, `confidence`, `candidates` (jsonb), `timings` (jsonb); purged after `ATTEMPT_RETENTION_DAYS` by `ts`, except `mode` = `eval` rows (reason: §6 **Retention**) (#53, a prerequisite for M6: live mode writes the detected question text to `question`) |
| `practice_attempt` | `id`, `ts`, `user_oid`, `block_id`, `input_mode`, `answer_text`, `verdicts` (jsonb), `score`, `coaching` (jsonb); purged after `ATTEMPT_RETENTION_DAYS` by `ts` |
| `rehearsal_session` / `rehearsal_turn` | `rehearsal_session(id, user_oid, persona_id, provider, sections jsonb, started_at, ended_at)` and `rehearsal_turn(id, session_id, idx, role, text, block_id, scorecard jsonb, ts)`; created on first rehearsal use; sessions purged after `ATTEMPT_RETENTION_DAYS` by `started_at` (open or ended), turns with them |
| `live_session` | `id` (the unguessable session ID), `created_at`, `started_at`, `ended_at`, `status` (`created`/`running`/`stopped`/`ended`), `ended_reason` (`stopped`/`max_duration`/`error`, null while open), `source` (`script`/`microphone`), `script_id`, `speed`, `gate` (`ir`/`exec`), `retriever`, `created_by_oid`, `created_by_role`; created on first live use. A socket closed by the WebSocket guard (1009/1013, §7) never ends a session |
| `live_event` | `id` (bigserial), `session_id`, `seq` (the `ir`-stream seq; unique per session), `exec_seq` (the `exec`-stream seq of this event's Executive projection (§7) when one was sent, else null: only on `session.state`, `exec.display` and `reminder.shown` rows — the `reminder.shown` row (IR's tap) carries the Executive `reminder.triggered`, never the keyword-triggered `reminder.triggered` row), `ts`, `type`, `data` (jsonb, exactly the `ir` frame's `data`). Every broadcast event, for replay and latency analysis — **including `transcript.partial` (D8)**; connect snapshots and heartbeats are not stored. Index (`session_id`, `seq`) |
| `selection_audit` | `id`, `ts`, `session_id`, `question_id`, `part`, `proposed_block_id`, `proposed_confidence`, `selected_block_id`, `action` (`confirm`/`override`/`clear`/`offline`), `source` (`podium`/`ir`), `gate`, `display_id` (null for `clear`/`offline`), `actor_oid` (server side only), `actor_name`, `actor_role`, `latency_ms` (`ir_action_ms`: first `candidates.updated` for the part → action) — one row per accepted `/select`, except an idempotent re-confirm of the block on display (Security, #85); the proposal is taken from server state, never from the request |
| `eval_run` / `eval_result` | M7 S0 (D3; shapes in §7 "Eval contract"): `eval_run(id, suite, retriever, status, repeats, item_ids, created_at, started_at, ended_at, git_sha, config jsonb, metrics jsonb, error_class, progress_done int, progress_total int)` and `eval_result(id, run_id, suite, retriever, repeat, item_id, part, expected jsonb, actual jsonb, ok, ok_strict, timings jsonb)`; `id` of `eval_run` is a server-generated UUID v4, `item_ids` null = the full pinned set (`app/eval/baseline.json`); `config` is an allowlist snapshot (no endpoints, hosts, keys or connection strings); one `eval_result` row per part per repeat (retrieval, live) or per answer per repeat (grading), holding IDs, scores (the top score for every part, #84), flags and timings only — no question, transcript, approved, internal, rationale or coaching text; `error_class` is an exception class name only; `progress_done` / `progress_total` (default 0) count the items run / planned (item × retriever × repeat), so run detail reports progress without counting `eval_result` (Rob, 2026-11-28). Synthetic data only, so both tables are **never purged** (like `match_log` rows with `mode = 'eval'`) |

**Retention:** the app deletes `practice_attempt`, `rehearsal_session` and `rehearsal_turn` rows older than
`ATTEMPT_RETENTION_DAYS` (default 30) at startup and then daily, from an in-app background task (single
instance). 30 days is the demo default (#34 L3, Rob); production retention is set by the customer's IR/Legal.
Each purge is one transaction with a timeout and a span; it logs counts only, and a failure logs a warning and
waits for the next run. From M6 the same task and the same `ATTEMPT_RETENTION_DAYS` (D9) purge
`live_session` rows by `created_at` (open or ended) together with their `live_event` and `selection_audit` rows,
deleted explicitly as children in the same transaction (#59). With #53 — a prerequisite for M6 (Rob, #7) —
the same task also deletes `match_log` rows older than `ATTEMPT_RETENTION_DAYS` by `ts`, except `mode = 'eval'`
rows. `eval` rows are kept because the evaluation suite (§3.8) writes only synthetic questions from `data/`;
no API can set `mode`. Live mode keeps writing `match_log`, so live question text follows the same window.

**Live transcripts (D8):** transcript-derived text is stored in exactly two places: `live_event.data` (`text`
of `transcript.partial` / `transcript.final` — partials are the cumulative text of the open segment, at most one
per `LIVE_PARTIAL_MIN_INTERVAL_MS` per segment — and the question and part text in `question.detected`,
`candidates.updated` and `tracker.updated`) and `match_log.question` (`mode = 'live'`: the detected question or
part text). Both follow the retention above (`match_log` through #53), are readable only through
IR/Admin routes, are never sent on the Executive stream, never logged (logs carry event types, counts and `seq`
only) and never sent to telemetry. No audio — raw frames, clips or audio-derived features — is ever stored;
microphone frames on `/ws/live/{id}/audio` are forwarded to transcription and dropped.

**Azure AI Search index `podium-collateral`** (`SEARCH_INDEX`) — one document per block and per variant.

| Field | Type | Notes |
|---|---|---|
| `id` | string key | block ID or variant ID |
| `doc_type` | string, filterable | `block` / `variant` |
| `block_id`, `parent_id` | string, filterable | aggregation key; children carry the parent |
| `kind`, `section`, `executive_id` | string, filterable, facetable | placemats are not indexed |
| `topic` | string, searchable | |
| `text` | string, searchable (`en.microsoft`), **synonym map `podium-synonyms`** | question/variant phrasing, trigger, redacted answer bullets |
| `pages` | Collection(Int32) | |
| `text_vector` | Collection(Single), dims = `EMBEDDING_DIMENSIONS` (1536), HNSW | pushed by the app (no integrated vectorizer, no indexer) |

Semantic configuration `podium-semantic`: title = `topic`, content = `text`, keywords = `section`. Synonym map
from `data/synonyms.json` (Solr format). Internal text is never sent to Search. Display text always comes from
PostgreSQL.

---

## 7. API contract

| Method | Path | Role | Purpose |
|---|---|---|---|
| GET | `/healthz` | any | Liveness (no dependencies) |
| GET | `/readyz` | Admin, IR | Search, PostgreSQL, Foundry (chat, embeddings, DI), voice deployments; per-dependency status + latency |
| GET | `/api/me` | any | Name, object ID, roles |
| GET | `/api/diag/network` | Admin | For each dependency host: resolved IPs + `private: true/false` |
| POST | `/api/admin/ingest` | Admin | Ingest `COLLATERAL_PDF` (idempotent by sha256); returns block counts, internal spans, `internal_unclassified`, detection method; `document_id`/`version` identify the current version (latest ingest wins: re-ingesting an older PDF creates a new version); 422 with the offending label if the collateral cannot be chunked |
| POST | `/api/admin/seed` | Admin | Load rules, reminders, personas, executives, variants, synonym map; build/refresh index and pgvector table (idempotent) |
| GET | `/api/documents` · `/api/documents/{id}/pages/{n}.png` | any (variant by role) | Page images (`redacted` for Executive) |
| GET | `/api/documents/{id}/pdf` | IR, Admin | Original PDF |
| GET | `/api/blocks/{id}` | any | Approved block (+ `internal_notes` only for IR/Admin), regions, placemat link |
| GET | `/api/blocks?section=&executive_id=&kind=` | any | List |
| POST | `/api/practice/ask` | any | `{question, context_block_id?, retriever?}` → `AskResult` |
| POST | `/api/practice/transcribe` | any | Audio clip (webm/mp4/wav) → `{text}` |
| GET | `/api/flashcards/next?section=&executive_id=&strategy=` | any | Next card (block ID, question) |
| POST | `/api/flashcards/{block_id}/grade` | any | `{answer_text, input_mode}` → `Scorecard` |
| GET | `/api/flashcards/{block_id}/key-points` | IR, Admin | Key points the grader uses for a card (`id`, `text`, `required`, `figures`, `source`, `reviewed_by`, `reviewed_at`); 404 for an unknown card; Executive gets 403 |
| PATCH | `/api/flashcards/{block_id}/key-points/{key_point_id}` | IR, Admin | `{text?, required?}`; an empty body approves as is. Recomputes `figures` when `text` changes and sets `reviewed_by`/`reviewed_at`; the grader reads the stored (reviewed) key points on the next grade; 404 for an unknown card or key point |
| GET | `/api/rehearsal/personas` | any | Public rehearsal personas (`id`, `name`, `firm`, `focus_sections`) + `default_provider` |
| POST | `/api/rehearsal/sessions` | any | `{persona_id, sections[], provider?}` → `{session_id, persona, provider, ws_url, resume_grace_s, labels, ...}`; returns 409 for an unknown or undeployed provider |
| WS | `/ws/rehearsal/{session_id}` | owner | Inbound frames: `audio`, `text`, `end`. Outbound includes `session.started`, `transcript`, `figures.panel`, `scorecard` (with `label`), `session.resumed`, `session.closed`, `error`, and the guard's `{"type": "heartbeat"}` every `WS_HEARTBEAT_S`; owner-only resume within `REHEARSAL_RESUME_GRACE_S`, 30-minute cap (`REHEARSAL_MAX_SESSION_S`), and accept+close `1008` `session_unavailable` when unavailable. Guard closes `1009` `too_big` / `1013` `rate_limited` are drops: the session stays resumable by its owner within the grace (Rob, #75 Q7) |
| POST | `/api/live/sessions` | IR, Admin | `{source: "script"|"microphone", script_id?, speed?: 1|2, gate?: "ir"|"exec"}` → `{session_id, status, source, script_id, speed, gate, ws_url, exec_ws_url, exec_link}` (`gate` defaults to `ir`; `exec_link` is the Executive view URL for D10) |
| POST | `/api/live/sessions/{id}/start` · `/stop` | IR, Admin | Control; emits `session.state` |
| POST | `/api/live/sessions/{id}/select` | IR, Admin; Executive only when gate=`exec` and only `confirm` (D11) | `{question_id, part, block_id|null, action}` → `{display_id|null}`; rules and errors under "Live contract" below |
| POST | `/api/live/sessions/{id}/reminders/{reminder_event_id}/show` | IR, Admin | D5 one tap: send a triggered reminder to the Executive stream; idempotent; `200 {}`; 404 `unknown_reminder` |
| POST | `/api/live/sessions/{id}/turn` | IR, Admin | `{speaker_role: "analyst"|"executive"|"operator", follow_up?: bool}` — IR speaker and follow-up buttons (D6); emits `turn.updated`; `200 {}` |
| GET | `/api/live/sessions/{id}/tracker` · `/audit` | IR, Admin | Open questions (`tracker.updated` data); `/audit` → `{rows, audit_write_failures}`: selection audit rows (§6) with `actor_name` and `actor_role`, never `actor_oid` (the OID stays server side), and the number of `selection_audit` writes that failed in this session (non-zero means the audit may be incomplete; Security, #85; Rob, S3) |
| WS | `/ws/live/{session_id}?role=ir|exec` | `ir`: IR, Admin · `exec`: Executive, IR, Admin | Live events, filtered per stream on the server (below) |
| WS | `/ws/live/{session_id}/audio` | IR, Admin | Microphone audio. Frame format (S4-1, frozen; Rob, 2026-11-24): binary frames only, each raw PCM16 little endian, mono, 24 kHz, no header, non-empty and of even length; about 100 ms per frame (4,800 bytes) is recommended; a text, empty or odd-length frame closes 1008 `session_unavailable`, a frame over `LIVE_AUDIO_MAX_FRAME_BYTES` (64 KiB) closes 1009 `too_big`; audio is forwarded to transcription, never stored or logged; one per session: a second gets 1008, only the same user's reconnect after a guard close gets 1013 (Rob, #75 Lead Q3) |
| POST | `/api/eval/run` | Admin | `{suite, retriever, repeats?, item_ids?}` (committed IDs only) → 202 `{run_id, status}`; 409 `eval_busy` / `live_active`; 422 (M7 S0, D1; "Eval contract" below) |
| GET | `/api/eval/runs` · `/api/eval/runs/{id}` | Admin | Newest 50 run summaries · one run with config snapshot, metrics and paged result rows (`?offset=&limit=`); 404 `run_not_found` |

`AskResult`:
```json
{
  "question": "...", "retriever": "search", "abstained": false,
  "parts": [{
    "text": "...", "deterministic": false, "rule_id": null, "abstained": false,
    "match": {"block_id": "FQ-003", "kind": "focus_question", "topic": "...", "speaker": "Elena Ortiz (President, Health Benefits)",
              "question": "...", "approved_answer": ["..."], "if_pressed": [{"block_id": "FQ-003-P1", "trigger": "..."}],
              "pages": [19, 20], "regions": [{"page": 19, "polygon": [0.92, 1.1, 10.1, 1.1, 10.1, 3.2, 0.92, 3.2]}],
              "placemat_ref": "PM-HB", "confidence": 0.91},
    "alternatives": [{"block_id": "FQ-005", "topic": "...", "score": 0.62}],
    "guard_swapped": false, "picked_block_id": null, "low_retrieval_support": false,
    "timings": {"rules_ms": 1, "split_ms": 0, "embed_ms": 80, "search_ms": 120, "pick_ms": 650, "pg_ms": 15, "total_ms": 870}
  }]
}
```

`guard_swapped` / `picked_block_id` (additive, #46): `true` plus the block ID the model picked when a retrieval
guard (child → parent, topic tiebreak) answered a different block than the picker chose; otherwise `false` / `null`
(always for abstains and IR-rule redirects). Only the ID is returned, never that block's text. `confidence` stays
the picker's; the UI labels such answers "swapped by guard". Role rule: the server sends the real values only to
callers holding `IR` or `Admin`; for everyone else (Executive) both keys are always present but forced to
`false` / `null`, so the shape is the same for every role. Rehearsal `doc_search` never forwards them.

**`low_retrieval_support`** (bool, every part; IR/Admin only, `false` for other roles; D3, S7 #76): the answered
block's retrieval score is below the retriever's floor (`LOW_RETRIEVAL_FLOOR_SEARCH`, default 0.50 = semantic
reranker 2.0, "somewhat relevant" in Learn's scoring table; `LOW_RETRIEVAL_FLOOR_PGVECTOR`, default 0.60,
kept after the #76 R2 Azure eval; re-derived from labelled data in M7). The score is the final (post-guard) block's. Advisory only: it does not change confidence, abstain,
or the answer. It is a "check before confirming" hint, not a right/wrong split: in R2 about 1 in 7 correct search
answers carried it and one wrong answer did not. Always `false` on abstains and IR-rule redirects. Rehearsal `doc_search` never forwards it.

`Scorecard`:
```json
{"block_id": "FQ-003", "score": 0.75, "points": [
  {"key_point_id": "FQ-003-KP1", "text": "...", "required": true, "verdict": "incorrect",
   "evidence_quote": "came in at 88.6%", "figure_check": {"expected": ["88.9%"], "found": ["88.6%"], "result": "mismatch"},
   "page": 19}],
 "coaching": [{"tip": "...", "cites": [{"block_id": "FQ-003", "page": 19}], "generated": true}]}
```

### Live contract (M6, frozen in S0)

JSON Schemas for everything below are in `tests/contracts/` (`envelope.json`, `event.<type>.json`,
`frame.ack.json`, `select.*.json`, `live.error.json`, plus the data files `live_allowlist.json` and
`ws_close_codes.json`); `tests/test_live_contract.py` validates them with `jsonschema` (Draft 2020-12) and
checks that every example in §3.7 and §7 validates and that the allow-list is complete. Changing any of it is an
API-contract change (ask the human first).

Every live socket runs on the shared WebSocket guard (`app/ws_guard.py`, S1 #74): `Origin` is required and must
be the app's own host (`WEBSITE_HOSTNAME` / request `Host`) or listed in `WS_ALLOWED_ORIGINS`; the role is
checked server side before accept; inbound frames are capped per frame (1009) and per second in frames and bytes
(1013); and a heartbeat is sent every `WS_HEARTBEAT_S`. A route passes its own `max_frame_bytes` /
`max_frames_per_s` to the guard (the `LIVE_WS_*` / `LIVE_AUDIO_*` settings, §8); these can only lower the shared
`WS_*` values, never raise them. A lowered frame rate keeps the shared burst window: burst =
max(1, ⌊`WS_FRAME_BURST` × rate / `WS_MAX_FRAMES_PER_S`⌋), so `/ws/live/{id}` gets 10 frames/s with a burst of
20 and the audio socket 50 frames/s with a burst of 100. The byte bucket is always `WS_MAX_BYTES_PER_S`.

- **Rate state (Security B1, #74):** the guard keeps the frame and byte buckets per (endpoint, session ID, user
  OID) on the app, not on the socket, so rate state survives reconnects: a reconnect carries its debt forward
  instead of getting a fresh burst. The endpoint is the route (`/ws/live/{id}` for both roles,
  `/ws/live/{id}/audio`, `/ws/rehearsal/{id}`). `RECONNECT_MIN_S` = 1 s (a constant in `app/ws_guard.py`, not a
  setting): a reconnect on the same key less than 1 s after a guard close or a cap refusal (a 1009/1013 close;
  Q4) is refused with 1013 `rate_limited`, and so is one while the guard-closed socket still holds the session.
- **Socket caps (Rob, B2):** `/ws/live/{id}` sockets of both streams count towards `LIVE_MAX_VIEWERS` (10) per
  session. The last `LIVE_IR_RESERVED_VIEWERS` (2) slots are reserved for IR/Admin: a `role=exec` socket is
  refused once the session has `LIVE_MAX_VIEWERS` − `LIVE_IR_RESERVED_VIEWERS` (8) open sockets, while a
  `role=ir` socket may use all 10 (an IR user previewing with `role=exec` counts as `exec`). One user (OID) may
  hold at most `LIVE_MAX_SOCKETS_PER_USER` (3) of these sockets per session. A refused socket is accepted and
  closed 1013 `rate_limited` before it is registered, so it emits and stores nothing. A cap refusal relies on
  the client backoff below, and the `RECONNECT_MIN_S` hold-off also applies to it: the same key reconnecting
  less than 1 s later gets 1013 again (Rob, #75 Lead Q4; #74 `hold_off` covers guard closes today, cap
  refusals are tracked in #60). The microphone socket counts towards neither cap: a session has at most one
  audio socket (IR/Admin). A second one gets 1008 `session_unavailable` (busy), whoever opens it, while another
  audio socket is open or a guard-closed one is still releasing the session. Only the same user (the same
  guard key) reconnecting after a guard close gets 1013 (#74 `hold_off`), the Q7 resume (Rob, #75 Lead Q3).
- **Client reconnects:** after 1009 or 1013, or a dropped socket, a client reconnects with exponential backoff
  with jitter: it waits a random time in [d, 2d), with d = 1 s doubling per failed attempt up to 30 s, and resets
  d once a socket has stayed open for 30 s, so the first retry never comes before `RECONNECT_MIN_S`. Clients
  treat any 1009 as a resumable drop, whatever its reason: until infra sets uvicorn's `--ws-max-size` to match,
  uvicorn may close 1009 with its own reason instead of `too_big`.

**Envelope** (server → browser, one JSON text frame per event): `{type, session_id, seq, ts, data}`.
- `session_id`: the unguessable session ID (≥ 22 URL-safe characters).
- `seq`: integer, per session **per stream** (`ir`, `exec`). Every broadcast event gets the next value of each
  stream it is sent on (+1, no gaps), across reconnects. A connect snapshot repeats the stream's current value
  (0 before any event) and is not stored. A client that sees a gap reconnects and re-reads the snapshot; there is
  no event replay over the socket.
- `ts`: server clock, UTC RFC 3339 with milliseconds. `data`: the type's payload; unknown keys are never sent.
- **Connect snapshot** (Lead finding 1): on every connect, and so on every reconnect, the server sends what a
  client needs to redraw, in this order, every frame repeating the stream's current `seq` and none stored:
  - `ir`: `session.state`; `viewers.updated`; `tracker.updated`; `exec.display` for the block on the iPad, if any
    (the latest `exec.display`, unless a later `clear` or `offline` of that part, or `ended`; `awaiting_confirm`
    keeps it, Q1); the latest
    `candidates.updated` for every part of every selectable question (below), in detection order; every
    `reminder.triggered` of the session in trigger order, with the current `shown_to_exec`.
  - `exec`: `session.state` (Executive shape); `exec.display` for the block on the iPad, if any (also while
    `awaiting_confirm`: the previous block stays under the banner, Q1; `exec-gate-snapshot` below); the reminder
    cards still on the iPad (below), as Executive `reminder.triggered`, in the order shown.
- `heartbeat` (the guard's liveness frame, sent on live sockets through its frame factory) uses the envelope
  with `data: {}` and, like a snapshot, repeats the stream's current `seq`; it is not stored. A client that sees
  a heartbeat `seq` above its last event has missed one and reconnects. Rehearsal keeps the bare
  `{"type": "heartbeat"}`.
- Session status: `created` → `running` (`/start`) → `stopped` (the script or microphone input finished:
  nothing new is detected, but IR can still select and the views stay connected) → `ended` (`/stop` or
  `LIVE_MAX_SESSION_S`; final `session.state`, then every socket closes with 1000).

**Events and per-stream allow-list.** `role=ir` (IR, Admin) receives the `ir` stream; `role=exec` receives the
`exec` stream whatever roles the principal holds (an IR user previewing the iPad view sees exactly what the
Executive sees). The server filters at fan-out. ✓ = sent, — = never sent.

| Event | Data (`data` keys) | IR / Admin (`role=ir`) | Executive (`role=exec`) |
|---|---|---|---|
| `session.state` | `status` (`created`/`running`/`stopped`/`ended`), `source`, `script_id`, `speed`, `gate`, `input` (`ok`/`reconnecting`/`unavailable`; a microphone session starts `unavailable` until transcription connects, a script session is always `ok`), `display` (`status` `none`/`awaiting_confirm`/`showing`/`cleared`/`offline` — the `exec` stream gets `cleared` for `offline`; `display_id`, `question_id`, `part`, `block_id`) | ✓ | ✓ |
| `heartbeat` | none (`{}`); repeats the current `seq`, every `WS_HEARTBEAT_S` | ✓ | ✓ |
| `transcript.partial` | `segment_id`, `speaker_role`, `speaker_id`, `text` (cumulative), `t_start` — stored (D8) | ✓ | — |
| `transcript.final` | `segment_id`, `speaker_role`, `speaker_id`, `text`, `t_start`, `t_end`, `markers` (`crosstalk`/`noise`) | ✓ | — |
| `turn.updated` | `speaker_role`, `speaker_id`, `source` (`script`/`operator_cue`/`ir_button`/`diarization`), `follow_up` | ✓ | — |
| `question.closed` | `question_id` only; the envelope's `session_id` and `ts` (the close time) are the rest — no text, speaker or segment | ✓ | — |
| `question.detected` | `question_id`, `text`, `parts` (`part`, `text`), `follow_up_of`, `context_block_id`, `speaker_id`, `segment_ids` | ✓ | — |
| `candidates.updated` | `question_id`, `part`, `retriever`, `result` (AskResult part + `low_retrieval_support`) | ✓ | — |
| `selection.made` | `question_id`, `part`, `action`, `proposed_block_id`, `proposed_confidence`, `selected_block_id`, `source` (`podium`/`ir`), `actor_role`, `actor_name`, `display_id`, `latency_ms` | ✓ | — |
| `exec.display` | `question_id`, `part`, `block_id`, `display_id` | ✓ | ✓ |
| `reminder.triggered` | IR: `reminder_event_id`, `reminder_id`, `title`, `severity`, `approved_text`, `related_ids`, `keyword`, `question_id`, `shown_to_exec`. Executive: the first five keys only | ✓ | only after IR taps **Show to executive** (D5) |
| `reminder.shown` | `reminder_event_id`, `reminder_id`, `actor_role`, `actor_name` | ✓ | — |
| `tracker.updated` | `questions` (`question_id`, `text`, `follow_up_of`, `status`, `parts` with `status`, `proposed_block_id`, `selected_block_id`) | ✓ | — |
| `latency.sample` | `stage` (§3.7 latency stages and §3.4 retrieval stages), `value_ms`, `question_id`, `part`, `display_id` | ✓ | — |
| `viewers.updated` | `viewers` (`connection_id`, `name`, `role`, `stream`, `connected_at`) — names only, never object IDs | ✓ | — |

- **`candidates.updated` part** (`result`): exactly the AskResult part (§7 `AskResult`) — `text`,
  `deterministic`, `rule_id`, `abstained`, `match` (with `approved_answer` and `confidence`), `alternatives`,
  `timings`, `guard_swapped`, `picked_block_id` (real values; this event never reaches an Executive) — plus
  `low_retrieval_support` (D3, §3.7, AskResult above): `false` for rule redirects and abstains. `text` is the
  part as asked: a topic carry (#66, S7 #76) changes only the retrieval query, never `text`.
- **`question.closed`** (Rob, 2026-11-26; timing only). It tells the IR console a question has ended, so the
  console can show "Searching…" from the close instead of from `question.detected`, which waits for the split
  (on model-split questions 0.5–2 s later; M6 Azure re-run 2).
  - **When:** at the question close (§3.7): the silence window has ended, the analyst speech passed the
    question check, and the server has reserved the `question_id`. Speech that is not a question closes nothing
    and sends nothing.
  - **Payload:** `data` is `{question_id}` only. The session ID is the envelope's `session_id`, and the
    timestamp is the envelope's `ts`, which is the close time and the zero of `candidates_emit_ms`. There is no
    question text, part, speaker, segment or retrieval data.
  - **Who gets it:** the `ir` stream only (IR, Admin). It is never sent on the `exec` stream: it is not in the
    Executive projection, takes no Executive `seq`, and changes no Executive or iPad text, banner or state. It is
    stored in `live_event` like every broadcast event (D8), with no `exec_seq`.
  - **Order, per question:** the analyst's last `transcript.final` → `question.closed` → `question.detected`
    (same `question_id`) → `candidates.updated` per part, in part order. Every `question.closed` is followed by
    exactly one `question.detected` with the same `question_id`, unless the session ends first; then nothing more
    is sent for it (#85), and `session.state` `ended` closes its "Searching…" state. A failed lookup still sends
    `question.detected` and abstains. Across questions, the next question's `question.closed` may come before
    the previous question's later parts.
  - **Not repeated in a connect snapshot.** A console that reconnects between the close and
    `question.detected` shows that question once `question.detected` arrives. Clients accept a
    `question.detected` with no `question.closed` before it.
  - It is not in `tracker.updated`, a question is not selectable on it, and `/select` on its ID still answers
    409 `unknown_question` until `question.detected`. It adds no latency stage.

An illustrative `ir` stream excerpt of a model-split question (partial, tracker and latency frames are left
out). The console shows "Searching…" from seq 21; the split takes 1.6 s, so the parts arrive with seq 22:

```jsonl ir-closed
{"type": "transcript.final", "session_id": "q7Xb2mN4pL9sT1vW6yZ3aC", "seq": 20, "ts": "2027-01-29T13:01:39.300Z", "data": {"segment_id": "S-9", "speaker_role": "analyst", "speaker_id": "AN-2", "text": "Two on medical cost. First, what are you assuming for utilization in 2027, and second, how does that compare with the trend you saw this year?", "t_start": 91.2, "t_end": 98.6, "markers": []}}
{"type": "question.closed", "session_id": "q7Xb2mN4pL9sT1vW6yZ3aC", "seq": 21, "ts": "2027-01-29T13:01:40.003Z", "data": {"question_id": "Q-3"}}
{"type": "question.detected", "session_id": "q7Xb2mN4pL9sT1vW6yZ3aC", "seq": 22, "ts": "2027-01-29T13:01:41.610Z", "data": {"question_id": "Q-3", "text": "Two on medical cost. First, what are you assuming for utilization in 2027, and second, how does that compare with the trend you saw this year?", "parts": [{"part": 0, "text": "what are you assuming for utilization in 2027"}, {"part": 1, "text": "how does that compare with the trend you saw this year?"}], "follow_up_of": null, "context_block_id": null, "speaker_id": "AN-2", "segment_ids": ["S-9"]}}
```
- **`exec.display`** is sent only after a human `confirm` or `override`. It carries the block ID only; the
  Executive view fetches `GET /api/blocks/{block_id}` (approved bullets; Executive responses never contain
  internal notes) and `GET /api/documents/{id}/pages/{n}.png` (`redacted` for Executive) and highlights the
  block's regions. Figures on screen come from that approved block. `clear` and `offline` send no `exec.display`;
  they change `session.state.display.status` to `cleared` / `offline` on the `ir` stream. On the `exec` stream
  both are `cleared`: the iPad clears the answer quietly and Executive frames never carry "offline" (Q6).
  `clear` / `offline` change the iPad only when that part is the one on display (Rob, #75 Lead Q2): the server
  sends `session.state` `cleared` / `offline` and, if a proposal still awaits the Executive (gate=`exec`), a
  second `session.state` with that `awaiting_confirm`, so the block goes and the banner stays (`ir-gate` below).
  On any other open part they only close that part (tracker) and leave the block on the iPad as it is; if that
  part is the one `awaiting_confirm` names, the banner moves to the next part in the gate `exec` queue.
- **The iPad view** (`live_allowlist.json` `exec_projection.ipad`): the answer area shows the block of the
  latest `exec.display`. `session.state` display `showing` and `awaiting_confirm` keep it; `none`, `cleared`
  (including `offline`, sent as `cleared`) and session `ended` clear it. `awaiting_confirm` only adds the small
  banner "Question N · Part M · Podium proposal ready" (from `question_id` and `part`, part counted from 1) with
  **Confirm** over the kept block; any other `session.state` removes the banner.
- **Reminder cards on the iPad:** a reminder card stays on the iPad until the next `exec.display` (a new
  `display_id`), a display `cleared` (including `offline`, sent as `cleared`), session `ended`, or a local dismiss
  by the Executive. The page keeps dismissed `reminder_event_id`s for the session (`sessionStorage`) and skips them
  in a snapshot. The cards "still on the iPad" in a snapshot are those shown since the current display began.
- **`session.state.display`** by status: `awaiting_confirm` (gate=`exec` only) names `question_id` and `part`
  with `block_id` and `display_id` null — the iPad keeps the previous block (Q1) and shows the small banner
  "Question 2 · Part 1 · Podium proposal ready" (part counted from 1) and **Confirm**, never the analyst's
  words, and the proposed approved text appears only after the tap
  brings `exec.display` (blind confirm, Q2); `showing` names
  all four; `none` / `cleared` / `offline` name nothing.
- **Executive frames never contain** `guard_swapped`, `picked_block_id`, `confidence`, `alternatives`,
  `low_retrieval_support`, transcript or question text, internal notes or object IDs; the Executive schemas are
  closed (`additionalProperties: false`).
- **Executive projection** (Lead finding 2): `live_event` stores the `ir` frame. Every Executive frame is a fixed
  projection of one stored `ir` event (`live_allowlist.json` `exec_projection.events`), and that row's
  `exec_seq` is the Executive `seq`. `session.state` → `session.state`, identical except that `display.status` `offline` is sent as
  `cleared` (Q6); `exec.display` → identical; `reminder.shown` (IR's tap, D5) → `reminder.triggered` carrying the
  first five keys (Executive shape) of that reminder's stored `reminder.triggered`. Nothing else reaches the
  Executive stream; the keyword-triggered `reminder.triggered` row never has an `exec_seq`. Snapshots and
  heartbeats are projected the same way and are not stored.
- **`viewers.updated` is merged** (Security B1): the first change after a quiet period is sent at once; further
  connects and disconnects within the window are merged into one event carrying the list at the end of the
  window, and nothing is sent when the list is unchanged. So at most one `viewers.updated` per
  `LIVE_VIEWERS_COALESCE_MS` (1000) per session is broadcast, and only the merged event is stored. A refused
  socket never appears in the list.

Example `ir` stream (one SIM-A session; snapshot at seq 0, then broadcasts):

```jsonl ir-stream
{"type": "session.state", "session_id": "q7Xb2mN4pL9sT1vW6yZ3aC", "seq": 0, "ts": "2027-01-29T13:00:00.112Z", "data": {"status": "created", "source": "script", "script_id": "SIM-A", "speed": 1, "gate": "ir", "input": "ok", "display": {"status": "none", "display_id": null, "question_id": null, "part": null, "block_id": null}}}
{"type": "session.state", "session_id": "q7Xb2mN4pL9sT1vW6yZ3aC", "seq": 1, "ts": "2027-01-29T13:00:01.004Z", "data": {"status": "running", "source": "script", "script_id": "SIM-A", "speed": 1, "gate": "ir", "input": "ok", "display": {"status": "none", "display_id": null, "question_id": null, "part": null, "block_id": null}}}
{"type": "transcript.final", "session_id": "q7Xb2mN4pL9sT1vW6yZ3aC", "seq": 2, "ts": "2027-01-29T13:00:21.350Z", "data": {"segment_id": "S-3", "speaker_role": "operator", "speaker_id": "OPERATOR", "text": "Our next question comes from Avery Chen with Fabrikam Securities. Your line is open.", "t_start": 14.96, "t_end": 20.34, "markers": []}}
{"type": "turn.updated", "session_id": "q7Xb2mN4pL9sT1vW6yZ3aC", "seq": 3, "ts": "2027-01-29T13:00:21.351Z", "data": {"speaker_role": "analyst", "speaker_id": "AN-1", "source": "operator_cue", "follow_up": false}}
{"type": "transcript.partial", "session_id": "q7Xb2mN4pL9sT1vW6yZ3aC", "seq": 4, "ts": "2027-01-29T13:00:25.010Z", "data": {"segment_id": "S-4", "speaker_role": "analyst", "speaker_id": "AN-1", "text": "Thanks for taking my question. Morgan, could you unpack", "t_start": 20.94}}
{"type": "transcript.final", "session_id": "q7Xb2mN4pL9sT1vW6yZ3aC", "seq": 5, "ts": "2027-01-29T13:00:32.720Z", "data": {"segment_id": "S-4", "speaker_role": "analyst", "speaker_id": "AN-1", "text": "Thanks for taking my question. Morgan, could you unpack the assumptions behind the seven-forty to seven-sixty EPS range, specifically what you've assumed for the MBR and for buybacks?", "t_start": 20.94, "t_end": 31.71, "markers": []}}
{"type": "question.detected", "session_id": "q7Xb2mN4pL9sT1vW6yZ3aC", "seq": 6, "ts": "2027-01-29T13:00:32.731Z", "data": {"question_id": "Q-1", "text": "Morgan, could you unpack the assumptions behind the seven-forty to seven-sixty EPS range, specifically what you've assumed for the MBR and for buybacks?", "parts": [{"part": 0, "text": "could you unpack the assumptions behind the seven-forty to seven-sixty EPS range, specifically what you've assumed for the MBR and for buybacks?"}], "follow_up_of": null, "context_block_id": null, "speaker_id": "AN-1", "segment_ids": ["S-4"]}}
{"type": "candidates.updated", "session_id": "q7Xb2mN4pL9sT1vW6yZ3aC", "seq": 7, "ts": "2027-01-29T13:00:33.640Z", "data": {"question_id": "Q-1", "part": 0, "retriever": "search", "result": {"text": "could you unpack the assumptions behind the seven-forty to seven-sixty EPS range, specifically what you've assumed for the MBR and for buybacks?", "deterministic": false, "rule_id": null, "abstained": false, "match": {"block_id": "FQ-001", "kind": "focus_question", "topic": "FY2027 EPS guidance", "speaker": "Morgan Lee (CFO)", "question": "...", "approved_answer": ["..."], "if_pressed": [{"block_id": "FQ-001-P1", "trigger": "..."}, {"block_id": "FQ-001-P2", "trigger": "..."}], "pages": [8, 9], "regions": [{"page": 8, "polygon": [0.92, 1.1, 10.1, 1.1, 10.1, 3.2, 0.92, 3.2]}], "placemat_ref": "PM-CFO", "confidence": 0.91}, "alternatives": [{"block_id": "FQ-002", "topic": "FY2027 revenue outlook", "score": 0.41}], "timings": {"rules_ms": 1, "split_ms": 0, "embed_ms": 80, "search_ms": 120, "pick_ms": 650, "pg_ms": 15, "total_ms": 870}, "guard_swapped": false, "picked_block_id": null, "low_retrieval_support": false}}}
{"type": "latency.sample", "session_id": "q7Xb2mN4pL9sT1vW6yZ3aC", "seq": 8, "ts": "2027-01-29T13:00:33.641Z", "data": {"stage": "candidates_emit_ms", "value_ms": 1930, "question_id": "Q-1", "part": 0, "display_id": null}}
{"type": "viewers.updated", "session_id": "q7Xb2mN4pL9sT1vW6yZ3aC", "seq": 9, "ts": "2027-01-29T13:00:34.200Z", "data": {"viewers": [{"connection_id": "C-1", "name": "IR Demo", "role": "IR", "stream": "ir", "connected_at": "2027-01-29T13:00:00.100Z"}, {"connection_id": "C-2", "name": "Exec Demo", "role": "Executive", "stream": "exec", "connected_at": "2027-01-29T13:00:34.198Z"}]}}
{"type": "selection.made", "session_id": "q7Xb2mN4pL9sT1vW6yZ3aC", "seq": 10, "ts": "2027-01-29T13:00:36.902Z", "data": {"question_id": "Q-1", "part": 0, "action": "confirm", "proposed_block_id": "FQ-001", "proposed_confidence": 0.91, "selected_block_id": "FQ-001", "source": "podium", "actor_role": "IR", "actor_name": "IR Demo", "display_id": 1, "latency_ms": 3262}}
{"type": "exec.display", "session_id": "q7Xb2mN4pL9sT1vW6yZ3aC", "seq": 11, "ts": "2027-01-29T13:00:36.903Z", "data": {"question_id": "Q-1", "part": 0, "block_id": "FQ-001", "display_id": 1}}
{"type": "session.state", "session_id": "q7Xb2mN4pL9sT1vW6yZ3aC", "seq": 12, "ts": "2027-01-29T13:00:36.904Z", "data": {"status": "running", "source": "script", "script_id": "SIM-A", "speed": 1, "gate": "ir", "input": "ok", "display": {"status": "showing", "display_id": 1, "question_id": "Q-1", "part": 0, "block_id": "FQ-001"}}}
{"type": "tracker.updated", "session_id": "q7Xb2mN4pL9sT1vW6yZ3aC", "seq": 13, "ts": "2027-01-29T13:00:36.905Z", "data": {"questions": [{"question_id": "Q-1", "text": "Morgan, could you unpack the assumptions behind the seven-forty to seven-sixty EPS range, specifically what you've assumed for the MBR and for buybacks?", "follow_up_of": null, "status": "answered", "parts": [{"part": 0, "status": "displayed", "proposed_block_id": "FQ-001", "selected_block_id": "FQ-001"}]}]}}
{"type": "latency.sample", "session_id": "q7Xb2mN4pL9sT1vW6yZ3aC", "seq": 14, "ts": "2027-01-29T13:00:37.101Z", "data": {"stage": "exec_render_ms", "value_ms": 198, "question_id": "Q-1", "part": 0, "display_id": 1}}
{"type": "reminder.triggered", "session_id": "q7Xb2mN4pL9sT1vW6yZ3aC", "seq": 15, "ts": "2027-01-29T13:02:41.515Z", "data": {"reminder_event_id": "R-1", "reminder_id": "REM-01", "title": "Medicaid", "severity": "info", "approved_text": "2027 Medicaid rates improving and better aligned with acuity; modest margin improvement. Do not name individual states.", "related_ids": ["FQ-019"], "keyword": "medicaid", "question_id": null, "shown_to_exec": false}}
{"type": "reminder.shown", "session_id": "q7Xb2mN4pL9sT1vW6yZ3aC", "seq": 16, "ts": "2027-01-29T13:02:44.020Z", "data": {"reminder_event_id": "R-1", "reminder_id": "REM-01", "actor_role": "IR", "actor_name": "IR Demo"}}
{"type": "selection.made", "session_id": "q7Xb2mN4pL9sT1vW6yZ3aC", "seq": 17, "ts": "2027-01-29T13:02:50.310Z", "data": {"question_id": "Q-1", "part": 0, "action": "offline", "proposed_block_id": "FQ-001", "proposed_confidence": 0.91, "selected_block_id": null, "source": "ir", "actor_role": "IR", "actor_name": "IR Demo", "display_id": null, "latency_ms": 137670}}
{"type": "session.state", "session_id": "q7Xb2mN4pL9sT1vW6yZ3aC", "seq": 18, "ts": "2027-01-29T13:02:50.311Z", "data": {"status": "running", "source": "script", "script_id": "SIM-A", "speed": 1, "gate": "ir", "input": "ok", "display": {"status": "offline", "display_id": null, "question_id": null, "part": null, "block_id": null}}}
{"type": "heartbeat", "session_id": "q7Xb2mN4pL9sT1vW6yZ3aC", "seq": 18, "ts": "2027-01-29T13:03:10.311Z", "data": {}}
{"type": "session.state", "session_id": "q7Xb2mN4pL9sT1vW6yZ3aC", "seq": 19, "ts": "2027-01-29T13:03:35.000Z", "data": {"status": "stopped", "source": "script", "script_id": "SIM-A", "speed": 1, "gate": "ir", "input": "ok", "display": {"status": "offline", "display_id": null, "question_id": null, "part": null, "block_id": null}}}
```

C-1's own `viewers.updated` (its connect counts as a change) is left out of this excerpt (Rob, S3).

The same session on the `exec` stream (the iPad joined at 13:00:34; its own seq, no gaps; IR's **Take
offline** at 13:02:50 reaches the iPad as a plain `cleared`):

```jsonl exec-stream
{"type": "session.state", "session_id": "q7Xb2mN4pL9sT1vW6yZ3aC", "seq": 0, "ts": "2027-01-29T13:00:34.199Z", "data": {"status": "running", "source": "script", "script_id": "SIM-A", "speed": 1, "gate": "ir", "input": "ok", "display": {"status": "none", "display_id": null, "question_id": null, "part": null, "block_id": null}}}
{"type": "exec.display", "session_id": "q7Xb2mN4pL9sT1vW6yZ3aC", "seq": 1, "ts": "2027-01-29T13:00:36.903Z", "data": {"question_id": "Q-1", "part": 0, "block_id": "FQ-001", "display_id": 1}}
{"type": "session.state", "session_id": "q7Xb2mN4pL9sT1vW6yZ3aC", "seq": 2, "ts": "2027-01-29T13:00:36.904Z", "data": {"status": "running", "source": "script", "script_id": "SIM-A", "speed": 1, "gate": "ir", "input": "ok", "display": {"status": "showing", "display_id": 1, "question_id": "Q-1", "part": 0, "block_id": "FQ-001"}}}
{"type": "reminder.triggered", "session_id": "q7Xb2mN4pL9sT1vW6yZ3aC", "seq": 3, "ts": "2027-01-29T13:02:44.021Z", "data": {"reminder_event_id": "R-1", "reminder_id": "REM-01", "title": "Medicaid", "severity": "info", "approved_text": "2027 Medicaid rates improving and better aligned with acuity; modest margin improvement. Do not name individual states."}}
{"type": "session.state", "session_id": "q7Xb2mN4pL9sT1vW6yZ3aC", "seq": 4, "ts": "2027-01-29T13:02:50.311Z", "data": {"status": "running", "source": "script", "script_id": "SIM-A", "speed": 1, "gate": "ir", "input": "ok", "display": {"status": "cleared", "display_id": null, "question_id": null, "part": null, "block_id": null}}}
{"type": "heartbeat", "session_id": "q7Xb2mN4pL9sT1vW6yZ3aC", "seq": 4, "ts": "2027-01-29T13:03:10.312Z", "data": {}}
{"type": "session.state", "session_id": "q7Xb2mN4pL9sT1vW6yZ3aC", "seq": 5, "ts": "2027-01-29T13:03:35.000Z", "data": {"status": "stopped", "source": "script", "script_id": "SIM-A", "speed": 1, "gate": "ir", "input": "ok", "display": {"status": "cleared", "display_id": null, "question_id": null, "part": null, "block_id": null}}}
```

Reconnect snapshots (not part of the traces above): IR reloads the console at 13:02:46 (`ir` seq 16) and the
iPad reconnects at 13:02:47 (`exec` seq 3), while FQ-001 is on display and the Medicaid card has been shown:

```jsonl ir-snapshot
{"type": "session.state", "session_id": "q7Xb2mN4pL9sT1vW6yZ3aC", "seq": 16, "ts": "2027-01-29T13:02:46.510Z", "data": {"status": "running", "source": "script", "script_id": "SIM-A", "speed": 1, "gate": "ir", "input": "ok", "display": {"status": "showing", "display_id": 1, "question_id": "Q-1", "part": 0, "block_id": "FQ-001"}}}
{"type": "viewers.updated", "session_id": "q7Xb2mN4pL9sT1vW6yZ3aC", "seq": 16, "ts": "2027-01-29T13:02:46.511Z", "data": {"viewers": [{"connection_id": "C-2", "name": "Exec Demo", "role": "Executive", "stream": "exec", "connected_at": "2027-01-29T13:00:34.198Z"}, {"connection_id": "C-3", "name": "IR Demo", "role": "IR", "stream": "ir", "connected_at": "2027-01-29T13:02:46.509Z"}]}}
{"type": "tracker.updated", "session_id": "q7Xb2mN4pL9sT1vW6yZ3aC", "seq": 16, "ts": "2027-01-29T13:02:46.511Z", "data": {"questions": [{"question_id": "Q-1", "text": "Morgan, could you unpack the assumptions behind the seven-forty to seven-sixty EPS range, specifically what you've assumed for the MBR and for buybacks?", "follow_up_of": null, "status": "answered", "parts": [{"part": 0, "status": "displayed", "proposed_block_id": "FQ-001", "selected_block_id": "FQ-001"}]}]}}
{"type": "exec.display", "session_id": "q7Xb2mN4pL9sT1vW6yZ3aC", "seq": 16, "ts": "2027-01-29T13:02:46.512Z", "data": {"question_id": "Q-1", "part": 0, "block_id": "FQ-001", "display_id": 1}}
{"type": "candidates.updated", "session_id": "q7Xb2mN4pL9sT1vW6yZ3aC", "seq": 16, "ts": "2027-01-29T13:02:46.512Z", "data": {"question_id": "Q-1", "part": 0, "retriever": "search", "result": {"text": "could you unpack the assumptions behind the seven-forty to seven-sixty EPS range, specifically what you've assumed for the MBR and for buybacks?", "deterministic": false, "rule_id": null, "abstained": false, "match": {"block_id": "FQ-001", "kind": "focus_question", "topic": "FY2027 EPS guidance", "speaker": "Morgan Lee (CFO)", "question": "...", "approved_answer": ["..."], "if_pressed": [{"block_id": "FQ-001-P1", "trigger": "..."}, {"block_id": "FQ-001-P2", "trigger": "..."}], "pages": [8, 9], "regions": [{"page": 8, "polygon": [0.92, 1.1, 10.1, 1.1, 10.1, 3.2, 0.92, 3.2]}], "placemat_ref": "PM-CFO", "confidence": 0.91}, "alternatives": [{"block_id": "FQ-002", "topic": "FY2027 revenue outlook", "score": 0.41}], "timings": {"rules_ms": 1, "split_ms": 0, "embed_ms": 80, "search_ms": 120, "pick_ms": 650, "pg_ms": 15, "total_ms": 870}, "guard_swapped": false, "picked_block_id": null, "low_retrieval_support": false}}}
{"type": "reminder.triggered", "session_id": "q7Xb2mN4pL9sT1vW6yZ3aC", "seq": 16, "ts": "2027-01-29T13:02:46.513Z", "data": {"reminder_event_id": "R-1", "reminder_id": "REM-01", "title": "Medicaid", "severity": "info", "approved_text": "2027 Medicaid rates improving and better aligned with acuity; modest margin improvement. Do not name individual states.", "related_ids": ["FQ-019"], "keyword": "medicaid", "question_id": null, "shown_to_exec": true}}
```

```jsonl exec-snapshot
{"type": "session.state", "session_id": "q7Xb2mN4pL9sT1vW6yZ3aC", "seq": 3, "ts": "2027-01-29T13:02:47.204Z", "data": {"status": "running", "source": "script", "script_id": "SIM-A", "speed": 1, "gate": "ir", "input": "ok", "display": {"status": "showing", "display_id": 1, "question_id": "Q-1", "part": 0, "block_id": "FQ-001"}}}
{"type": "exec.display", "session_id": "q7Xb2mN4pL9sT1vW6yZ3aC", "seq": 3, "ts": "2027-01-29T13:02:47.204Z", "data": {"question_id": "Q-1", "part": 0, "block_id": "FQ-001", "display_id": 1}}
{"type": "reminder.triggered", "session_id": "q7Xb2mN4pL9sT1vW6yZ3aC", "seq": 3, "ts": "2027-01-29T13:02:47.205Z", "data": {"reminder_event_id": "R-1", "reminder_id": "REM-01", "title": "Medicaid", "severity": "info", "approved_text": "2027 Medicaid rates improving and better aligned with acuity; modest margin improvement. Do not name individual states."}}
```

Blind confirm on a gate=`exec` session, with Rob's #75 Lead Q1 and Q2 (an excerpt of the `ir` stream: transcript,
tracker and latency frames are left out). FQ-001 is on the iPad when Q-2 is detected. While Q-2 part 0 awaits the
tap the iPad keeps FQ-001 and shows the small banner "Question 2 · Part 1 · Podium proposal ready" with
**Confirm**; it sends `{"question_id": "Q-2", "part": 0, "block_id": null, "action": "confirm"}` and the
approved block arrives only with `exec.display`. IR's **Clear** of Q-2 part 1 (not on display) changes nothing on
the iPad; IR's **Take offline** of Q-2 part 0 (on display) while Q-3 awaits drops the block and keeps the banner:

```jsonl ir-gate
{"type": "exec.display", "session_id": "Hk3vR8wQ2zN5tY7uB1mC4x", "seq": 31, "ts": "2027-01-29T13:00:40.100Z", "data": {"question_id": "Q-1", "part": 0, "block_id": "FQ-001", "display_id": 1}}
{"type": "session.state", "session_id": "Hk3vR8wQ2zN5tY7uB1mC4x", "seq": 32, "ts": "2027-01-29T13:00:40.101Z", "data": {"status": "running", "source": "script", "script_id": "SIM-A", "speed": 1, "gate": "exec", "input": "ok", "display": {"status": "showing", "display_id": 1, "question_id": "Q-1", "part": 0, "block_id": "FQ-001"}}}
{"type": "question.detected", "session_id": "Hk3vR8wQ2zN5tY7uB1mC4x", "seq": 33, "ts": "2027-01-29T13:00:58.300Z", "data": {"question_id": "Q-2", "text": "What gets you to the top end versus the bottom end, and how much of that lands in the first half?", "parts": [{"part": 0, "text": "What gets you to the top end versus the bottom end"}, {"part": 1, "text": "how much of that lands in the first half?"}], "follow_up_of": "Q-1", "context_block_id": "FQ-001", "speaker_id": "AN-1", "segment_ids": ["S-6"]}}
{"type": "candidates.updated", "session_id": "Hk3vR8wQ2zN5tY7uB1mC4x", "seq": 34, "ts": "2027-01-29T13:00:59.366Z", "data": {"question_id": "Q-2", "part": 0, "retriever": "search", "result": {"text": "What gets you to the top end versus the bottom end", "deterministic": false, "rule_id": null, "abstained": false, "match": {"block_id": "FQ-001-P1", "kind": "if_pressed", "topic": "FY2027 EPS guidance", "speaker": "Morgan Lee (CFO)", "question": "...", "approved_answer": ["..."], "if_pressed": [], "pages": [9], "regions": [{"page": 9, "polygon": [0.92, 1.1, 10.1, 1.1, 10.1, 3.2, 0.92, 3.2]}], "placemat_ref": "PM-CFO", "confidence": 0.88}, "alternatives": [], "timings": {"rules_ms": 1, "split_ms": 210, "embed_ms": 80, "search_ms": 120, "pick_ms": 640, "pg_ms": 15, "total_ms": 1066}, "guard_swapped": false, "picked_block_id": null, "low_retrieval_support": false}}}
{"type": "session.state", "session_id": "Hk3vR8wQ2zN5tY7uB1mC4x", "seq": 35, "ts": "2027-01-29T13:00:59.367Z", "data": {"status": "running", "source": "script", "script_id": "SIM-A", "speed": 1, "gate": "exec", "input": "ok", "display": {"status": "awaiting_confirm", "display_id": null, "question_id": "Q-2", "part": 0, "block_id": null}}}
{"type": "candidates.updated", "session_id": "Hk3vR8wQ2zN5tY7uB1mC4x", "seq": 36, "ts": "2027-01-29T13:00:59.540Z", "data": {"question_id": "Q-2", "part": 1, "retriever": "search", "result": {"text": "how much of that lands in the first half?", "deterministic": false, "rule_id": null, "abstained": false, "match": {"block_id": "FQ-001-P2", "kind": "if_pressed", "topic": "FY2027 EPS guidance", "speaker": "Morgan Lee (CFO)", "question": "...", "approved_answer": ["..."], "if_pressed": [], "pages": [9], "regions": [{"page": 9, "polygon": [0.92, 1.1, 10.1, 1.1, 10.1, 3.2, 0.92, 3.2]}], "placemat_ref": "PM-CFO", "confidence": 0.84}, "alternatives": [], "timings": {"rules_ms": 1, "split_ms": 210, "embed_ms": 80, "search_ms": 120, "pick_ms": 640, "pg_ms": 15, "total_ms": 1066}, "guard_swapped": false, "picked_block_id": null, "low_retrieval_support": false}}}
{"type": "selection.made", "session_id": "Hk3vR8wQ2zN5tY7uB1mC4x", "seq": 37, "ts": "2027-01-29T13:01:03.400Z", "data": {"question_id": "Q-2", "part": 1, "action": "clear", "proposed_block_id": "FQ-001-P2", "proposed_confidence": 0.84, "selected_block_id": null, "source": "ir", "actor_role": "IR", "actor_name": "IR Demo", "display_id": null, "latency_ms": 3860}}
{"type": "selection.made", "session_id": "Hk3vR8wQ2zN5tY7uB1mC4x", "seq": 38, "ts": "2027-01-29T13:01:05.879Z", "data": {"question_id": "Q-2", "part": 0, "action": "confirm", "proposed_block_id": "FQ-001-P1", "proposed_confidence": 0.88, "selected_block_id": "FQ-001-P1", "source": "podium", "actor_role": "Executive", "actor_name": "Exec Demo", "display_id": 2, "latency_ms": 6513}}
{"type": "exec.display", "session_id": "Hk3vR8wQ2zN5tY7uB1mC4x", "seq": 39, "ts": "2027-01-29T13:01:05.880Z", "data": {"question_id": "Q-2", "part": 0, "block_id": "FQ-001-P1", "display_id": 2}}
{"type": "session.state", "session_id": "Hk3vR8wQ2zN5tY7uB1mC4x", "seq": 40, "ts": "2027-01-29T13:01:05.881Z", "data": {"status": "running", "source": "script", "script_id": "SIM-A", "speed": 1, "gate": "exec", "input": "ok", "display": {"status": "showing", "display_id": 2, "question_id": "Q-2", "part": 0, "block_id": "FQ-001-P1"}}}
{"type": "question.detected", "session_id": "Hk3vR8wQ2zN5tY7uB1mC4x", "seq": 41, "ts": "2027-01-29T13:01:40.020Z", "data": {"question_id": "Q-3", "text": "On medical cost trend, what are you assuming for utilization in 2027?", "parts": [{"part": 0, "text": "On medical cost trend, what are you assuming for utilization in 2027?"}], "follow_up_of": null, "context_block_id": null, "speaker_id": "AN-2", "segment_ids": ["S-9"]}}
{"type": "candidates.updated", "session_id": "Hk3vR8wQ2zN5tY7uB1mC4x", "seq": 42, "ts": "2027-01-29T13:01:41.110Z", "data": {"question_id": "Q-3", "part": 0, "retriever": "search", "result": {"text": "On medical cost trend, what are you assuming for utilization in 2027?", "deterministic": false, "rule_id": null, "abstained": false, "match": {"block_id": "FQ-003", "kind": "focus_question", "topic": "Medical cost trend", "speaker": "Morgan Lee (CFO)", "question": "...", "approved_answer": ["..."], "if_pressed": [], "pages": [12], "regions": [{"page": 12, "polygon": [0.92, 1.1, 10.1, 1.1, 10.1, 3.2, 0.92, 3.2]}], "placemat_ref": "PM-CFO", "confidence": 0.86}, "alternatives": [], "timings": {"rules_ms": 1, "split_ms": 210, "embed_ms": 80, "search_ms": 120, "pick_ms": 640, "pg_ms": 15, "total_ms": 1066}, "guard_swapped": false, "picked_block_id": null, "low_retrieval_support": false}}}
{"type": "session.state", "session_id": "Hk3vR8wQ2zN5tY7uB1mC4x", "seq": 43, "ts": "2027-01-29T13:01:41.111Z", "data": {"status": "running", "source": "script", "script_id": "SIM-A", "speed": 1, "gate": "exec", "input": "ok", "display": {"status": "awaiting_confirm", "display_id": null, "question_id": "Q-3", "part": 0, "block_id": null}}}
{"type": "selection.made", "session_id": "Hk3vR8wQ2zN5tY7uB1mC4x", "seq": 44, "ts": "2027-01-29T13:01:44.300Z", "data": {"question_id": "Q-2", "part": 0, "action": "offline", "proposed_block_id": "FQ-001-P1", "proposed_confidence": 0.88, "selected_block_id": null, "source": "ir", "actor_role": "IR", "actor_name": "IR Demo", "display_id": null, "latency_ms": 44934}}
{"type": "session.state", "session_id": "Hk3vR8wQ2zN5tY7uB1mC4x", "seq": 45, "ts": "2027-01-29T13:01:44.301Z", "data": {"status": "running", "source": "script", "script_id": "SIM-A", "speed": 1, "gate": "exec", "input": "ok", "display": {"status": "offline", "display_id": null, "question_id": null, "part": null, "block_id": null}}}
{"type": "session.state", "session_id": "Hk3vR8wQ2zN5tY7uB1mC4x", "seq": 46, "ts": "2027-01-29T13:01:44.302Z", "data": {"status": "running", "source": "script", "script_id": "SIM-A", "speed": 1, "gate": "exec", "input": "ok", "display": {"status": "awaiting_confirm", "display_id": null, "question_id": "Q-3", "part": 0, "block_id": null}}}
```

The same frames on the `exec` stream (the projection of the `ir-gate` rows above):

```jsonl exec-gate
{"type": "exec.display", "session_id": "Hk3vR8wQ2zN5tY7uB1mC4x", "seq": 3, "ts": "2027-01-29T13:00:40.100Z", "data": {"question_id": "Q-1", "part": 0, "block_id": "FQ-001", "display_id": 1}}
{"type": "session.state", "session_id": "Hk3vR8wQ2zN5tY7uB1mC4x", "seq": 4, "ts": "2027-01-29T13:00:40.101Z", "data": {"status": "running", "source": "script", "script_id": "SIM-A", "speed": 1, "gate": "exec", "input": "ok", "display": {"status": "showing", "display_id": 1, "question_id": "Q-1", "part": 0, "block_id": "FQ-001"}}}
{"type": "session.state", "session_id": "Hk3vR8wQ2zN5tY7uB1mC4x", "seq": 5, "ts": "2027-01-29T13:00:59.367Z", "data": {"status": "running", "source": "script", "script_id": "SIM-A", "speed": 1, "gate": "exec", "input": "ok", "display": {"status": "awaiting_confirm", "display_id": null, "question_id": "Q-2", "part": 0, "block_id": null}}}
{"type": "exec.display", "session_id": "Hk3vR8wQ2zN5tY7uB1mC4x", "seq": 6, "ts": "2027-01-29T13:01:05.880Z", "data": {"question_id": "Q-2", "part": 0, "block_id": "FQ-001-P1", "display_id": 2}}
{"type": "session.state", "session_id": "Hk3vR8wQ2zN5tY7uB1mC4x", "seq": 7, "ts": "2027-01-29T13:01:05.881Z", "data": {"status": "running", "source": "script", "script_id": "SIM-A", "speed": 1, "gate": "exec", "input": "ok", "display": {"status": "showing", "display_id": 2, "question_id": "Q-2", "part": 0, "block_id": "FQ-001-P1"}}}
{"type": "session.state", "session_id": "Hk3vR8wQ2zN5tY7uB1mC4x", "seq": 8, "ts": "2027-01-29T13:01:41.111Z", "data": {"status": "running", "source": "script", "script_id": "SIM-A", "speed": 1, "gate": "exec", "input": "ok", "display": {"status": "awaiting_confirm", "display_id": null, "question_id": "Q-3", "part": 0, "block_id": null}}}
{"type": "session.state", "session_id": "Hk3vR8wQ2zN5tY7uB1mC4x", "seq": 9, "ts": "2027-01-29T13:01:44.301Z", "data": {"status": "running", "source": "script", "script_id": "SIM-A", "speed": 1, "gate": "exec", "input": "ok", "display": {"status": "cleared", "display_id": null, "question_id": null, "part": null, "block_id": null}}}
{"type": "session.state", "session_id": "Hk3vR8wQ2zN5tY7uB1mC4x", "seq": 10, "ts": "2027-01-29T13:01:44.302Z", "data": {"status": "running", "source": "script", "script_id": "SIM-A", "speed": 1, "gate": "exec", "input": "ok", "display": {"status": "awaiting_confirm", "display_id": null, "question_id": "Q-3", "part": 0, "block_id": null}}}
```

The iPad reloads at 13:01:02, while Q-2 part 0 awaits: the snapshot redraws the banner and the kept FQ-001.

```jsonl exec-gate-snapshot
{"type": "session.state", "session_id": "Hk3vR8wQ2zN5tY7uB1mC4x", "seq": 5, "ts": "2027-01-29T13:01:02.204Z", "data": {"status": "running", "source": "script", "script_id": "SIM-A", "speed": 1, "gate": "exec", "input": "ok", "display": {"status": "awaiting_confirm", "display_id": null, "question_id": "Q-2", "part": 0, "block_id": null}}}
{"type": "exec.display", "session_id": "Hk3vR8wQ2zN5tY7uB1mC4x", "seq": 5, "ts": "2027-01-29T13:01:02.204Z", "data": {"question_id": "Q-1", "part": 0, "block_id": "FQ-001", "display_id": 1}}
```

**Inbound frames.** The only frame a browser may send on `/ws/live/{id}?role=exec` is the render ack; the
`role=ir` socket takes no inbound frames (controls are REST). The server counts only the first ack per
`display_id` per session (reconnects, snapshot re-sends and extra iPads add no samples) and emits
`latency.sample` `exec_render_ms` = ack receipt − its own first `exec.display` send time. An ack that is stale or
duplicate (a `display_id` that is not the current one, or one already counted) is ignored, not closed with 1008:
a render can race a new `exec.display`. Only a malformed frame or any other type is unexpected.

```jsonl frames
{"type": "ack", "display_id": 1}
```

**`POST /api/live/sessions/{id}/select`** — body `{question_id, part, block_id|null, action}`; response
`200 {"display_id": n|null}` (same shape for every role).
- **Open questions** (Rob, #75 Q3): IR may act on any question still open in the session, not only the latest.
  A question is open from its `question.detected` until every part is `displayed`, `cleared` or `offline`;
  `pending`, `proposed` and `abstained` parts keep it open, so IR can still override an abstained part or take it
  offline. Question-level tracker `status`: `open` while any part is `pending`, `proposed` or `abstained`;
  otherwise `answered` if any part was displayed, else `offline` if any part was taken offline, else `cleared`.
  Client and server rule: a question is **selectable** when tracker `status == "open"` or `question_id ==` the
  `session.state` display's `question_id`, or it is the question of the block on the iPad (the latest
  `exec.display`, kept under the `awaiting_confirm` banner). The question on the Executive display stays
  selectable, so IR can override, clear or take it offline (Rob, #75 edge case 1); the IR snapshot sends
  `candidates.updated` for exactly these questions. An Executive (gate=`exec`) can confirm only the part shown as
  `awaiting_confirm`; any other part returns `nothing_to_confirm`.
- **Gate `exec` queue** (Lead finding 4): `awaiting_confirm` names the earliest open part, in detection order
  (question, then part), whose status is `proposed`. An Executive confirm, or any IR/Admin action (`confirm`,
  `override`, `clear`, `offline`) on that part, resolves it, and `awaiting_confirm` moves to the next such part;
  with none left the display returns to what the iPad holds (`showing` the last block, or `none` / `cleared`).
  While `awaiting_confirm`, the iPad keeps the previous block (if any) under the small banner (Rob, #75 Lead
  Q1); the confirmed block replaces it, and a reload redraws both.
- `confirm`: show the current Podium proposal for (`question_id`, `part`). `block_id` is `null` or must equal
  that proposal (guards against a proposal that changed under the click). Re-confirming the block already on
  display returns its `display_id`, emits nothing and writes no `selection_audit` row (idempotent; Security, #85).
- `override`: IR/Admin show any approved block (`block_id` required; placemats excluded).
- `clear` / `offline`: IR/Admin; `block_id` must be `null`; no `exec.display`, the display status changes.
- Every accepted action except the re-confirm above writes one `selection_audit` row and emits `selection.made`
  (IR stream); `confirm` and `override` then emit `exec.display` with the next `display_id`. No model is called
  on this path.

| Status | `detail` | When |
|---|---|---|
| 403 | `forbidden` | Executive with gate=`ir`; Executive with any action other than `confirm` (D11); Executive `confirm` with a non-null `block_id` (blind confirm; Rob, #85 Q6); a principal without a Live role |
| 404 | `session_not_found` | Unknown session ID |
| 409 | `session_not_active` | Session is `created` or `ended` |
| 409 | `question_closed` | `question_id` is known but not selectable (above) |
| 409 | `unknown_question` | `question_id` was never detected in this session, or `part` is out of range for it |
| 409 | `proposal_changed` | `confirm` with a `block_id` that is not the current proposal |
| 409 | `nothing_to_confirm` | `confirm` on a part that abstained or has no proposal yet |
| 422 | `unknown_block` | `override` with a block ID that is not an approved, non-placemat block; other body errors use FastAPI's 422 list |
| 429 | `rate_limited` | More than `LIVE_SELECT_MAX_PER_S` requests per second (burst twice that) from one user (OID) in this session; each user in each session has its own budget. Checked in the route after the 404 and 403 checks, before any session state (Rob, S3; Security #85 condition 3) |

```jsonl select
{"question_id": "Q-1", "part": 0, "block_id": null, "action": "confirm"}
{"question_id": "Q-1", "part": 0, "block_id": "FQ-001", "action": "confirm"}
{"question_id": "Q-5", "part": 1, "block_id": "FQ-005", "action": "override"}
{"question_id": "Q-12", "part": 0, "block_id": null, "action": "offline"}
{"display_id": 2}
{"display_id": null}
{"detail": "forbidden"}
{"detail": "question_closed"}
{"detail": "unknown_question"}
{"detail": "proposal_changed"}
{"detail": "nothing_to_confirm"}
{"detail": "rate_limited"}
```

**WebSocket close codes** (every refusal is accept-then-close, as in Rehearsal, so the browser sees the code
rather than a failed handshake; reasons are generic and identical across causes):

| Code | Reason | When |
|---|---|---|
| 1000 | `session_ended` | After the final `session.state` (`ended`) |
| 1008 | `session_unavailable` | Unknown or ended session; role not allowed for the requested `role`/socket; missing or disallowed `Origin` (own host or `WS_ALLOWED_ORIGINS`; https except mock mode and localhost); unauthenticated principal; any unexpected or malformed inbound frame (including any frame on `role=ir`; a stale or duplicate ack is ignored, not unexpected); a second audio socket for the session, from any user (Q3) |
| 1009 | `too_big` | Inbound frame over the endpoint's frame cap (`/ws/live/{id}`: `LIVE_WS_MAX_FRAME_BYTES`; audio: `LIVE_AUDIO_MAX_FRAME_BYTES`; never above `WS_MAX_FRAME_BYTES`); nothing more is read from the socket |
| 1013 | `rate_limited` | Inbound frames per second over the endpoint's cap (`LIVE_WS_MAX_FRAMES_PER_S`; audio: `LIVE_AUDIO_MAX_FRAMES_PER_S`; never above `WS_MAX_FRAMES_PER_S`, burst scaled as above), bytes per second over `WS_MAX_BYTES_PER_S`, a reconnect on the same key less than `RECONNECT_MIN_S` after a guard close or a cap refusal (Q4; for audio, the same user's resume, Q3), or a socket cap (`LIVE_MAX_VIEWERS` with `LIVE_IR_RESERVED_VIEWERS` kept for `role=ir`; `LIVE_MAX_SOCKETS_PER_USER`) |

These codes and reasons are the shared guard's (`app/ws_guard.py`, S1 #74) and the same on every app socket,
rehearsal included. 1009 and 1013 close only that socket; they never end a session (Rob, #75 Q7). A live
session keeps running and any permitted viewer reconnects with the same URL; a rehearsal session stays
resumable by its owner within `REHEARSAL_RESUME_GRACE_S`. Only 1008 tells the page to stop reconnecting; after 1009 or 1013 it reconnects with the backoff above.

### Eval contract (M7, frozen in S0)

Frozen by M7 S0 (#8 plan v2; Rob approved D1–D9 on 2026-11-28). The JSON Schemas are
`tests/contracts/eval.*.json` (shared definitions in `eval.common.json`, which reuses `common.json`); every
example below is validated against them by `tests/test_eval_contract.py`. How each figure is computed, its pinned
denominator and its target are in `app/eval/METRICS.md`; the pinned item lists are in `app/eval/baseline.json` (D9).

**Routes (D1), Admin only** (Executive and IR get 403 `insufficient role`, as every Admin route):

- `POST /api/eval/run` `{suite, retriever, repeats?, item_ids?}` → **202** `{run_id, status: "queued"}`.
  `suite` is `retrieval` | `grading` | `live` | `all`; `retriever` is `search` | `pgvector` | `both`; `repeats`
  1–10 (default `EVAL_DEFAULT_REPEATS`); `item_ids` (optional; **omit it** for the full pinned set: a request may
  leave `item_ids` out to run all pinned items, a `null` value is rejected as `invalid_request`, and a client
  treats an absent `item_ids` as all items) lists committed IDs only:
  `E-nnn` for `retrieval`, `PA-nnn` for `grading`, either for `all`, never for `live` (the live suite always plays
  both scripts). No question text, context block, `origin` or other field is accepted (#82; the schema is
  closed). The run is a background task off the event loop; the call returns as soon as the run is queued.
- `GET /api/eval/runs` → `{runs}`: the newest 50 run summaries.
- `GET /api/eval/runs/{id}?offset=&limit=` → the run, its allowlisted `config` snapshot, `metrics` and one page of
  result rows (`limit` default 100, at most 500).
- Run summaries (in `{runs}` and in the run detail) return **`item_ids: null`** when all pinned items were run (the
  request left `item_ids` out), and the submitted IDs otherwise.

**Errors** are `{"detail": "<code>"}` with a code only; they **never echo** submitted values, IDs or question text
(a custom 422 handler replaces FastAPI's default body, S5):

| Status | `detail` | When |
|---|---|---|
| 409 | `eval_busy` | A run is already `queued` or `running` (one run at a time) |
| 409 | `live_active` | A live session not created by the eval runner is running (D6) |
| 422 | `invalid_request` | Body fails `eval.run.request` (unknown field, bad ID shape, duplicate, `repeats` out of range) |
| 422 | `unknown_item` | A well-formed ID that is not in the committed data (server-side membership check, S5) |
| 404 | `run_not_found` | No run with that ID |

So `POST /api/eval/run` answers 409 `eval_busy` or 409 `live_active` before anything is queued.

**Eval vs. demo (D6).** While a run is in progress, creating an IR/exec live session pauses the run at the next item
(status stays `running`; it resumes when no such session runs). Live sessions the eval runner creates carry a
server-side `origin='eval'` attribute that exempts them from the interlock; no client request can set it, and a
session named like the harness gets no exemption.

**Lifecycle.** `queued` → `running` → `succeeded` | `failed` | `interrupted`. A run still `running` at startup, or
over `EVAL_RUN_TIMEOUT_S`, becomes `interrupted`; a failure stores the exception class only (`error_class`), never a
message. Retrieval and grading chat calls are paced to `EVAL_MAX_CHAT_PER_MIN` outside the timed region; the live
suite is never paced.

**Rows (D3).** One `eval_result` row per part per repeat (retrieval, live) or per answer per repeat (grading), with
IDs, scores, flags and timings only: no question, transcript, approved, internal, rationale, evidence or coaching
text, in the stored rows, the API or traces. `actual.top_score` is the post-guard top candidate's score for every
retrieved part, abstains included (#84). `ok` is the lenient result and `ok_strict` the strict one (null for
grading). A run is labelled `baseline: "m7-v1"` only for the full item set on data matching `app/eval/baseline.json`.

```json eval.run.request
{"suite": "retrieval", "retriever": "both", "repeats": 7, "item_ids": ["E-018", "E-116", "E-122"]}
```

```json eval.run.response
{"run_id": "3f1c9a2e-7b4d-4e8a-9c31-5d2e8f6a0b17", "status": "queued"}
```

```json eval.runs.response
{
  "runs": [
    {
      "run_id": "3f1c9a2e-7b4d-4e8a-9c31-5d2e8f6a0b17",
      "suite": "all",
      "retriever": "search",
      "status": "succeeded",
      "repeats": 1,
      "item_ids": null,
      "baseline": "m7-v1",
      "mock_azure": true,
      "created_at": "2026-12-02T15:04:05.120Z",
      "started_at": "2026-12-02T15:04:05.310Z",
      "ended_at": "2026-12-02T15:09:41.870Z",
      "git_sha": "1b36c92",
      "progress": {"done": 213, "total": 213},
      "confident_wrong": 0,
      "verdict": "pass",
      "error_class": null
    }
  ]
}
```

```json eval.result
{
  "run_id": "3f1c9a2e-7b4d-4e8a-9c31-5d2e8f6a0b17",
  "suite": "retrieval",
  "retriever": "search",
  "repeat": 1,
  "item_id": "E-018",
  "part": 0,
  "expected": {"expected_id": "FQ-016", "acceptable_ids": [], "kind": "paraphrase", "context_id": null},
  "actual": {
    "outcome": "correct",
    "abstained": false,
    "block_id": "FQ-016",
    "confidence": 0.91,
    "deterministic": false,
    "rule_id": null,
    "guard_swapped": false,
    "picked_block_id": "FQ-016",
    "low_retrieval_support": false,
    "top_block_id": "FQ-016",
    "top_score": 0.87,
    "candidates": [{"block_id": "FQ-016", "score": 0.87}, {"block_id": "FQ-013", "score": 0.62}],
    "missing_part": false,
    "detected": null,
    "published_parts": 1,
    "error_class": null
  },
  "ok": true,
  "ok_strict": true,
  "timings": {"rules_ms": 1, "embed_ms": 38, "search_ms": 112, "pick_ms": 640, "pg_ms": 9, "total_ms": 806}
}
```

`GET /api/eval/runs/{id}` for a mock `all` run (rows abridged; `live_gate.search` is `app.eval.live.gate()` output
as-is; the single-part gate bucket has n < 100, so its verdict is `invalid`, never `fail`):

```json eval.run.detail
{
  "run_id": "3f1c9a2e-7b4d-4e8a-9c31-5d2e8f6a0b17",
  "suite": "all",
  "retriever": "search",
  "status": "succeeded",
  "repeats": 1,
  "item_ids": null,
  "baseline": "m7-v1",
  "mock_azure": true,
  "created_at": "2026-12-02T15:04:05.120Z",
  "started_at": "2026-12-02T15:04:05.310Z",
  "ended_at": "2026-12-02T15:09:41.870Z",
  "git_sha": "1b36c92",
  "progress": {"done": 213, "total": 213},
  "confident_wrong": 0,
  "verdict": "pass",
  "error_class": null,
  "config": {
    "mock_azure": true,
    "retriever_default": "search",
    "chat_deployment": null,
    "embedding_deployment": null,
    "embedding_dimensions": 1536,
    "match_confidence_threshold": 0.7,
    "candidate_top_k": 5,
    "low_retrieval_floor_search": 0.5,
    "low_retrieval_floor_pgvector": 0.6,
    "topic_carry_part0": true,
    "pick_reasoning_effort": "",
    "live_speculative_part0": false,
    "live_question_end_silence_ms": 700,
    "live_partial_min_interval_ms": 250,
    "live_speed": 4,
    "live_clock": "virtual",
    "eval_max_chat_per_min": 40,
    "eval_run_timeout_s": 14400,
    "eval_set_sha256": "ca0687c892acc687d0561ddc0f5fa50d94d25d367fbd5d26c1d8e0ec18dc9601",
    "practice_answers_sha256": "45c667d4e9527463ec964d7cf76c9a948ea47f3de88715e4bf5b9229fff811bf",
    "live_script_sha256": "375c63a317d819efb5978429291c59502ced3729b369799a70bec210fc5e27cc"
  },
  "metrics": {
    "rows": [
      {
        "suite": "retrieval",
        "retriever": "search",
        "name": "confident_wrong",
        "variant": null,
        "stage": null,
        "bucket": null,
        "unit": "count",
        "per_repeat": [{"value": 0, "num": 0, "den": 133}],
        "pooled": null,
        "mean": 0,
        "min": 0,
        "max": 0,
        "target": {"op": "==", "value": 0, "judged_on": "every_repeat", "scope": "mock"},
        "verdict": "pass"
      },
      {
        "suite": "retrieval",
        "retriever": "search",
        "name": "top1",
        "variant": "lenient",
        "stage": null,
        "bucket": null,
        "unit": "ratio",
        "per_repeat": [{"value": 0.9712, "num": 101, "den": 104}],
        "pooled": null,
        "mean": 0.9712,
        "min": 0.9712,
        "max": 0.9712,
        "target": null,
        "verdict": "report"
      },
      {
        "suite": "retrieval",
        "retriever": "search",
        "name": "top1",
        "variant": "strict",
        "stage": null,
        "bucket": null,
        "unit": "ratio",
        "per_repeat": [{"value": 0.9519, "num": 99, "den": 104}],
        "pooled": null,
        "mean": 0.9519,
        "min": 0.9519,
        "max": 0.9519,
        "target": null,
        "verdict": "report"
      },
      {
        "suite": "grading",
        "retriever": null,
        "name": "wrong_figure",
        "variant": null,
        "stage": null,
        "bucket": null,
        "unit": "ratio",
        "per_repeat": [{"value": 1.0, "num": 15, "den": 15}],
        "pooled": null,
        "mean": 1.0,
        "min": 1.0,
        "max": 1.0,
        "target": {"op": "==", "value": 1.0, "judged_on": "every_repeat", "scope": "mock"},
        "verdict": "pass"
      },
      {
        "suite": "live",
        "retriever": "search",
        "name": "gate_single_close_p95_ms",
        "variant": null,
        "stage": null,
        "bucket": "single",
        "unit": "ms",
        "per_repeat": [{"value": 1380, "num": null, "den": 3}],
        "pooled": {"value": 1380, "num": null, "den": 3},
        "mean": null,
        "min": null,
        "max": null,
        "target": {"op": "<=", "value": 2500, "judged_on": "pooled", "scope": "azure"},
        "verdict": "invalid"
      }
    ],
    "live_gate": {
      "search": {
        "metric": "candidates_emit_ms",
        "timed_from": "question.closed",
        "retriever": "search",
        "single": {
          "target_p95_ms": 2500,
          "min_samples": 100,
          "close": {"n": 3, "p50": 1295, "p95": 1380, "max": 1380},
          "last_word": {"n": 3, "p50": 1995, "p95": 2080, "max": 2080},
          "passed": true
        },
        "multi": {
          "target_p95_ms": 3500,
          "min_samples": 1,
          "provisional_below": 30,
          "close": {"n": 1, "p50": 2140, "p95": 2140, "max": 2140},
          "last_word": {"n": 1, "p50": 2840, "p95": 2840, "max": 2840},
          "provisional": true,
          "passed": true
        },
        "question_end_ms": {"n": 4, "p50": 700, "p95": 700, "max": 700},
        "close_by_label": {
          "single": {"n": 3, "p50": 1295, "p95": 1380, "max": 1380},
          "multi": {"n": 1, "p50": 2140, "p95": 2140, "max": 2140}
        },
        "mismatches": [],
        "valid": false,
        "invalid_reasons": [
          "MOCK_AZURE=true (the gate is measured on Azure)",
          "virtual clock (the gate needs wall-clock timing)",
          "speed x4 scales the end-detection wait (the gate needs x1)",
          "3 single-part samples (the gate needs at least 100)"
        ],
        "passed": null
      }
    },
    "stability": [
      {
        "retriever": "search",
        "item_id": "E-018",
        "part": 0,
        "n": 1,
        "correct_k": 1,
        "correct_strict_k": 1,
        "abstain_k": 0,
        "wrong_k": 0
      }
    ],
    "flags": [{"code": "gate_invalid", "retriever": "search", "item_id": null, "part": null, "k": null, "n": null}],
    "ab_diffs": [],
    "floor_sweep": [
      {
        "retriever": "search",
        "floor": 0.5,
        "flagged": 9,
        "positives": 12,
        "true_positives": 7,
        "precision": 0.7778,
        "recall": 0.5833,
        "in_sample": true
      }
    ]
  },
  "items": {
    "offset": 0,
    "limit": 100,
    "total": 213,
    "rows": [
      {
        "run_id": "3f1c9a2e-7b4d-4e8a-9c31-5d2e8f6a0b17",
        "suite": "live",
        "retriever": "search",
        "repeat": 1,
        "item_id": "SIM-A:S-19",
        "part": 0,
        "expected": {"expected_id": "FQ-019", "acceptable_ids": [], "kind": "live", "context_id": null},
        "actual": {
          "outcome": "correct",
          "abstained": false,
          "block_id": "FQ-019",
          "confidence": 0.88,
          "deterministic": false,
          "rule_id": null,
          "guard_swapped": true,
          "picked_block_id": "FQ-019-P1",
          "low_retrieval_support": false,
          "top_block_id": "FQ-019",
          "top_score": 0.9,
          "candidates": [{"block_id": "FQ-019", "score": 0.9}, {"block_id": "FQ-019-P1", "score": 0.89}],
          "missing_part": false,
          "detected": true,
          "published_parts": 2,
          "error_class": null
        },
        "ok": true,
        "ok_strict": true,
        "timings": {"split_ms": 420, "embed_ms": 35, "search_ms": 98, "pick_ms": 610, "total_ms": 1180}
      },
      {
        "run_id": "3f1c9a2e-7b4d-4e8a-9c31-5d2e8f6a0b17",
        "suite": "grading",
        "retriever": null,
        "repeat": 1,
        "item_id": "PA-006",
        "part": null,
        "expected": {
          "category": "wrong_figure",
          "wrong_figure_key_point_id": "FQ-003-KP1",
          "points": [
            {"key_point_id": "FQ-003-KP1", "verdict": "incorrect"},
            {"key_point_id": "FQ-003-KP2", "verdict": "covered"},
            {"key_point_id": "FQ-003-KP3", "verdict": "covered"},
            {"key_point_id": "FQ-003-KP4", "verdict": "covered"}
          ]
        },
        "actual": {
          "error_class": null,
          "points": [
            {"key_point_id": "FQ-003-KP1", "verdict": "incorrect", "figure_result": "mismatch"},
            {"key_point_id": "FQ-003-KP2", "verdict": "covered", "figure_result": "none"},
            {"key_point_id": "FQ-003-KP3", "verdict": "covered", "figure_result": "none"},
            {"key_point_id": "FQ-003-KP4", "verdict": "covered", "figure_result": "none"}
          ]
        },
        "ok": true,
        "ok_strict": null,
        "timings": {"total_ms": 4}
      }
    ]
  }
}
```

```json eval.error
{"detail": "eval_busy"}
```

---

## 8. Configuration (env vars — set on App Service by the squad's Terraform)

| Variable | Default / example | Notes |
|---|---|---|
| `AZURE_TENANT_ID` | — | Managed identity uses the system-assigned identity (no `AZURE_CLIENT_ID`) |
| `FOUNDRY_ACCOUNT_ENDPOINT` | `https://<resource>.cognitiveservices.azure.com/` | DI, Speech |
| `AZURE_OPENAI_ENDPOINT` | `https://<resource>.openai.azure.com/openai/v1/` | Models, realtime, gpt-live |
| `FOUNDRY_PROJECT_ENDPOINT` | `https://<resource>.services.ai.azure.com/api/projects/<project>` | Evaluation/tracing |
| `CHAT_DEPLOYMENT` | `gpt-5.6-luna` | Picker, splitter, grader, coach, key points |
| `EMBEDDING_DEPLOYMENT` / `EMBEDDING_DIMENSIONS` | `text-embedding-3-small` / `1536` | |
| `VOICE_DEPLOYMENT` | from `voice_model` | Realtime voice (verify name at build time) |
| `VOICE_TOKEN_SCOPE` | `https://cognitiveservices.azure.com/.default` | Bearer-token scope for voice upstream calls (`https://ai.azure.com/.default` also verified on Azure) |
| `TRANSCRIBE_DEPLOYMENT` | from `transcribe_model` | REST transcription for `POST /api/practice/transcribe` (`gpt-transcribe`) |
| `REALTIME_TRANSCRIBE_DEPLOYMENT` | from `realtime_transcribe_model` | Realtime-only transcription for live mode (M6) |
| `REALTIME_TRANSCRIBE_DEPLOYMENT_ALT` | from `realtime_transcribe_alt_model` or empty | Comparison realtime transcription deployment (#78); not read by the app yet |
| `GPT_LIVE_DEPLOYMENT` | `gpt-live-1` or empty | Set only when `enable_gpt_live = true` |
| `VOICE_PROVIDER` | `realtime` | `realtime` \| `gpt-live` |
| `REHEARSAL_MAX_SESSION_S` | `1800` | Rehearsal session cap in seconds (30 minutes) |
| `REHEARSAL_RESUME_GRACE_S` | `60` | Owner-only resume grace after a dropped browser socket |
| `ATTEMPT_RETENTION_DAYS` | `30` | Days to keep practice attempts, rehearsal sessions/turns and (M6, D9) live sessions with their events — partial transcripts included (D8) — and selection audit (§6); with #53 (an M6 prerequisite) also `match_log` rows except `eval` (reason: §6 **Retention**); a whole number ≥ 1, else startup fails; 30 is the demo default, production retention is set by the customer's IR/Legal |
| `LIVE_QUESTION_END_SILENCE_MS` | `700` | Silence that, with interrogative cues, closes an analyst question (§3.7); script time, so a ×N replay waits window / N (Lead, #85 Q9) |
| `LIVE_PARTIAL_MIN_INTERVAL_MS` | `250` | At most one `transcript.partial` per segment per interval; the same events are emitted and stored (D8) |
| `LIVE_MAX_SESSION_S` | `7200` | Live session cap in seconds; then `ended` and close 1000 |
| `LIVE_MAX_VIEWERS` | `10` | `/ws/live/{id}` sockets per session across both streams (D10); the audio socket is not counted; over a cap closes 1013 `rate_limited` (§7) |
| `LIVE_IR_RESERVED_VIEWERS` | `2` | Of `LIVE_MAX_VIEWERS`, slots only `role=ir` (IR/Admin) sockets may use (Rob, B2); must be below `LIVE_MAX_VIEWERS`, else startup fails |
| `LIVE_MAX_SOCKETS_PER_USER` | `3` | `/ws/live/{id}` sockets one user (OID) may hold per session, both streams (Rob, B2); one more closes 1013 `rate_limited` |
| `LIVE_SELECT_MAX_PER_S` | `5` | `POST /api/live/sessions/{id}/select` requests per second per user (OID) per session, burst twice that; over it is 429 `rate_limited` (§7; Rob, S3) |
| `LIVE_VIEWERS_COALESCE_MS` | `1000` | At most one `viewers.updated` per window per session; changes within it are merged and only the merged event is stored (§7) |
| `LIVE_MIC_COMMIT_SILENCE_MS` | `700` | Microphone mode: the app commits the transcription audio buffer at each pause of at least this long (`turn_detection: null`, no server VAD; Rob, S4) |
| `LIVE_MIC_FORCE_COMMIT_MS` | `3000` | Microphone mode: forced commit when this long passes without one (Rob, S4) |
| `LIVE_SPECULATIVE_PART0` | `false` | Live mode (M6 option D, Rob): `true` = while the chat model splitter runs, part 0 is answered on guesses of its text (§3.4); a guess's answer is used only if the split's part 0 has the same words, otherwise part 0 is answered on its own text as before. Off by default since the M6 Azure re-run 2: J + D missed the old single wait-inclusive 2500 ms gate (search p95 3054 ms on, 3457 ms off) and D on added one confident wrong answer (E-116); see [`retrieval-m6-spec-off.md`](.squad/decisions/inbox/retrieval-m6-spec-off.md) |
| `WS_MAX_FRAME_BYTES` | `1048576` | Shared WebSocket guard (S1), every app socket: per-frame cap, close 1009 `too_big`; endpoint caps below only lower it |
| `WS_MAX_FRAMES_PER_S` / `WS_FRAME_BURST` | `50` / `100` | Guard frame-rate token bucket (rate / burst); over it closes 1013 `rate_limited` |
| `WS_MAX_BYTES_PER_S` | `524288` | Guard byte-rate token bucket; over it closes 1013 `rate_limited` |
| `WS_HEARTBEAT_S` | `20` | Guard heartbeat interval in seconds (`0` = off); live sockets send the enveloped `heartbeat` (§7) |
| `WS_ALLOWED_ORIGINS` | `""` | Extra allowed `Origin`s, comma-separated; the app's own host (`WEBSITE_HOSTNAME` / request `Host`) is always allowed; a missing Origin closes 1008. Non-positive caps or a negative heartbeat fail startup |
| `LIVE_WS_MAX_FRAME_BYTES` / `LIVE_WS_MAX_FRAMES_PER_S` | `4096` / `10` | Per-endpoint caps on `/ws/live/{id}` passed to the guard (`max_frame_bytes` / `max_frames_per_s`; 1009 / 1013); they can only lower the `WS_*` values; burst = `WS_FRAME_BURST` × rate / `WS_MAX_FRAMES_PER_S` (20) |
| `LIVE_AUDIO_MAX_FRAME_BYTES` / `LIVE_AUDIO_MAX_FRAMES_PER_S` | `65536` / `50` | Per-endpoint caps on `/ws/live/{id}/audio` passed to the guard (1009 / 1013); they can only lower the `WS_*` values (burst 100); `WS_MAX_BYTES_PER_S` still applies |
| `LOW_RETRIEVAL_FLOOR_SEARCH` / `LOW_RETRIEVAL_FLOOR_PGVECTOR` | `0.50` / `0.60` | D3 indicator floors for `low_retrieval_support` (S7 #76). Search 0.50 = semantic reranker 2.0 ("somewhat relevant" in Learn's scoring table); the pgvector floor is **kept after the #76 R2 Azure eval; re-derived from labelled data in M7**. Never changes confidence or abstain |
| `EVAL_MAX_CHAT_PER_MIN` | `40` | M7 (D2): chat calls per minute an eval run may make, retrieval and grading suites only (paced outside the timed region); the live suite is never paced |
| `EVAL_RUN_TIMEOUT_S` | `14400` | M7 (D2): a run still going after this many seconds becomes `interrupted` |
| `EVAL_DEFAULT_REPEATS` | `1` | M7 (D2): `repeats` when `POST /api/eval/run` omits it (1–10) |
| `SPEECH_DIARIZATION_ENABLED` / `SPEECH_RESOURCE_ID` | `false` / resource ID | Optional diarization (§3.11) |
| `SEARCH_ENDPOINT` / `SEARCH_INDEX` / `SEARCH_SYNONYM_MAP` | — / `podium-collateral` / `podium-synonyms` | |
| `PGHOST` / `PGDATABASE` / `PGUSER` / `PGPORT` / `PGSSLMODE` | `<server>.postgres.database.azure.com` / `podium` / app name / `5432` / `require` | Entra token as password (scope `https://ossrdbms-aad.database.windows.net/.default`), refreshed per new connection |
| `RETRIEVER` | `search` | `search` \| `pgvector` |
| `MATCH_CONFIDENCE_THRESHOLD` / `CANDIDATE_TOP_K` | `0.70` / `5` | |
| `PICK_REASONING_EFFORT` | `""` | `reasoning_effort` sent on the candidate **pick** call only (M6, Rob); the splitter, grader, coach and key-point calls never send it. `low` \| `medium` \| `high` \| empty; empty or unset in the app sends nothing (deployment default), and Terraform and `.env.example` set it empty. **`low` is suspended** (Rob): in the 7-run cause check on the real ask path, E-114 (expected abstain) got 4/7 confident wrong answers with `low` (FQ-013 at 0.86 / 0.93 / 0.93, FQ-R01 at 0.97) and abstained 7/7 unset; every wrong `low` pick used 0 reasoning tokens. `low` comes back only by Rob's decision. E-101 (the Azure re-run misses that first triggered the check) was correct 7/7 both ways, so those misses are not proven to come from `low` (picker variation). The single-run M6 A/B had `low` at 0 wrong and pick p50/p95 ~135 ms faster. `none` and `minimal` fail startup: in the M6 A/B `none` gave 4 confident wrong picks |
| `TOPIC_CARRY_PART0` | `true` | **Approved by Rob** (E-116, Rob option A; exception to #76 R2b). `true` = the first part of a multi-part question that names no topic of its own is **searched** with the topic words of the preamble the splitter dropped (text before the part, generic call words excluded): "On medical cost, was the 88.9 in line with plan?" split as "was the 88.9 in line with plan" is searched as "medical: was the 88.9 in line with plan". Search only: the part `text`, the picker question (no carried context for the first part), guards and IR rules are unchanged, except that guard 1 (child over parent) does not swap to a parent that only the carry brought into the candidates: it then searches the bare part once and swaps only if the parent is among its candidates (Azure re-run 3, SIM-A S-19 part 0 FQ-019-P1 → FQ-019 in 16/16; Rob option 1); a first part with its own topic word and a single-part question are never carried. Evidence (Azure, pgvector, live splitter): bare part 0 candidates FQ-005-P2 .930, FQ-011, FQ-001-P1, FQ-016, FQ-013 (no FQ-003; re-run 2 run 7 confident wrong FQ-005-P2 at 0.72); carried, FQ-003 .984 first. `false` = R2b (the first part is never carried). Option B (the splitter keeps the topic phrase) is a follow-up for Rai |
| `COACHING_FIGURE_POLICY` | `approved_only` | AI coaching tips: `approved_only` drops tips stating a figure the block does not approve; `drop_all` drops every tip that states a figure (§3.5) |
| `COLLATERAL_PDF` / `INGEST_ON_STARTUP` / `PAGE_IMAGE_DPI` | `data/focus_questions.pdf` / `false` / `110` | |
| `AUTH_MODE` / `MOCK_ROLE` | `easyauth` / — | `mock` only with `MOCK_AZURE=true` |
| `MOCK_AZURE` | `false` (App Service), `true` (`.env.example`) | |
| `APPLICATIONINSIGHTS_CONNECTION_STRING` / `OTEL_SERVICE_NAME` | — / `podium` | |
| `CSP_REPORT_ONLY` | `false` | `true` sends the Content-Security-Policy as `Content-Security-Policy-Report-Only` (violations appear only in the browser console; no `report-uri`/`report-to`, nothing blocked) for smoke tests |
| `WEBSITE_HOSTNAME` | set by App Service | Host for the CSP `connect-src wss://<host>`; unset locally, where the validated request Host is used |
| `SCM_DO_BUILD_DURING_DEPLOYMENT` / `PIP_INDEX_URL` | `true` / `<approved-python-index-url>` | Build-time install from the approved index |

Provide `.env.example` for local mock mode. Never commit `.env`.

---

## 9. Infrastructure (Terraform — the squad writes it)

`infra/` starts empty. The **Infra** member writes it to the requirements below; the **Security reviewer**
reviews the plan; the **Infra member** runs `plan` and `apply` under guardrail 12 (the human approves each
`apply`; only the human runs `destroy`). The app and the hands-on lab depend on the exact
variable and output names listed here, so keep them.

### 9.1 Providers and conventions

- Terraform ≥ 1.9. `hashicorp/azurerm` at a current release that includes `azurerm_cognitive_account_project`
  (check the registry for the latest stable major before pinning); `Azure/azapi` only for settings azurerm
  cannot express; `hashicorp/random` for a name suffix. Providers come from the registry/mirror your org allows.
- **State:** target is the `azurerm` backend on the guardrail 8 state-only storage account (`bootstrap/state/`,
  `use_azuread_auth = true`, blob lease locking), reached from the self-hosted runner. Migrate with
  `terraform init -migrate-state` from a verified backup, then confirm a no-change plan; keep the backup until
  two clean plans. Until then: **local state** (`.gitignore` covers state, `.terraform/`, `*.tfvars`), a backup
  before every apply, one Terraform process at a time, never `-lock=false`. Not used: the `pg` backend (the
  server stops nightly, mixes state with app data, still needs the VNet) and HCP Terraform (state leaves the
  tenant). No storage account for state or anything else is ever created in `infra/`.
- Files: `providers.tf`, `variables.tf`, `main.tf`, `network.tf`, `ai.tf`, `search.tf`, `postgres.tf`, `app.tf`,
  `rbac.tf`, `monitoring.tf`, `outputs.tf`, `terraform.tfvars.example`, `README.md`.
- Names: `<name_prefix>-<environment>-<suffix>` (lowercase; respect each service's length rules); default
  `name_prefix = "podium"`. Every resource gets `tags`.

### 9.2 Resources and required posture

| Resource | Requirements |
|---|---|
| Resource group | One per deployment |
| **Foundry resource** | `azurerm_cognitive_account`: kind `AIServices`, SKU `S0`, `project_management_enabled = true`, `custom_subdomain_name`, system-assigned identity, `public_network_access_enabled = false`, `local_auth_enabled = false`, network ACL default `Deny` |
| **Foundry project** | `azurerm_cognitive_account_project` under the Foundry resource (display name "Podium earnings Q&A"). **No hub**, no azurerm Foundry hub/project resources, no `Microsoft.MachineLearningServices/*` |
| Model deployments | `azurerm_cognitive_deployment` on the Foundry resource, created **sequentially** (`depends_on` chain — the service rejects concurrent deployment writes): chat `gpt-5.6-luna` (`2026-07-09`); embeddings `text-embedding-3-small` (`1`); realtime voice (`voice_model`; verify current gpt-realtime name/version at build time); REST transcription (`transcribe_model`, `gpt-transcribe` `2026-07-28`: it must support `/audio/transcriptions`; `gpt-realtime-whisper` does not); realtime-only transcription for live mode (`realtime_transcribe_model`, default `gpt-realtime-whisper` `2026-05-06`); optional comparison realtime transcription (`realtime_transcribe_alt_model`, for example `gpt-live-transcribe` `2026-07-28`; default `null` = not deployed until #78 is decided); optional `gpt-live-1` (`2026-09-10`) when `enable_gpt_live = true`. Name, version, SKU (default `GlobalStandard`) and capacity are variables |
| Azure AI Search | Basic or Standard (`search_sku`), semantic ranker enabled, `public_network_access_enabled = false`, `local_authentication_enabled = false` (Entra only), system-assigned identity. No indexers, no shared private links needed (the app pushes documents and vectors) |
| PostgreSQL Flexible Server | `postgres_version` (default `16`), `postgres_sku`; **Entra-only auth** (`active_directory_auth_enabled = true`, `password_auth_enabled = false`); `public_network_access_enabled = false` + private endpoint (`postgresqlServer`); server parameter `azure.extensions` allow-list includes `VECTOR`; database `podium`; the **app's system-assigned identity is an Entra administrator** (`principal_type = ServicePrincipal`, name = app name) so the app creates its own schema |
| App Service | Linux plan (`app_service_sku`, default `B1`), Python `python_version` (3.12), startup `uvicorn app.main:app --host 0.0.0.0 --port 8000 --ws-max-size 1048576 --ws-per-message-deflate false` (1 MiB WebSocket message cap = `WS_MAX_FRAME_BYTES`, no compression), HTTPS only, **WebSockets on**, always-on **off** (B1; see decisions inbox `infra-b1-governance`), FTP/basic-auth publishing off, **system-assigned identity**, regional VNet integration, `vnet_route_all_enabled = var.route_all_outbound_through_vnet`, **Easy Auth** (auth v2) with Entra ID using `entra_auth_client_id` (require authentication, redirect to login; no client secret in Terraform — see 9.6), optional inbound IP allow-list from `allowed_ip_cidrs`, all §8 env vars set |
| Key Vault (`enable_key_vault`) | RBAC authorization, purge protection, 7-day soft-delete, public access disabled, private endpoint. Off by default (the design is keyless) |
| Network | VNet (`vnet_address_space`) with `snet-app` (delegated to `Microsoft.Web/serverFarms`) and `snet-private-endpoints` (`subnet_cidrs`), NSGs; or bring your own via `existing_vnet_id` |
| Private endpoints | Foundry resource (`account`), Search (`searchService`), PostgreSQL (`postgresqlServer`), Key Vault (`vault`, when enabled) |
| Private DNS zones | `privatelink.cognitiveservices.azure.com`, `privatelink.openai.azure.com`, `privatelink.services.ai.azure.com` (all three on the Foundry endpoint), `privatelink.search.windows.net`, `privatelink.postgres.database.azure.com`, `privatelink.vaultcore.azure.net` — created and linked unless `create_private_dns_zones = false`, then use `existing_private_dns_zone_ids` |
| Monitoring | Log Analytics workspace + workspace-based Application Insights |
| Optional diarization | `enable_speech_diarization` sets `SPEECH_DIARIZATION_ENABLED` and `SPEECH_RESOURCE_ID` (Speech runs on the same Foundry resource) |

**Zero storage accounts in `infra/`. Zero hub resources. No relay or messaging service** — real time is native
WebSockets on App Service.

**RBAC (app system-assigned identity):** Foundry resource → `Cognitive Services OpenAI User` (models,
realtime, transcription, gpt-live), `Cognitive Services User` (Document Intelligence, Speech), `Foundry User`
(project; may appear as the older name `Azure AI User` — use the role definition ID if the new name has not
reached your tenant); Search → `Search Index Data Contributor`, `Search Service Contributor` (index and synonym
map management); PostgreSQL → Entra administrator (above); Key Vault → `Key Vault Secrets User` (when
enabled). **Deployer:** `Foundry User` on the project; `Key Vault Administrator` when Key Vault is enabled.

### 9.3 Variables (keep these names)

| Variable | Default | Notes |
|---|---|---|
| `subscription_id` | — | |
| `location` | `eastus2` | Must offer every selected model (preflight checks) |
| `name_prefix` | `podium` | |
| `environment` | `demo` | |
| `tags` | `{}` | Add tags your policy requires |
| `vnet_address_space` | `["10.40.0.0/16"]` | |
| `subnet_cidrs` | `{ app = "10.40.0.0/24", private_endpoints = "10.40.1.0/24" }` | |
| `existing_vnet_id` | `null` | Bring your own VNet (subnets named as above) |
| `create_private_dns_zones` | `true` | |
| `existing_private_dns_zone_ids` | `{}` | Keys: `cognitiveservices`, `openai`, `services_ai`, `search`, `postgres`, `vault` |
| `route_all_outbound_through_vnet` | `true` | Requires an egress path from `snet-app` for Entra sign-in metadata and the approved Python index (see 9.6) |
| `allowed_ip_cidrs` | `[]` | Optional inbound allow-list in addition to Entra sign-in |
| `entra_auth_client_id` | — | App registration with app roles Executive, IR, Admin |
| `app_service_sku` | `B1` | B1 has no always-on; governance resets the plan nightly |
| `python_version` | `3.12` | |
| `search_sku` | `basic` | `basic` or `standard` |
| `postgres_sku` | `GP_Standard_D2ds_v5` | General Purpose. Burstable SKUs (`B_Standard_B2s`, `B_Standard_B1ms`) were unavailable in westus3 (`SkuNotAvailable`); use one only where available |
| `postgres_version` | `16` | |
| `enable_key_vault` | `false` | |
| `chat_model` | `{ name = "gpt-5.6-luna", version = "2026-07-09", sku = "GlobalStandard", capacity = 50 }` | |
| `embedding_model` | `{ name = "text-embedding-3-small", version = "1", sku = "GlobalStandard", capacity = 50, dimensions = 1536 }` | |
| `voice_model` | `{ name = "<verify gpt-realtime name>", version = "<verify>", sku = "GlobalStandard", capacity = 1 }` | Verify at build time |
| `transcribe_model` | `{ name = "<verify transcription model>", version = "<verify>", sku = "GlobalStandard", capacity = 10 }` | REST (Audio API) model, for example `gpt-transcribe` `2026-07-28`; verify at build time. GlobalStandard quota for `gpt-transcribe` is 10 (so capacity 1 rate-limits and 50 fails with `InsufficientQuota`) |
| `realtime_transcribe_model` | `{ name = "gpt-realtime-whisper", version = "2026-05-06", sku = "GlobalStandard", capacity = 1 }` | Realtime-only transcription for live mode (M6); not usable for the REST endpoint |
| `realtime_transcribe_alt_model` | `null` | Optional comparison realtime transcription (#78), for example `{ name = "gpt-live-transcribe", version = "2026-07-28", sku = "GlobalStandard", capacity = 1 }`; `null` = not deployed (default until #78 is decided, #126) |
| `enable_gpt_live` | `false` | Deploys `gpt-live-1` (`2026-09-10`) |
| `enable_speech_diarization` | `false` | |

### 9.4 Outputs (keep these names — the lab uses them)

`resource_group`, `app_name`, `app_url`, `foundry_account`, `foundry_project`, `foundry_project_endpoint`,
`search_service`, `postgres_fqdn`, `private_endpoint_ips` (map: `foundry`, `search`, `postgres`, and `keyvault`
when enabled), `storage_accounts_created` (always `0`), `deploy_command`. Added (#78):
`realtime_transcribe_alt_deployment`.

### 9.5 Definition of done for `infra/`

1. `terraform fmt -check` and `terraform validate` pass.
2. Static checks pass (also in `scripts/preflight.sh` and CI) — no hits for:
   - storage: `grep -RIiE --include="*.tf" "azurerm_storage_account|Microsoft.Storage/storageAccounts" infra/`
   - hubs: `grep -RIiE --include="*.tf" "azurerm_ai_foundry|machine_learning_workspace|MachineLearningServices" infra/`
   - relay: `grep -RIiE --include="*.tf" "signalr|web_pubsub" infra/`
3. Every data-plane service has public access disabled and key/local auth disabled.
4. `infra/README.md` covers deploy, outputs, bring-your-own VNet/DNS, remote-state options, egress (9.6),
   policy notes and destroy (Key Vault purge protection keeps the name for 7 days when enabled).
5. `scripts/package-app.sh` zips `app/`, `data/`, `requirements.txt` and runs Entra-authenticated
   `az webapp deploy --type zip` using the Terraform outputs (no storage account, no publishing credentials).
   The Infra member runs it after each merged app milestone (the human may run it too).
6. `terraform plan` shows no policy denials; any change to names, SKUs or network posture has a decision entry
   and human approval before `apply`.

### 9.6 Notes the Infra member must handle

- **Egress with route-all:** new subnets may not have default outbound internet access. With
  `route_all_outbound_through_vnet = true`, Easy Auth (Entra metadata) and build-time `pip install` from the
  approved index need an egress path (landing-zone firewall or NAT gateway). Detect this in the plan review,
  record a decision, and ask the human before adding any resource (e.g. a NAT gateway) not listed here; for a
  quick demo the human may set the variable to `false` (private endpoint traffic still flows through the VNet).
- **Easy Auth without secrets:** prefer an ID-token sign-in flow or a federated credential if supported; if a
  client secret is unavoidable, it lives in Key Vault (`enable_key_vault = true`) via a Key Vault reference and is
  created by the human, never in tfvars or state.
- **Seeding runs inside the VNet.** Data planes are private, so ingestion and seeding run in the app: Admin
  page buttons (`/api/admin/ingest`, `/api/admin/seed`) or SSH/Kudu on App Service
  (`python -m app.ingest && python -m app.seed`). Never open public access to seed.

---

## 10. Milestones and acceptance criteria

One PR per milestone, branch `squad/m<N>-<slug>`. **M2 runs in parallel with M0/M1.**

| # | Milestone | Done when |
|---|---|---|
| M0 | Scaffold + mock mode | Layout (§4); config; all adapters as Protocols with mocks; `MOCK_AZURE=true` app starts; `/healthz`; mock auth with role switcher; `pytest` + `ruff` pass; `scripts/run-local.sh`; `Dockerfile`; `requirements.txt` exact pins; no `package.json`/`node_modules`/CDN scripts |
| M1 | Collateral ingestion + viewer | Mock DI from `collateral_layout.json`; chunker reproduces `focus_questions.json` (blocks, children, pages, internal notes, placemats); internal text detected by style and by marker fallback, redacted from index/prompts; page images (full + redacted) rendered with pypdfium2; viewer with highlight overlay; Executive role cannot see internal text (API test + image test) |
| M2 | Infrastructure (Terraform) | `infra/` meets every requirement in §9; `fmt`/`validate` clean; static checks pass (no storage, no hub, no relay service); `infra/README.md` and `scripts/package-app.sh` written; **Security reviewer approves** the PR and the plan; Infra member runs `plan` + `apply` successfully (human approves the apply); `terraform output` posted in the PR |
| M3 | Azure adapters + seed + Ask mode | DI, embeddings, chat picker/splitter, Search (index + synonym map + semantic config), PostgreSQL (Entra token auth, pgvector) adapters; ingest + seed idempotent from inside the VNet; `/readyz`; `/api/diag/network` shows private IPs; Ask UI with page highlight; exact, synonym, redirect, abstain and multi-part behaviours work on Azure |
| M4 | Flash cards + answer grading | Card selection; voice (transcribe) and text answers; key points from ingestion; grader + deterministic figure check + false-incorrect guard; scorecard with page links and labelled AI coaching; grading targets in `data/README.md` met on Azure |
| M5 | Rehearsal voice simulation | `VoiceSession` Protocol; `realtime` adapter (default) and `gpt-live` adapter (when deployed); server audio proxy (keyless); personas; `doc_search` + `grade_answer` tools; figures panel from PostgreSQL; fake voice coach in mock mode |
| M6 | Live call assist | Prerequisite: #53 (`match_log` retention). Scripted + microphone input; transcription with `turn_detection: null` and app-side silence commits (≥ 700 ms pause, forced after 3 s; Rob, S4) + reconnect, session renewal before the 60-minute expiry (#79); optional diarization; segmentation (question end, multi-part, nested follow-ups, crosstalk); IR console (confirm/override/clear/offline); executive iPad view over WebSocket; reminder cards; discussion tracker; selection audit; latency per stage; behaviours in `data/README.md` pass on the scripted sessions |
| M7 | Evaluation + A/B retriever | `/api/eval/run`, CLI, admin dashboard (SVG charts); retrieval, grading and live suites; `search` vs `pgvector` comparison; results stored; Foundry project tracing/evaluation where useful; targets met |
| M8 | iPad polish + lab + README | iPad Safari polish (landscape, touch targets, reconnect banners); `HANDS_ON_LAB.md` walked step by step against the deployed app and fixed; `scripts/run-eval.sh`; README updated |

Each PR includes: summary, screenshots/GIF of UI changes, test results, eval results (M3+), security notes,
and an updated decisions log.

---

## 11. Suggested team and models

| Role | Focus | Model (GitHub Copilot CLI) |
|---|---|---|
| Lead / Architect | Plan, contracts, reviews, decisions, cross-cutting design | Claude Opus 5.5 |
| Backend | FastAPI, ingestion, retrieval core, grading, Azure adapters, **voice/realtime adapters and audio proxy** | Claude Sonnet 5.5 |
| Frontend | iPad-first vanilla JS UI, viewer overlay, AudioWorklet capture, live views | Claude Sonnet 5.5 |
| Infra | Authors and deploys all Terraform (§9) under guardrail 12; `infra/README.md`, `package-app.sh`, app deploys; keeps preflight in sync | Claude Sonnet 5.5 |
| Tester / Eval | pytest, evaluation harness, latency checks, labelled-data analysis | GPT-5.3-Codex (cross-family second opinion) |
| Security reviewer | Guardrails 1–12; reviews every infra PR, every plan before `apply`, and every change touching auth, redaction or audio | Claude Opus 5.5 |
| Scribe | Logs, decisions, PR summaries | Claude Haiku 5.5 |

Alternative for hard debugging: **GPT-6.2 Sol**. Keep the team small (5–7). Do not use preview/evaluation
models for this work. `squad-config/config.example.json` mirrors this table.

---

## 12. MCP servers for the squad (developer tooling)

MCP servers give squad members current documentation and visibility of the demo environment. They are
**developer tooling only**: the Podium app never calls an MCP server, and nothing here changes guardrails 10–12.
The shared configuration is committed at **`.github/mcp.json`**; Copilot CLI loads it when started inside the repo.

### 12.1 Servers

| Server (name in `.github/mcp.json`) | Used by | Use it for | Runs as | npm? |
|---|---|---|---|---|
| GitHub (built in) | All | Issues, PRs, branches, reviews for M0–M8 | Built into Copilot CLI; nothing to configure | No |
| `mslearn` — Microsoft Learn | All, especially Lead, Backend, Infra | Current docs and code samples: Foundry resource + project (never hubs), AI Search (semantic, synonym maps), Document Intelligence, realtime/transcription models, App Service, private endpoints, PostgreSQL Entra auth | Remote HTTP (`https://learn.microsoft.com/api/mcp`) | No |
| `azure-mcp` — Azure MCP Server | Lead, Backend, Infra, Tester | Inspecting and troubleshooting the deployed demo: resource groups, private endpoints, AI Search indexes, PostgreSQL, Key Vault, App Service, Foundry deployments, logs (changes go through Terraform) | Local, `dotnet dnx Azure.Mcp server start` | No (.NET) |
| `terraform` — Terraform MCP Server | Infra, Security reviewer | Provider/resource docs and current versions for `azurerm`/`azapi` (Foundry `accounts/projects`, private endpoints, App Service, Search, PostgreSQL); module lookups | Local container `hashicorp/terraform-mcp-server` (or the pre-compiled binary) | No |
| `playwright` — Playwright MCP *(optional, not in `.github/mcp.json`)* | Tester, Frontend | Driving the web app at iPad viewports (1024×1366, 1366×1024) for the M8 lab walk-through | `npx @playwright/mcp@<approved-version>` | **Yes** — add only if approved on `<approved-npm-registry-url>`; otherwise use pytest + Python Playwright |

Not added on purpose: separate PostgreSQL/Redis/AI Search MCP servers (Azure MCP covers them) and
third-party documentation servers (Microsoft Learn + the Terraform registry cover this stack).

### 12.2 Rules for agents
1. **Docs before code.** Before using an Azure SDK call, realtime event name, Terraform resource or API version,
   check it with `mslearn` (Azure) or `terraform` (providers). Record the source URL in the PR description.
2. **Azure MCP is for inspection and troubleshooting.** It uses the developer's `az login` and can change
   resources, so: point it only at the demo subscription; use it to read state, configuration, metrics and logs;
   make infrastructure changes through Terraform (guardrail 12), never through MCP tools; never use it to delete
   anything. (For an inspection-only server, add `--read-only` to its arguments in `.github/mcp.json`.)
3. **No secrets in MCP config.** `.github/mcp.json` contains no tokens. The Terraform MCP server runs against the
   public registry only; do not add an HCP Terraform/Terraform Enterprise token.
4. **Synthetic data only.** Never paste real collateral, credentials or customer data into an MCP tool call.
5. If an MCP server is unavailable (policy, network, not installed), continue without it, say so in the PR, and
   verify against Microsoft Learn or the Terraform registry in the browser instead.

### 12.3 Setup (human, once per machine)
Prerequisites: .NET 10 SDK (for `dotnet dnx`) and Docker (or the Terraform MCP binary), from your software catalog.
```bash
az login                                   # demo subscription only; Azure MCP uses this sign-in
docker pull hashicorp/terraform-mcp-server # or mirror it into <approved-container-registry> and update .github/mcp.json
cd podium-earnings-qa && copilot           # confirm folder trust when asked: project MCP servers load only in trusted folders
```
**Start the squad with the destructive commands blocked** (deny rules win over every allow rule, including
`--yolo`; PowerShell shown, use `\` line continuation in bash):
```powershell
az account set --subscription "<demo-subscription-id>"
copilot --agent squad `
  --deny-tool='shell(terraform destroy)' --deny-tool='shell(az group delete)'
```
Approve `terraform apply` and other Azure-changing commands at the prompt. To let `apply` run without a prompt,
add `--allow-tool='shell(terraform:*)'` (the deny rules still apply). Test the deny rules once by asking an agent
to run `terraform destroy -help`: it must be refused.
In the session, run `/mcp list` (all servers and status) and `/mcp show azure-mcp` (tools). From a terminal,
`copilot mcp list` shows servers from user, workspace and plugin sources. In prompt mode (`copilot -p`),
project servers load only if the folder is already trusted.

**Pin versions once approved:** replace `Azure.Mcp` with `Azure.Mcp@<approved-azure-mcp-version>` and the image
with `<approved-container-registry>/hashicorp/terraform-mcp-server:<approved-tag>` in `.github/mcp.json`.

**Org policy:** if your organization sets an MCP registry and allowlist, only allowed servers run. If a server does
not start, check the policy before troubleshooting anything else.

**Optional Playwright (only if approved):**
```bash
copilot mcp add playwright -- npx @playwright/mcp@<approved-playwright-mcp-version>
```
This adds it to your user configuration (`~/.copilot/mcp-config.json`), not to the repo.

**Coding-agent fallback:** `.github/mcp.json` is read by Copilot CLI. If you use the GitHub Copilot coding agent
instead, configure `mslearn` (and optionally `terraform`) in the repository's Copilot coding agent MCP settings;
do not give the coding agent Azure credentials.

---

## 13. Working agreements

- Small PRs, one milestone each; tests first for the retrieval core (rules, split, aggregation, threshold/abstain,
  JSON-schema parsing), redaction, figure normalisation and the grader guard.
- Every external call has a timeout, a retry with jitter (max 2) and an OpenTelemetry span; WebSockets and
  transcription reconnect with backoff.
- Log questions and results to `match_log`; never log tokens, credentials, audio or internal text.
- Prefer boring, well-documented SDK calls; verify current SDK signatures and realtime event names before use.
- If blocked by Azure access or a policy denial, continue in mock mode and record the blocker in `.squad/decisions.md`.
- Before any Azure-changing command, run `az account show` and confirm the demo subscription (guardrail 12).
- Keep `HANDS_ON_LAB.md` accurate whenever behaviour changes.
- Verify SDK signatures, API versions and Terraform resources with the MCP servers in §12 before coding.

---

## 14. From demo to production (notes, not in scope)

| Area | Demo | Production direction |
|---|---|---|
| Hosting | App Service Linux, single instance | Azure Container Apps or AKS using the `Dockerfile` (images from the approved registry) |
| Real-time fan-out | Native WebSockets, in-memory session state | Azure Managed Redis pub/sub across instances; sticky sessions for audio sockets |
| Document storage | PDF and page images in PostgreSQL `bytea` | Azure Blob Storage with a private endpoint, if the target environment's policy allows it |
| Edge | App Service with Entra sign-in | Azure Front Door + WAF per the target's mobile/iPad access model (managed devices, Conditional Access) |
| Live socket limits | Per-session caps (`LIVE_MAX_VIEWERS`, `LIVE_MAX_SOCKETS_PER_USER`); cap refusals rely on client backoff and the 1 s `RECONNECT_MIN_S` hold-off (Q4); one audio socket per session, a second gets 1008 (Q3) | Connection quotas and rate limits at the edge (Front Door/WAF) per tenant; audio socket handover between IR users |
| Live access | Any IR/Admin controls; any Executive with the session link views (D10) | Per-session Executive allow-list; invitation by IR |
| Content lifecycle | One synthetic PDF | IR authoring workflow, versioned approvals, change control, disclosure sign-off |
| Resilience | Single region | Zone redundancy, backups, DR plan for PostgreSQL and Search |

Out of scope for the demo: multi-tenant auth, IR authoring UI, Teams integration, diarization tuning,
multi-instance scale-out, disaster recovery.
