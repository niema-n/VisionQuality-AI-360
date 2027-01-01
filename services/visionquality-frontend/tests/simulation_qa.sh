#!/usr/bin/env bash
# Start the portal's SIMULATION harness, run the real-browser test against the isolated MS02, then stop the harness.
#   bash services/visionquality-frontend/tests/simulation_qa.sh [frames] [fps]
# Needs: Docker (node:22-alpine), the isolated stack up (l15c_stack.py check), Chrome, `uv`, the pack built by
# simulation_pack.py. Nothing in the running portal is touched: the harness serves the current sources on :5173 and
# forwards the API and WebSocket paths to the isolated gateway.
set -euo pipefail
FRAMES="${1:-160}"; FPS="${2:-5}"
ROOT="$(cd "$(dirname "$0")/../../.." && pwd)"
FRONT="$ROOT/services/visionquality-frontend"
PACK="${VQ_SIM_PACK:-$ROOT/datasets/external/_simulation/pack}"
SECRET="${VQ_ADMIN_PASSWORD_FILE:-$FRONT/deploy/.state/vq360-l15b-verify/secrets/vq-admin-password}"
OUT="${VQ_SIM_OUT:-$ROOT/evidence/ms02-l15c/simulation}"
docker rm -f vq360-sim-vite >/dev/null 2>&1 || true
MSYS_NO_PATHCONV=1 docker run -d --rm --name vq360-sim-vite -p 127.0.0.1:5173:5173 \
  -v "$(cd "$FRONT" && (pwd -W 2>/dev/null || pwd)):/src:ro" -v vq360-sim-npm:/root/.npm node:22-alpine sh -c \
  "mkdir -p /w && cd /w && cp -r /src/package.json /src/package-lock.json /src/tsconfig.json /src/vite.config.ts /src/vite.simulation.config.ts /src/index.html /src/src /src/public . && npm ci --no-audit --no-fund >/dev/null 2>&1 && npx vite --config vite.simulation.config.ts" >/dev/null
trap 'docker stop vq360-sim-vite >/dev/null 2>&1 || true' EXIT
for _ in $(seq 1 90); do curl -fs -o /dev/null http://127.0.0.1:5173/ && break; sleep 2; done
uv run --with playwright python "$FRONT/tests/simulation_browser.py" --admin-password-file "$SECRET" \
  --pack "$PACK" --output "$OUT" --frames "$FRAMES" --fps "$FPS"
