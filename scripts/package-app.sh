#!/usr/bin/env bash
# Package and deploy Podium to the App Service created by infra/ (Entra-authenticated zip deploy).
# No storage account and no publishing credentials are used: `az webapp deploy` authenticates with your
# `az login` identity. Changes Azure (deploys application code), so guardrail 12 applies: the signed-in
# subscription must be the demo subscription in infra/terraform.tfvars.
#
#   usage: ./scripts/package-app.sh            (run from the repository root or anywhere inside it)
#   On Windows, run it from a bash shell on Windows: Git Bash or MSYS2 (MINGW64/UCRT64), not WSL bash,
#   so it uses the same az login, Terraform and Python.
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
[ -n "$PY" ] || { echo "ERROR: Python 3 is required (python3 or python on the PATH)" >&2; exit 1; }

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

TFVARS="infra/terraform.tfvars"
OUT_DIR=".package"
ZIP="$OUT_DIR/podium-app.zip"
STAGE="$OUT_DIR/stage"

for t in az terraform; do
  command -v "$t" >/dev/null 2>&1 || { echo "ERROR: $t is required" >&2; exit 1; }
done
for p in app data requirements.txt; do
  [ -e "$p" ] || { echo "ERROR: $p not found in $ROOT (is the app milestone merged?)" >&2; exit 1; }
done
[ -f "$TFVARS" ] || { echo "ERROR: $TFVARS not found (copy infra/terraform.tfvars.example)" >&2; exit 1; }

EXPECTED_SUB="$(sed -nE 's/^[[:space:]]*subscription_id[[:space:]]*=[[:space:]]*"([^"]+)".*/\1/p' "$TFVARS" | head -n1)"
[ -n "$EXPECTED_SUB" ] || { echo "ERROR: subscription_id not found in $TFVARS" >&2; exit 1; }
CURRENT_SUB="$(az account show --query id -o tsv)"
lower() { printf '%s' "$1" | tr '[:upper:]' '[:lower:]'; }  # bash 3.2 (macOS) has no ${x,,}
if [ "$(lower "$CURRENT_SUB")" != "$(lower "$EXPECTED_SUB")" ]; then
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
rm -rf "$STAGE"
trap 'rm -rf "$STAGE"' EXIT
# Stage a clean copy (no caches or bytecode), then zip it with Python: Git for Windows has no `zip`.
"$PY" - "$STAGE" <<'PYEOF'
import shutil, sys
stage = sys.argv[1]
ignore = shutil.ignore_patterns("__pycache__", "*.pyc", ".pytest_cache", ".ruff_cache")
shutil.copytree("app", stage + "/app", ignore=ignore)
shutil.copytree("data", stage + "/data", ignore=ignore)
shutil.copy2("requirements.txt", stage + "/requirements.txt")
PYEOF
(cd "$STAGE" && "$PY" -m zipfile -c ../podium-app.zip app/ data/ requirements.txt)
rm -rf "$STAGE"

# app/, data/ and requirements.txt must be at the top level of the zip, or the App Service build finds nothing.
LISTING="$("$PY" -m zipfile -l "$ZIP" | tr -d '\r')"
MISSING=""
printf '%s\n' "$LISTING" | grep -qE '^requirements\.txt[[:space:]]' || MISSING="$MISSING requirements.txt"
printf '%s\n' "$LISTING" | grep -qE '^app/' || MISSING="$MISSING app/"
printf '%s\n' "$LISTING" | grep -qE '^data/' || MISSING="$MISSING data/"
if [ -n "$MISSING" ]; then
  echo "ERROR: $ZIP is missing top-level entries:$MISSING (not deploying)" >&2
  exit 1
fi
echo "Packaged $(du -h "$ZIP" | cut -f1) -> $ZIP (top level: app/ data/ requirements.txt)"

# The build runs on App Service (SCM_DO_BUILD_DURING_DEPLOYMENT=true) and installs requirements.txt from PIP_INDEX_URL.
az webapp deploy --resource-group "$RG" --name "$APP" --src-path "$ZIP" --type zip --clean true

rm -f "$ZIP"
echo "Deployed to $APP_URL (sign in with Entra; Admin page: $APP_URL/admin.html)"
