#!/usr/bin/env bash
# Run the kept upstream compatibility tests (third_party/anomalib/tests) against the pinned anomalib library, offline.
# Replaces the former dev/ Studio test runner. Needs: docker build --target test -t vq360-ms02-base:test docker/ms02-base
# Known baseline: 42 failures + 1 collection error exist in the historical image too (offline pretrained weights,
# pytest-mock missing); see docs/refactoring/test-comparison.md. Usage (repository root): docker/ms02-base/run_library_tests.sh [pytest args]
set -uo pipefail
export MSYS_NO_PATHCONV=1
exec docker run --rm --network none -e PYTHONPATH=/app -e PYTHONPYCACHEPREFIX=/tmp/pc -e HF_HUB_OFFLINE=1 \
  -v "$(pwd)/third_party/anomalib/tests:/app/tests:ro" -v "$(pwd)/third_party/anomalib/examples/configs/model:/app/examples/configs/model:ro" -w /app \
  --entrypoint python vq360-ms02-base:test -m pytest "${@:-tests/unit}" -p no:cacheprovider -o addopts= -q --no-header -p no:warnings
