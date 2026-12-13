#!/usr/bin/env bash
# One-command start: venv, deps, UI build (if needed), seed (first run), server.
set -euo pipefail
cd "$(dirname "$0")"
PORT="${LDPS_PORT:-8790}"
PY="${PYTHON:-python3}"
[ -x .venv/bin/python ] || "$PY" -m venv .venv
.venv/bin/python -m pip install -q --disable-pip-version-check -r requirements.txt
if [ ! -f web/index.html ]; then
  if command -v npm >/dev/null; then (cd frontend && npm install --no-audit --no-fund && npm run build)
  else echo "[LDPS] web/ missing and npm not installed: API only (/docs)"; fi
fi
echo "[LDPS] http://127.0.0.1:${PORT}"
exec .venv/bin/python -m uvicorn backend.studio_app:app --host "${LDPS_HOST:-127.0.0.1}" --port "$PORT"
