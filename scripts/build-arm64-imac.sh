#!/usr/bin/env bash
# Cross-build and test inside a project-local Linux VM on an Intel Mac.
set -euo pipefail
cd "$(dirname "$0")/.."
[[ "$(uname -s)-$(uname -m)" == Darwin-x86_64 ]]
export LIMA_HOME="$PWD/.local/lima"
lima="$PWD/.local/lima-bin/bin/limactl"
if [[ ! -x "$lima" ]]; then
  mkdir -p .local/lima-bin
  curl -fsSL --retry 3 https://github.com/lima-vm/lima/releases/download/v1.2.2/lima-1.2.2-Darwin-x86_64.tar.gz -o .local/lima.tar.gz
  echo '7a9c359d086d7f977adb063092c38be41f92ab63d960387e69a71c7565149778  .local/lima.tar.gz' | shasum -a 256 -c -
  tar -xzf .local/lima.tar.gz -C .local/lima-bin
fi
if [[ -f "$LIMA_HOME/build/lima.yaml" ]]; then
  "$lima" start --tty=false build
else
  "$lima" start --tty=false --name=build docs/lima-imac.yaml
fi
LC_ALL=C COPYFILE_DISABLE=1 tar --no-xattrs -czf .local/build-context.tar.gz --exclude=__pycache__ \
  addon scripts locks patches tests .dockerignore
"$lima" copy .local/build-context.tar.gz build:/tmp/gigaedge-context.tar.gz
version=$(sed -n 's/^version: "\([0-9][0-9.]*\)"$/\1/p' addon/config.yaml)
[[ -n "$version" ]]
"$lima" shell --workdir /tmp build -- bash -ec '
  set -uo pipefail
  mkdir -p gigaedge-project
  tar xzf gigaedge-context.tar.gz -C gigaedge-project
  cd gigaedge-project
  timeout 180 bash -c "until sudo docker info >/dev/null 2>&1; do sleep 3; done"
  tag="gigaedge-ha:$1"
  sudo docker buildx build --platform linux/arm64 --progress plain --load \
    --build-arg JOBS=2 --build-arg VERSION="$1" -f addon/Dockerfile -t "$tag" .
  sudo ./scripts/check-image.sh "$tag" 480
  sudo docker image inspect "$tag" --format "{{.Os}}/{{.Architecture}} {{.Id}}"
  sudo docker save "$tag" | gzip -1 >"/tmp/gigaedge-ha-$1-arm64.tar.gz"
' bash "$version"
"$lima" copy "build:/tmp/gigaedge-ha-$version-arm64.tar.gz" ".local/gigaedge-ha-$version-arm64.tar.gz"
shasum -a 256 ".local/gigaedge-ha-$version-arm64.tar.gz"
