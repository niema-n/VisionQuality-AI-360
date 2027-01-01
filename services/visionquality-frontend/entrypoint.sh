#!/bin/sh
# Publish the operator limits for the browser, then run nginx in the foreground.
set -eu

bounded() {  # name default low high
    value=$(printenv "$1" || true)
    value=${value:-$2}
    case "$value" in ''|*[!0-9]*) echo "$1 must be a whole number" >&2; exit 64;; esac
    if [ "$value" -lt "$3" ] || [ "$value" -gt "$4" ]; then
        echo "$1 must be between $3 and $4" >&2; exit 64
    fi
    echo "$value"
}

mib=$(bounded VQ_IMAGE_MAX_MIB 8 1 16)
dimension=$(bounded VQ_IMAGE_MAX_DIMENSION 4096 32 4096)
pixels=$(bounded VQ_IMAGE_MAX_PIXELS 4194304 1024 16777216)
interval=$(bounded VQ_LIVE_INTERVAL_MS 200 200 10000)
width=$(bounded VQ_LIVE_MAX_WIDTH 640 160 1280)

printf '{"image":{"maxBytes":%s,"maxDimension":%s,"maxPixels":%s},"live":{"intervalMs":%s,"maxWidth":%s}}\n' \
    "$((mib * 1048576))" "$dimension" "$pixels" "$interval" "$width" > /tmp/runtime-config.json
exec nginx -g 'daemon off;'
