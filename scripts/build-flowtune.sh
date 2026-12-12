#!/usr/bin/env bash
# build-flowtune: clones FlowTune at a pinned commit and builds its patched ABC (the ftune command)
set -euo pipefail

here="$(cd "$(dirname "$0")/.." && pwd)"
dest="${FLOWTUNE_DIR:-$here/third_party/FlowTune}"
commit=19d95ed6e25f21b551fdc8ca52b64ef6394453f3

if [[ ! -d "$dest/.git" ]]; then
  git clone -q https://github.com/Yu-Maryland/FlowTune.git "$dest"
fi
git -C "$dest" fetch -q --depth 1 origin "$commit" 2>/dev/null || true
git -C "$dest" -c advice.detachedHead=false checkout -q "$commit"

build="$dest/src/build"
mkdir -p "$build"
# cmake 4 refuses the repo's 3.3 minimum without this policy flag
# readline is only needed for the interactive shell, so it is turned off
ABC_USE_NO_READLINE=1 cmake -S "$dest/src" -B "$build" -DCMAKE_BUILD_TYPE=Release \
  -DCMAKE_POLICY_VERSION_MINIMUM=3.5 >"$build/cmake.log" 2>&1
ABC_USE_NO_READLINE=1 make -C "$build" -j"$(nproc 2>/dev/null || sysctl -n hw.ncpu)" abc \
  >"$build/make.log" 2>&1

echo "build-flowtune: $build/abc"
echo "ftune calls 'abc -c' internally, so put $build first on PATH before running it"
