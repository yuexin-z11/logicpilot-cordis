#!/usr/bin/env bash
# fetch-boils: sparse-clones only the BOiLS folder of huawei-noah/HEBO at a pinned commit
set -euo pipefail

here="$(cd "$(dirname "$0")/.." && pwd)"
dest="${BOILS_DIR:-$here/third_party/HEBO}"
commit=7763614

if [[ ! -d "$dest/.git" ]]; then
  git clone -q --filter=blob:none --no-checkout https://github.com/huawei-noah/HEBO.git "$dest"
fi
git -C "$dest" sparse-checkout set BOiLS
git -C "$dest" -c advice.detachedHead=false checkout -q "$commit"

echo "fetch-boils: $dest/BOiLS at $(git -C "$dest" rev-parse --short HEAD)"
