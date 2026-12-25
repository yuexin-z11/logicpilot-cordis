#!/usr/bin/env bash
# setup-boils-env: builds a Python 3.8 venv with BOiLS's pins under third_party
set -euo pipefail

here="$(cd "$(dirname "$0")/.." && pwd)"
tp="$here/third_party"
venv="${BOILS_VENV:-$tp/boils-venv}"
mkdir -p "$tp"

# uv fetches a standalone Python 3.8; both stay inside third_party
if [[ ! -x "$tp/uv-venv/bin/uv" ]]; then
  python3 -m venv "$tp/uv-venv"
  "$tp/uv-venv/bin/pip" -q install uv
fi
uv="$tp/uv-venv/bin/uv"
export UV_PYTHON_INSTALL_DIR="$tp/python"
export UV_CACHE_DIR="$tp/uv-cache"
"$uv" python install -q 3.8
[[ -x "$venv/bin/python" ]] || "$uv" venv -q -p 3.8 "$venv"

# versions from BOiLS requirements.txt; BOILS_TORCH picks the torch build
# (default CPU; torch==1.7.1+cu110 is BOiLS's own GPU pin)
torch="${BOILS_TORCH:-torch==1.7.1+cpu}"
"$uv" pip install -q -p "$venv/bin/python" \
  --find-links https://download.pytorch.org/whl/torch_stable.html \
  "$torch" "gpytorch==1.4.1" "numpy==1.20.2" "scipy==1.6.2" "tqdm==4.59.0"

"$venv/bin/python" -c "import torch, gpytorch
print('setup-boils-env:', torch.__version__, gpytorch.__version__,
      'cuda', torch.cuda.is_available())"
