#!/usr/bin/env bash
# Natural podcast voices, made on this computer (ADRs 0027 and 0046): Kokoro, an open
# speech model, and the American pronouncing dictionary its voices were trained with
# (misaki). Both are Apache 2.0. No account, no key; nothing is sent.
#
# One-time setup: installs the packages into Vademecum's environment and downloads the
# model (about 325 MB), the voices (about 28 MB) and the dictionary (about 6 MB) into the
# data directory's voices/ folder. Every file is checked against its SHA-256 digest.
# Restart Vademecum afterwards.
#
#   ./scripts/voices.sh            install (safe to run again)
#   ./scripts/voices.sh remove     delete those files; your own word list stays
#
# VADEMECUM_VOICES_DIR   another folder for the files
# VADEMECUM_PYTHON       another environment, with Vademecum's "voices" extra already in it
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
PYTHON="${VADEMECUM_PYTHON:-$ROOT/apps/api/.venv/bin/python}"
DATA="${VADEMECUM_DATA_DIR:-$HOME/Library/Application Support/Vademecum}"
VOICES="${VADEMECUM_VOICES_DIR:-$DATA/voices}"
KOKORO="https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.0"
MISAKI="https://raw.githubusercontent.com/hexgrad/misaki/fba1236595f2d2bf21d414ba6e57d25256afada3/misaki/data"
FILES=(
  "$KOKORO/kokoro-v1.0.onnx 7d5df8ecf7d4b1878015a32686053fd0eebe2bc377234608764cc0ef3636a6c5"
  "$KOKORO/voices-v1.0.bin bca610b8308e8d99f32e6fe4197e7ec01679264efed0cac9140fe9c29f1fbf7d"
  "$MISAKI/us_gold.json dc414872a49a28ae6c141463d502fd945f3b2fde040484fdc47d00cc4612686f"
  "$MISAKI/us_silver.json de8f67be911bb6c659187b4a65fd966b6a30e56350e0f790d763210b053ac475"
)

if [ "${1:-}" = "remove" ]; then
  for entry in "${FILES[@]}"; do
    address="${entry% *}"
    rm -f "$VOICES/${address##*/}"
  done
  rm -rf "$VOICES/espeak-ng-data"
  echo "Removed the voices from $VOICES. Restart Vademecum."
  exit 0
fi

[ -x "$PYTHON" ] || { echo "Vademecum's environment is missing at $PYTHON" >&2; exit 1; }
if [ -z "${VADEMECUM_PYTHON:-}" ]; then
  echo "Installing the speech packages into Vademecum's environment…"
  "$PYTHON" -m pip install --quiet -e "$ROOT/apps/api[voices]"
fi

digest() {
  if command -v sha256sum >/dev/null; then sha256sum "$1"; else shasum -a 256 "$1"; fi | cut -d' ' -f1
}

mkdir -p "$VOICES"
for entry in "${FILES[@]}"; do
  address="${entry% *}" expected="${entry##* }" name="$(basename "${entry% *}")"
  target="$VOICES/$name"
  if [ -f "$target" ] && [ "$(digest "$target")" = "$expected" ]; then
    echo "$name: already here"
    continue
  fi
  echo "Downloading ${name}…"
  if [ -t 2 ]; then how=--progress-bar; else how=--no-progress-meter; fi
  curl -fL "$how" -o "$target.partial" "$address"
  if [ "$(digest "$target.partial")" != "$expected" ]; then
    rm -f "$target.partial"
    echo "$name did not match its published digest and was not installed." >&2
    exit 1
  fi
  mv "$target.partial" "$target"
done

# espeak keeps its data path in a short buffer: a copy at this short path works
# where the package's own, deep in the environment, may not.
DATA_SRC="$("$PYTHON" -c 'import espeakng_loader; print(espeakng_loader.get_data_path())')"
rm -rf "$VOICES/espeak-ng-data"
cp -R "$DATA_SRC" "$VOICES/espeak-ng-data"

"$PYTHON" - "$VOICES" <<'PY'
import sys, tempfile
from pathlib import Path
from vademecum.model import speech
voices = Path(sys.argv[1])
assert speech.ready(voices), "the files are not all in place"
with tempfile.TemporaryDirectory() as scratch:
    lines = [{"speaker": "A", "text": "The voices are ready."}, {"speaker": "B", "text": "Both of them."}]
    speech.read_aloud(voices, {"lines": lines, "pronunciations": []}, Path(scratch) / "check.mp3")
print("Both podcast voices work on this computer.")
PY
echo "Done. Restart Vademecum the way you usually start it."
