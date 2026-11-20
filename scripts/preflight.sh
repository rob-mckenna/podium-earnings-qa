#!/usr/bin/env bash
# Preflight: confirm tooling, subscription, policy guardrails and model
# availability BEFORE terraform apply. Safe to run before the squad has written infra/.
#   usage: ./scripts/preflight.sh <subscription-id> [region]
set -euo pipefail
SUB="${1:?subscription id required}"
REGION="${2:-eastus2}"

echo "== Tooling"
for t in az terraform git gh node copilot squad; do
  if command -v "$t" >/dev/null 2>&1; then printf "  %-10s ok\n" "$t"; else printf "  %-10s MISSING\n" "$t"; fi
done

az account set --subscription "$SUB"
echo "== Signed in as: $(az account show --query user.name -o tsv) on $(az account show --query name -o tsv)"

echo "== Policy assignments in scope (look for Deny / Modify / DeployIfNotExists on storage, networking, cognitive services, search, SQL, key vault, SignalR, tags)"
az policy assignment list --disable-scope-strict-match \
  --query "[].{assignment:displayName, enforcement:enforcementMode}" -o table || true

echo "== Squad-written infra/ checks (expected: no storage accounts, no hub-based Foundry resources)"
if [ -d infra ] && ls infra/*.tf >/dev/null 2>&1; then
  if grep -RIlE --include="*.tf" "azurerm_storage_account|Microsoft.Storage/storageAccounts" infra/ >/dev/null 2>&1; then
    echo "  FAIL: a storage account crept into infra/"; exit 1
  else
    echo "  ok: no storage accounts"
  fi
  if grep -RIlE --include="*.tf" "azurerm_ai_foundry|machine_learning_workspace|MachineLearningServices" infra/ >/dev/null 2>&1; then
    echo "  FAIL: hub-based Foundry resources found in infra/ (use a Foundry resource + Foundry project)"; exit 1
  else
    echo "  ok: no hub resources (Foundry resource + Foundry project)"
  fi
else
  echo "  skipped: infra/ not written yet (the squad writes it in milestone M2)"
fi

echo "== Resource providers"
for p in Microsoft.CognitiveServices Microsoft.Search Microsoft.Sql Microsoft.Web Microsoft.SignalRService Microsoft.KeyVault Microsoft.Network Microsoft.OperationalInsights Microsoft.Insights; do
  state=$(az provider show -n "$p" --query registrationState -o tsv 2>/dev/null || echo "Unknown")
  printf "  %-32s %s\n" "$p" "$state"
  if [ "$state" != "Registered" ]; then az provider register -n "$p" >/dev/null && echo "    -> registering"; fi
done

echo "== Model availability in $REGION (chat + embedding)"
az cognitiveservices model list --location "$REGION" \
  --query "[?model.name=='gpt-5.6-luna' || model.name=='text-embedding-3-small'].{model:model.name, version:model.version, skus:join(',', model.skus[].name)}" \
  -o table || echo "  (could not list models; check in the Foundry portal)"

echo "== Your public IP (add to allowed_ip_cidrs as /32)"
curl -s https://ifconfig.me || true; echo
echo "Preflight complete."
