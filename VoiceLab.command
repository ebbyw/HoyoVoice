#!/bin/zsh
# Double-click in Finder. No changes to the live reader's environment.
set -euo pipefail
cd "${0:A:h}"
export PATH="$HOME/.local/bin:/opt/homebrew/bin:$PATH"
export LAB_HOME="$PWD/.voice-lab"
export HF_HOME="$LAB_HOME/huggingface" UV_CACHE_DIR="$LAB_HOME/uv-cache"
export UV_PYTHON_INSTALL_DIR="$LAB_HOME/python" UV_PYTHON_BIN_DIR="$LAB_HOME/bin"
export UV_HTTP_TIMEOUT=120 HF_HUB_DOWNLOAD_TIMEOUT=120 HF_HUB_DISABLE_TELEMETRY=1
export HF_HUB_DISABLE_XET=1 TOKENIZERS_PARALLELISM=false
mkdir -p "$LAB_HOME"
exec > >(tee -a "$LAB_HOME/launch.log") 2>&1
if [[ "$(uname -m)" != arm64 ]]; then
    echo "Voice Lab needs an Apple Silicon Mac." >&2
    exit 1
fi
if ! command -v uv >/dev/null; then
    echo "Install uv from https://docs.astral.sh/uv/ and relaunch Voice Lab." >&2
    exit 1
fi
py="$LAB_HOME/venv/bin/python"
if [[ ! -x "$py" ]]; then
    echo "Preparing a private Python 3.12 environment…"
    uv venv --python 3.12 "$LAB_HOME/venv"
fi
if ! cmp -s voice_lab/requirements-mac.txt "$LAB_HOME/installed.txt"; then
    echo "Installing the audio tools locally…"
    # Remove the unused transformer entry point from earlier preview installs.
    if [[ -d "$LAB_HOME/venv/lib/python3.12/site-packages/spacy_curated_transformers" ]]; then
        uv pip uninstall --python "$py" spacy-curated-transformers
    fi
    uv pip install --python "$py" -r voice_lab/requirements-mac.txt
    cp voice_lab/requirements-mac.txt "$LAB_HOME/installed.txt"
fi
"$py" -u -m voice_lab.prepare
if [[ "${1:-}" == "--setup" ]]; then
    if xcode-select -p >/dev/null 2>&1 && sh voice_lab/mac/build.sh; then
        echo "Setup complete. Open HoyoVoice Lab.app to start."
        exit 0
    fi
    echo "Setup complete. Open VoiceLab.command to start."
    exit 0
fi
export HF_HUB_OFFLINE=1
exec "$py" -u -m voice_lab "$@"
