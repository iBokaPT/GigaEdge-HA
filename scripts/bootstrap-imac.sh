#!/usr/bin/env bash
# Project-local tools for the Intel development host.
set -euo pipefail
cd "$(dirname "$0")/.."
[[ "$(uname -s)-$(uname -m)" == Darwin-x86_64 ]]
mkdir -p .local
python3 -m venv .local/tools
.local/tools/bin/python -m pip install --isolated --no-cache-dir --index-url https://pypi.org/simple \
  cmake==3.31.6 ninja==1.11.1.4 -r addon/requirements.txt
node_dir=node-v22.14.0-darwin-x64
if [[ ! -x .local/$node_dir/bin/node ]]; then
  (
    cd .local
    curl -fsSL --retry 3 "https://nodejs.org/dist/v22.14.0/$node_dir.tar.gz" -o "$node_dir.tar.gz"
    echo "6698587713ab565a94a360e091df9f6d91c8fadda6d00f0cf6526e9b40bed250  $node_dir.tar.gz" | shasum -a 256 -c -
    tar -xzf "$node_dir.tar.gz"
  )
fi
./scripts/checkout.sh
python3 scripts/models.py
export PATH="$PWD/.local/$node_dir/bin:$PATH" npm_config_cache="$PWD/.local/npm-cache"
cd .local/src/giga-edge-sdk/example/offline_assistant/virtual_house/web
npm ci --no-audit --no-fund
npm run build
