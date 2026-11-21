#!/usr/bin/env bash
# Run Podium locally in mock mode (no Azure access). Creates .venv on first run; honours PIP_INDEX_URL.
# On Windows, run it from a bash shell on Windows: Git Bash or MSYS2 (MINGW64/UCRT64), not WSL bash.
set -euo pipefail
cd "$(dirname "$0")/.."

# Resolve Python once (prefer 3.12). `command -v python3` can find the Windows Store stub, which runs nothing, so
# require a working `--version` and fall back to the next candidate.
PY=""
for c in python3.12 python3 python; do
  cand="$(command -v "$c" 2>/dev/null || true)"
  if [ -n "$cand" ] && "$cand" --version >/dev/null 2>&1; then PY="$cand"; break; fi
done

if [ ! -d .venv ]; then
  [ -n "$PY" ] || { echo "ERROR: Python 3 is required to create .venv (python3 or python on the PATH)" >&2; exit 1; }
  "$PY" -m venv .venv
fi
# The venv's own interpreter from here on (bin/ on Linux/macOS, Scripts/ on Windows).
if [ -x .venv/bin/python ]; then VENV_PY=.venv/bin/python; else VENV_PY=.venv/Scripts/python.exe; fi
# shellcheck disable=SC1091
if [ -f .venv/bin/activate ]; then . .venv/bin/activate; else . .venv/Scripts/activate; fi

if ! "$VENV_PY" -c "import fastapi, uvicorn" 2>/dev/null; then
  "$VENV_PY" -m pip install -r requirements.txt
fi

export MOCK_AZURE=true AUTH_MODE=mock
export MOCK_ROLE="${MOCK_ROLE:-Executive}"
export INGEST_ON_STARTUP="${INGEST_ON_STARTUP:-true}"
exec "$VENV_PY" -m uvicorn app.main:app --host 127.0.0.1 --port "${PORT:-8000}" --reload
