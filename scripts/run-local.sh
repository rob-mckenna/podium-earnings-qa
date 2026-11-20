#!/usr/bin/env bash
# Run Podium locally in mock mode (no Azure access). Creates .venv on first run; honours PIP_INDEX_URL.
set -euo pipefail
cd "$(dirname "$0")/.."

if [ ! -d .venv ]; then
  python3.12 -m venv .venv 2>/dev/null || python3 -m venv .venv
fi
# shellcheck disable=SC1091
if [ -f .venv/bin/activate ]; then . .venv/bin/activate; else . .venv/Scripts/activate; fi

if ! python -c "import fastapi, uvicorn" 2>/dev/null; then
  pip install -r requirements.txt
fi

export MOCK_AZURE=true AUTH_MODE=mock
export MOCK_ROLE="${MOCK_ROLE:-Executive}"
exec uvicorn app.main:app --host 127.0.0.1 --port "${PORT:-8000}" --reload
