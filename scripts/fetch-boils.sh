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
# kernel patch: index rows directly instead of copying the recipe set once per pair (same output)
patch="$here/scripts/boils-kernel.patch"
if git -C "$dest" apply --reverse --check "$patch" 2>/dev/null; then
  echo "fetch-boils: kernel patch already applied"
else
  git -C "$dest" apply "$patch"
  echo "fetch-boils: kernel patch applied"
fi

echo "fetch-boils: $dest/BOiLS at $(git -C "$dest" rev-parse --short HEAD)"
