#!/bin/zsh
set -euo pipefail
cd "${0:A:h}"
export HF_HOME="$PWD/.voice-lab/huggingface" HF_HUB_OFFLINE=1 HF_HUB_DISABLE_TELEMETRY=1
export TOKENIZERS_PARALLELISM=false
py=".voice-lab/venv/bin/python"
if [[ ! -x "$py" ]]; then
    echo "Run SetupVoiceLab.command first."
    exit 1
fi
"$py" -u -m voice_lab.benchmark "$@"
