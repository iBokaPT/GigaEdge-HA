#!/usr/bin/env bash
# Generate a microphone-free Russian test fixture on macOS.
set -euo pipefail
cd "$(dirname "$0")/.."
mkdir -p .local
say -v Milena --data-format=LEI16@16000 -o .local/phrase.wav 'Выключи свет на кухне'
say -v Milena -r 155 --data-format=LEI16@16000 -o .local/activation.wav "${1:-Гига ёж}."
python3 - <<'PY'
from pathlib import Path
import wave

root = Path(".local")
with wave.open(str(root / "activation.wav")) as wake, wave.open(str(root / "phrase.wav")) as phrase:
    with wave.open(str(root / "wake-command.wav"), "wb") as result:
        result.setparams(phrase.getparams())
        result.writeframes(bytes(16000) + wake.readframes(wake.getnframes()) + bytes(9600)
                           + phrase.readframes(phrase.getnframes()) + bytes(32000))
PY
