#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
source locks/sdk.env
dest=.local/src/giga-edge-sdk
if [[ ! -d "$dest/.git" ]]; then
  mkdir -p .local/src
  git clone --no-checkout https://github.com/salute-developers/giga-edge-sdk.git "$dest"
  git -C "$dest" checkout --detach "$SDK_REV"
fi
[[ "$(git -C "$dest" rev-parse HEAD)" == "$SDK_REV" ]] || {
  echo "SDK в $dest имеет другую ревизию. Сохраните локальные изменения и переключите его на $SDK_REV." >&2
  exit 1
}
# Apple Clang 14 needs the explicit dependent type name in TensorFlow Lite.
# The SDK's patch runner verifies and applies this series on every build.
mkdir -p "$dest/tools/dependencies/patches/tensorflow"
cp patches/tensorflow/*.patch "$dest/tools/dependencies/patches/tensorflow/"
