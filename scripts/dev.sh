#!/usr/bin/env bash
# Start the JSON bridge and the Next.js UI together.
# From the repo root: pnpm dev

set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"

BRIDGE_PORT=8765
UI_PORT=3000
BRIDGE_PID=""
UI_PID=""

port_busy() {
  lsof -nP -iTCP:"$1" -sTCP:LISTEN >/dev/null 2>&1
}

kill_tree() {
  local pid="$1"
  local child
  [[ -n "$pid" ]] || return 0
  for child in $(pgrep -P "$pid" 2>/dev/null || true); do
    kill_tree "$child"
  done
  kill "$pid" 2>/dev/null || true
}

cleanup() {
  trap - EXIT INT TERM
  kill_tree "$UI_PID"
  kill_tree "$BRIDGE_PID"
  wait 2>/dev/null || true
}

if [[ ! -x "$ROOT/.venv/bin/outreach" ]]; then
  echo "Missing .venv/bin/outreach. Create the virtualenv and install the package first." >&2
  exit 1
fi

if [[ ! -d "$ROOT/web/node_modules" ]]; then
  echo "Missing web/node_modules. Run: npm install --prefix web" >&2
  exit 1
fi

if ! command -v npm >/dev/null 2>&1; then
  echo "npm is required to start the Next.js UI." >&2
  exit 1
fi

if port_busy "$BRIDGE_PORT"; then
  echo "Port $BRIDGE_PORT is already in use. Stop the existing bridge, then run pnpm dev again." >&2
  exit 1
fi

if port_busy "$UI_PORT"; then
  echo "Port $UI_PORT is already in use. Stop the existing UI, then run pnpm dev again." >&2
  exit 1
fi

trap cleanup EXIT INT TERM

echo "Starting bridge on http://127.0.0.1:$BRIDGE_PORT"
PYTHONUNBUFFERED=1 "$ROOT/.venv/bin/outreach" ui > >(sed 's/^/[bridge] /') 2>&1 &
BRIDGE_PID=$!

for _ in $(seq 1 40); do
  if port_busy "$BRIDGE_PORT"; then
    break
  fi
  if ! kill -0 "$BRIDGE_PID" 2>/dev/null; then
    echo "Bridge exited before it started listening on port $BRIDGE_PORT." >&2
    exit 1
  fi
  sleep 0.25
done

if ! port_busy "$BRIDGE_PORT"; then
  echo "Bridge did not start listening on port $BRIDGE_PORT." >&2
  exit 1
fi

echo "Starting UI on http://127.0.0.1:$UI_PORT"
npm --prefix "$ROOT/web" run dev > >(sed 's/^/[ui] /') 2>&1 &
UI_PID=$!

echo "Open http://127.0.0.1:$UI_PORT"
echo "Press Ctrl+C to stop both."

while true; do
  if ! kill -0 "$BRIDGE_PID" 2>/dev/null; then
    wait "$BRIDGE_PID" || true
    echo "Bridge stopped." >&2
    exit 1
  fi
  if ! kill -0 "$UI_PID" 2>/dev/null; then
    wait "$UI_PID" || true
    echo "UI stopped." >&2
    exit 1
  fi
  sleep 0.5
done
