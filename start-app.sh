#!/usr/bin/env bash
set -euo pipefail

PROJECT_DIR="/Users/novalogic/Downloads/selected-items/logic-sessions"
CONDA_BIN="/opt/homebrew/Caskroom/miniconda/base/bin/conda"
ENV_NAME="logic-sessions"
HOST="127.0.0.1"
PORT="4173"

if [[ ! -x "$CONDA_BIN" ]]; then
  echo "Conda not found at: $CONDA_BIN" >&2
  exit 1
fi

cd "$PROJECT_DIR"

# Stop any prior local dev server bound to this port.
if command -v lsof >/dev/null 2>&1; then
  PIDS="$(lsof -ti "tcp:$PORT" || true)"
  if [[ -n "$PIDS" ]]; then
    echo "$PIDS" | xargs kill || true
  fi
fi

echo "Starting Logic Sessions on http://$HOST:$PORT"
exec "$CONDA_BIN" run -n "$ENV_NAME" node ./node_modules/.bin/vite --host "$HOST" --port "$PORT"
