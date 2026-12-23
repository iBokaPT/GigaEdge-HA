#!/usr/bin/env bash
# Full offline check on a Docker build host, with real weights and the upstream simulated house.
set -euo pipefail
cd "$(dirname "$0")/.."
./scripts/checkout.sh
root=$PWD
house="$root/.local/src/giga-edge-sdk/example/offline_assistant/virtual_house"
docker run --rm --platform linux/arm64 --network none --tmpfs /config --tmpfs /data \
  -v "$root/tests/image_startup.py:/check-start.py:ro" --entrypoint python "${1:-gigaedge:check}" /check-start.py
docker run --rm --platform linux/arm64 --network none \
  -v "$root/scripts:/check/scripts:ro" \
  -v "$house:/check/.local/src/giga-edge-sdk/example/offline_assistant/virtual_house:ro" \
  -e PYTHONPATH=/opt/service:/opt/pylibs --entrypoint python "${1:-gigaedge:check}" \
  /check/scripts/assist_test.py --binary /opt/bin/gigaedge_worker --models /opt/models --repeat 2 --reconnect \
  --stage-timeout "${2:-90}"
