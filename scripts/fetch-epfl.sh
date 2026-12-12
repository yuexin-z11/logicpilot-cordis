#!/usr/bin/env bash
# fetch-epfl: downloads the 20 EPFL AIG circuits at a pinned commit and checks each sha256
set -euo pipefail

here="$(cd "$(dirname "$0")/.." && pwd)"
manifest="$here/benchmarks/epfl.sha256"
dest="$here/benchmarks/epfl"
commit=82d8cc6910419298e713a46644ed59fd3df53038
base="https://raw.githubusercontent.com/lsils/benchmarks/$commit"

# sha256sum on Linux, shasum on macOS
if command -v sha256sum >/dev/null; then sha=(sha256sum); else sha=(shasum -a 256); fi

fetched=0 kept=0
while read -r want path; do
  # skip comments and blank lines in the manifest
  [[ -z "$want" || "$want" == \#* ]] && continue
  out="$dest/$path"
  if [[ -f "$out" ]] && [[ "$("${sha[@]}" "$out" | cut -d' ' -f1)" == "$want" ]]; then
    kept=$((kept + 1))
    continue
  fi
  mkdir -p "$(dirname "$out")"
  curl -fsSL --retry 2 -o "$out.part" "$base/$path"
  got="$("${sha[@]}" "$out.part" | cut -d' ' -f1)"
  if [[ "$got" != "$want" ]]; then
    rm -f "$out.part"
    echo "fetch-epfl: checksum mismatch for $path" >&2
    exit 1
  fi
  mv "$out.part" "$out"
  fetched=$((fetched + 1))
done < "$manifest"

echo "fetch-epfl: $fetched downloaded, $kept already present, all checksums match ($dest)"
