#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
export PATH="$PWD/.local/node-v22.14.0-darwin-x64/bin:$PATH"
export GIGA_EDGE_HA_TOKEN=virtual-house
export NO_PROXY=127.0.0.1,localhost no_proxy=127.0.0.1,localhost
cd .local/src/giga-edge-sdk/example/offline_assistant/virtual_house
case "${1:-text}" in
  text) exec ./run.sh ;;
  voice) exec ./run.sh --voice ;;
  house) exec python3 house.py --host 127.0.0.1 --port "${PORT:-8124}" ;;
  *) echo 'house.sh [house|text|voice]' >&2; exit 2 ;;
esac
