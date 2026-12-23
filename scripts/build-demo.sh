#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
./scripts/checkout.sh
root=$PWD
export PATH="$root/.local/tools/bin:$PATH"
jobs=${JOBS:-3}
cd .local/src/giga-edge-sdk
case "$(uname -s)-$(uname -m)" in
  Darwin-x86_64) target=macos_x64 ;;
  Darwin-arm64) target=macos_arm64 ;;
  Linux-x86_64) target=linux_x86_64 ;;
  *) echo "Для ARM64 Linux используйте внешнюю кросс-сборку." >&2; exit 1 ;;
esac
tools/scripts/build_giga_edge.sh --target-os "$target" --preset offline_assistant --deps-only --skip-tests --jobs "$jobs"
cmake -S "$root/addon/native" -B "$root/.local/worker" -DCMAKE_BUILD_TYPE=Release \
  -DSDK_ROOT="$PWD" -DDEMO_OUTPUT_DIR="$PWD/build/offline_assistant" \
  -DGIGA_EDGE_DEPS_BUILD="$PWD/build_$target" -DCMAKE_POLICY_VERSION_MINIMUM=3.5
cmake --build "$root/.local/worker" --parallel "$jobs" --target offline_assistant_demo gigaedge_worker
