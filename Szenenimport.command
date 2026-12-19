#!/bin/bash
set -euo pipefail
export PATH="/opt/homebrew/bin:/usr/local/bin:$PATH"
cd "$(dirname "$0")"
if ! command -v brew >/dev/null; then
    echo "Bitte zuerst Homebrew von https://brew.sh installieren."
    exit 1
fi
missing=()
for tool in python3.11 ffmpeg tesseract; do
    if ! command -v "$tool" >/dev/null; then
        if [[ "$tool" == python3.11 ]]; then missing+=(python@3.11); else missing+=("$tool"); fi
    fi
done
if (( ${#missing[@]} )); then brew install "${missing[@]}"; fi
venv="$HOME/Library/Application Support/CarleCool/scene-venv"
if [[ ! -x "$venv/bin/python" ]]; then python3.11 -m venv "$venv"; fi
if ! cmp -s requirements.txt "$venv/.scene-requirements-v1"; then
    echo "Installiere lokale Videoanalyse. Der erste Start kann mehrere Minuten dauern."
    "$venv/bin/python" -m pip install -r requirements.txt 'open_clip_torch>=3,<4' torch torchvision
    cp requirements.txt "$venv/.scene-requirements-v1"
fi
export OMP_THREAD_LIMIT=1
exec "$venv/bin/python" -m carlecool.scene_mac "$@"
