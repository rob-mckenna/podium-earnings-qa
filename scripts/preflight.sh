#!/usr/bin/env bash
# Podium preflight — run before the first `terraform apply`, by the Infra member or a human (safe before the squad
# has written infra/ or app/).
#
#   usage: ./scripts/preflight.sh <subscription-id> [region]
#
# Checks: tooling and approved CLI versions, npm registry, npm-free app, Python pins, Azure sign-in, policy
# assignments, squad-written infra/ static checks (storage, hubs, relay service), resource providers, and
# model availability (read-only `az cognitiveservices model list`).
#
# The only Azure change it can make is registering missing resource providers. Set PREFLIGHT_READ_ONLY=1 to
# skip that.
#
# Optional environment overrides (defaults are the kit placeholders / defaults):
#   APPROVED_NPM_REGISTRY, APPROVED_COPILOT_CLI_VERSION, APPROVED_SQUAD_CLI_VERSION
#   CHAT_MODEL, EMBEDDING_MODEL, VOICE_MODEL, TRANSCRIBE_MODEL, REALTIME_TRANSCRIBE_MODEL, GPT_LIVE_MODEL,
#   REALTIME_TRANSCRIBE_ALT_MODEL
#
# On Windows, run it from a bash shell on Windows: Git Bash or MSYS2 (MINGW64/UCRT64), not WSL bash,
# so it uses the same az login, Terraform and Python.
set -euo pipefail
# Git Bash/MSYS2: no script-wide MSYS_NO_PATHCONV. If an az call ever passes a /subscriptions/... resource ID
# (--scope, --ids, az rest --url), prefix only that call: MSYS_NO_PATHCONV=1 az ...

# Resolve Python once. `command -v python3` can find the Windows Store stub, which runs nothing, so require a
# working `--version` and fall back to `python`.
PY=""
for c in python3 python; do
  cand="$(command -v "$c" 2>/dev/null || true)"
  if [ -n "$cand" ] && "$cand" --version >/dev/null 2>&1; then PY="$cand"; break; fi
done

SUB="${1:?subscription id required}"
REGION="${2:-eastus2}"
READ_ONLY="${PREFLIGHT_READ_ONLY:-0}"

APPROVED_NPM_REGISTRY="${APPROVED_NPM_REGISTRY:-<approved-npm-registry-url>}"
APPROVED_COPILOT_CLI_VERSION="${APPROVED_COPILOT_CLI_VERSION:-<approved-copilot-cli-version>}"
APPROVED_SQUAD_CLI_VERSION="${APPROVED_SQUAD_CLI_VERSION:-<approved-squad-cli-version>}"
CHAT_MODEL="${CHAT_MODEL:-gpt-5.6-luna}"
EMBEDDING_MODEL="${EMBEDDING_MODEL:-text-embedding-3-small}"
VOICE_MODEL="${VOICE_MODEL:-realtime}"          # substring match; set the exact name once verified
TRANSCRIBE_MODEL="${TRANSCRIBE_MODEL:-gpt-transcribe}"  # REST /audio/transcriptions model (not gpt-realtime-whisper)
REALTIME_TRANSCRIBE_MODEL="${REALTIME_TRANSCRIBE_MODEL:-gpt-realtime-whisper}"
GPT_LIVE_MODEL="${GPT_LIVE_MODEL:-gpt-live-1}"
REALTIME_TRANSCRIBE_ALT_MODEL="${REALTIME_TRANSCRIBE_ALT_MODEL:-gpt-live-transcribe}"

FAILS=0
fail() { echo "  FAIL: $*"; FAILS=$((FAILS + 1)); }
ok()   { echo "  ok: $*"; }
warn() { echo "  WARN: $*"; }

echo "== Tooling"
for t in az terraform git gh node npm copilot squad dotnet docker; do
  if command -v "$t" >/dev/null 2>&1; then printf "  %-10s ok\n" "$t"; else printf "  %-10s MISSING\n" "$t"; fi
done
if [ -n "$PY" ]; then ok "Python: $("$PY" --version 2>&1 | head -n1) ($PY)"
else fail "Python 3 not found (python3 or python on the PATH; package-app.sh needs it)"; fi

echo "== Approved developer tooling (npm is for developer CLIs only, never for the app)"
if command -v npm >/dev/null 2>&1; then
  REG="$(npm config get registry 2>/dev/null || echo unknown)"
  echo "  npm registry:      $REG"
  echo "  approved registry: $APPROVED_NPM_REGISTRY"
  case "$APPROVED_NPM_REGISTRY" in
    "<"*">") warn "approved registry not set (export APPROVED_NPM_REGISTRY to compare)";;
    *) if [ "${REG%/}" = "${APPROVED_NPM_REGISTRY%/}" ]; then ok "npm uses the approved registry"; else fail "npm registry is not the approved feed (see .npmrc.example)"; fi;;
  esac
  [ "$(npm config get ignore-scripts 2>/dev/null)" = "true" ] && ok "ignore-scripts=true" || warn "ignore-scripts is not true (see .npmrc.example)"
fi
check_version() { # name, command, approved
  local v
  if command -v "$2" >/dev/null 2>&1; then
    v="$("$2" --version 2>/dev/null | head -n1 || true)"
    echo "  $1 installed: ${v:-unknown}   approved: $3"
    case "$3" in
      "<"*">") warn "approved $1 version not set";;
      *) case "$v" in *"$3"*) ok "$1 matches the approved version";; *) fail "$1 is not the approved version";; esac;;
    esac
  else
    warn "$1 not installed"
  fi
}
check_version "Copilot CLI" copilot "$APPROVED_COPILOT_CLI_VERSION"
check_version "Squad CLI" squad "$APPROVED_SQUAD_CLI_VERSION"

echo "== Squad MCP servers (developer tooling; see SQUAD_BOOTSTRAP.md §12)"
if [ -f .github/mcp.json ]; then
  ok ".github/mcp.json present"
  if grep -q -- '--read-only' .github/mcp.json; then ok "azure-mcp runs read-only (inspection only)"
  else ok "azure-mcp can change resources: infrastructure changes must still go through Terraform (§12.2)"; fi
  grep -qiE 'token|secret|password|api[_-]?key' .github/mcp.json && fail "possible secret in .github/mcp.json" || ok "no secrets in .github/mcp.json"
else warn ".github/mcp.json not found"; fi

echo "== App package rules (no npm in the app, pinned Python)"
# .squad/ is Squad developer tooling (its templates ship a package.json); everything else in the repo is checked.
NPM_FILE="$(find . \( -path ./.git -o -path ./.squad \) -prune -o \( -name package.json -o -name package-lock.json \) -print 2>/dev/null | head -n1)"
if [ -n "$NPM_FILE" ]; then
  fail "$NPM_FILE found — the app must not use npm"
else ok "no package.json (outside .squad/)"; fi
NODE_MODULES="$(find . \( -path ./.git -o -path ./.squad \) -prune -o -type d -name node_modules -print 2>/dev/null | head -n1)"
if [ -n "$NODE_MODULES" ]; then
  fail "$NODE_MODULES found — remove it; nothing may be vendored from npm"
else ok "no node_modules (outside .squad/)"; fi
if [ -d app ]; then
  if grep -RIlE --include="*.html" --include="*.js" "<script[^>]+src=[\"']?(https?:)?//" app/ >/dev/null 2>&1; then
    fail "external <script src=\"http…\"> found in app/ (no CDN scripts)"
  else ok "no CDN script tags in app/"; fi
else
  echo "  skipped CDN check: app/ not written yet (milestone M0)"
fi
if [ -f requirements.txt ]; then
  UNPINNED="$(grep -vE '^\s*(#|$|-)' requirements.txt | grep -v '==' || true)"
  if [ -n "$UNPINNED" ]; then fail "unpinned Python requirements: $(echo "$UNPINNED" | tr '\n' ' ')"; else ok "requirements.txt pinned with =="; fi
  [ -n "${PIP_INDEX_URL:-}" ] && echo "  PIP_INDEX_URL=$PIP_INDEX_URL" || warn "PIP_INDEX_URL not set (<approved-python-index-url>)"
else
  echo "  skipped pin check: requirements.txt not written yet (milestone M0)"
fi

az account set --subscription "$SUB"
echo "== Signed in as: $(az account show --query user.name -o tsv) on $(az account show --query name -o tsv)"

echo "== Policy assignments in scope (look for Deny / Modify / DeployIfNotExists on storage, networking, cognitive services, search, PostgreSQL, App Service, key vault, tags)"
az policy assignment list --disable-scope-strict-match \
  --query "[].{assignment:displayName, enforcement:enforcementMode}" -o table || true

echo "== Squad-written infra/ checks (expected: no storage accounts, no hub resources, no relay service)"
if [ -d infra ] && ls infra/*.tf >/dev/null 2>&1; then
  if grep -RIliE --include="*.tf" "azurerm_storage_account|Microsoft.Storage/storageAccounts" infra/ >/dev/null 2>&1; then
    fail "a storage account crept into infra/"; else ok "no storage accounts"; fi
  if grep -RIliE --include="*.tf" "azurerm_ai_foundry|machine_learning_workspace|MachineLearningServices" infra/ >/dev/null 2>&1; then
    fail "hub resources found in infra/ (use a Foundry resource + Foundry project)"; else ok "no hub resources"; fi
  if grep -RIliE --include="*.tf" "signalr|web_pubsub" infra/ >/dev/null 2>&1; then
    fail "a relay service found in infra/ (real time uses native WebSockets)"; else ok "no relay service"; fi
  if grep -RIlE --include="*.tf" "azurerm_cognitive_account_project" infra/ >/dev/null 2>&1; then
    ok "Foundry project resource present"; else warn "azurerm_cognitive_account_project not found"; fi
else
  echo "  skipped: infra/ not written yet (the squad writes it in milestone M2)"
fi

echo "== Resource providers"
for p in Microsoft.CognitiveServices Microsoft.Search Microsoft.DBforPostgreSQL Microsoft.Web Microsoft.KeyVault Microsoft.Network Microsoft.OperationalInsights Microsoft.Insights; do
  state=$(az provider show -n "$p" --query registrationState -o tsv 2>/dev/null || echo "Unknown")
  printf "  %-32s %s\n" "$p" "$state"
  if [ "$state" != "Registered" ]; then
    if [ "$READ_ONLY" = "1" ]; then echo "    -> not registered (read-only mode: rerun without PREFLIGHT_READ_ONLY=1 to register it)";
    else az provider register -n "$p" >/dev/null && echo "    -> registering"; fi
  fi
done

echo "== Model availability in $REGION (read-only)"
MODELS="$(az cognitiveservices model list --location "$REGION" \
  --query "[].{model:model.name, version:model.version, skus:join(',', model.skus[].name)}" -o tsv 2>/dev/null || true)"
if [ -z "$MODELS" ]; then
  warn "could not list models; check in the Foundry portal"
else
  for m in "chat:$CHAT_MODEL:exact" "embedding:$EMBEDDING_MODEL:exact" "voice:$VOICE_MODEL:sub" "transcribe:$TRANSCRIBE_MODEL:exact" "realtime-transcribe:$REALTIME_TRANSCRIBE_MODEL:exact" "gpt-live (optional):$GPT_LIVE_MODEL:exact" "realtime-transcribe-alt (optional):$REALTIME_TRANSCRIBE_ALT_MODEL:exact"; do
    role="${m%%:*}"; rest="${m#*:}"; name="${rest%:*}"; mode="${rest##*:}"
    if [ "$mode" = "exact" ]; then hits="$(echo "$MODELS" | awk -F'\t' -v n="$name" '$1==n')";
    else hits="$(echo "$MODELS" | awk -F'\t' -v n="$name" 'index($1,n)>0')"; fi
    if [ -n "$hits" ]; then
      echo "  ok: $role"; echo "$hits" | sort -u | sed 's/^/      /'
    else
      case "$role" in gpt-live*) warn "$role '$name' not offered in $REGION (keep enable_gpt_live = false)";;
        realtime-transcribe-alt*) warn "$role '$name' not offered in $REGION (set realtime_transcribe_alt_model = null)";;
        *) fail "$role model '$name' not offered in $REGION";; esac
    fi
  done
fi

echo "== Your public IP (optional allowed_ip_cidrs entry as /32)"
curl -s https://ifconfig.me || true; echo

if [ "$FAILS" -gt 0 ]; then echo "Preflight finished with $FAILS failure(s)."; exit 1; fi
echo "Preflight complete."
