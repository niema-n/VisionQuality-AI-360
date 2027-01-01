#!/usr/bin/env bash
# Start an isolated MS07 + MS02 (+ a negative MS02 with invalid models) from tracked sources.
# Project names, image tags, network, ports and secrets are all private (vq360-iso-*); the main stack is untouched.
# Usage: docker/isolated/up.sh up|down     (run from the repository root; Docker Desktop required)
set -euo pipefail
export MSYS_NO_PATHCONV=1
ROOT="$(pwd)"
OUT="${QA_OUT:-$ROOT/evidence/refactor-phase-b}"
SECRETS="$OUT/ms07-secrets"
export VQ360_AUTH_NETWORK=vq360-iso-auth MS07_SECRETS_DIR="$SECRETS" MS07_HOST_PORT=18107 MS07_ISSUER=http://127.0.0.1:18107
MS07=(docker compose -p vq360-iso-ms07 -f services/ms07-authentication/compose.yaml -f docker/isolated/ms07.override.yaml)
export MS02_ISSUER=http://127.0.0.1:18107 MS02_RUNTIME_IMAGE="${MS02_RUNTIME_IMAGE:-vq360-ms02:phaseb}"
MS02=(docker compose -p vq360-iso-ms02 -f services/ms02-computer-vision/compose.yaml -f docker/isolated/ms02.override.yaml)
NEG=(docker compose -p vq360-iso-ms02-neg -f services/ms02-computer-vision/compose.yaml -f docker/isolated/ms02.override.yaml)
case "${1:-up}" in
  up)
    mkdir -p "$OUT"
    "${MS07[@]}" build api
    if [ ! -f "$SECRETS/signing-key.pem" ]; then
      mkdir -p "$SECRETS"
      docker run --rm --entrypoint ms07 -v "$SECRETS:/s" vq360-iso-ms07:runtime init-secrets --directory /s
      # Throwaway test secrets: make them readable by the postgres (999) and MS07 (10001) users.
      docker run --rm --user 0:0 --entrypoint sh -v "$SECRETS:/s" vq360-iso-ms07:runtime -c 'chmod 0644 /s/*'
    fi
    "${MS07[@]}" up -d --no-build --wait api
    ISO_HTTP_SUBNET=10.250.1.48/28 MS02_HOST_PORT=18109 MS02_MODELS_DIR="$ROOT/evidence/ms02-l09/models" "${MS02[@]}" up -d --no-build --wait api
    ISO_HTTP_SUBNET=10.250.1.64/28 MS02_HOST_PORT=18119 MS02_MODELS_DIR="$ROOT/evidence/ms02-l09/invalid-models" "${NEG[@]}" up -d --no-build api
    ;;
  down)
    ISO_HTTP_SUBNET=10.250.1.64/28 MS02_MODELS_DIR="$ROOT/evidence/ms02-l09/invalid-models" "${NEG[@]}" down
    ISO_HTTP_SUBNET=10.250.1.48/28 MS02_MODELS_DIR="$ROOT/evidence/ms02-l09/models" "${MS02[@]}" down
    "${MS07[@]}" down   # volumes are kept; remove them explicitly if wanted: docker volume rm vq360-iso-ms07_database_data
    ;;
esac
