#!/usr/bin/env bash
# Package and deploy Podium to the App Service created by infra/ (Entra-authenticated zip deploy).
# No storage account and no publishing credentials are used: `az webapp deploy` authenticates with your
# `az login` identity. Changes Azure (deploys application code), so guardrail 12 applies: the signed-in
# subscription must be the demo subscription in infra/terraform.tfvars.
#
#   usage: ./scripts/package-app.sh            (run from the repository root or anywhere inside it)
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

TFVARS="infra/terraform.tfvars"
OUT_DIR=".package"
ZIP="$OUT_DIR/podium-app.zip"

for t in az terraform zip; do
  command -v "$t" >/dev/null 2>&1 || { echo "ERROR: $t is required" >&2; exit 1; }
done
for p in app data requirements.txt; do
  [ -e "$p" ] || { echo "ERROR: $p not found in $ROOT (is the app milestone merged?)" >&2; exit 1; }
done
[ -f "$TFVARS" ] || { echo "ERROR: $TFVARS not found (copy infra/terraform.tfvars.example)" >&2; exit 1; }

EXPECTED_SUB="$(sed -nE 's/^[[:space:]]*subscription_id[[:space:]]*=[[:space:]]*"([^"]+)".*/\1/p' "$TFVARS" | head -n1)"
[ -n "$EXPECTED_SUB" ] || { echo "ERROR: subscription_id not found in $TFVARS" >&2; exit 1; }
CURRENT_SUB="$(az account show --query id -o tsv)"
if [ "${CURRENT_SUB,,}" != "${EXPECTED_SUB,,}" ]; then
  echo "ERROR: az account show is $CURRENT_SUB, but $TFVARS subscription_id is $EXPECTED_SUB." >&2
  echo "       Run: az account set --subscription $EXPECTED_SUB" >&2
  exit 1
fi
echo "Subscription: $(az account show --query name -o tsv) ($CURRENT_SUB)"

tf_out() { terraform -chdir=infra output -raw "$1"; }
RG="$(tf_out resource_group)"
APP="$(tf_out app_name)"
APP_URL="$(tf_out app_url)"

mkdir -p "$OUT_DIR"
rm -f "$ZIP"
zip -qr "$ZIP" app data requirements.txt \
  -x "*/__pycache__/*" "*.pyc" "*/.pytest_cache/*" "*/.ruff_cache/*"
echo "Packaged $(du -h "$ZIP" | cut -f1) -> $ZIP"

# The build runs on App Service (SCM_DO_BUILD_DURING_DEPLOYMENT=true) and installs requirements.txt from PIP_INDEX_URL.
az webapp deploy --resource-group "$RG" --name "$APP" --src-path "$ZIP" --type zip --clean true

rm -f "$ZIP"
echo "Deployed to $APP_URL (sign in with Entra; Admin page: $APP_URL/admin.html)"
