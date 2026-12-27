#!/usr/bin/env bash
# Vademecum's hosted copy, in a virtual machine on this Mac. Run it alone to see the commands.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
PYTHON="$ROOT/apps/api/.venv/bin/python"
[ -x "$PYTHON" ] || { echo "No virtualenv yet. Run ./scripts/dev.sh --check first." >&2; exit 1; }
cd "$ROOT"
# The virtualenv may have been made for another checkout. The code is always this one's.
export PYTHONPATH="$ROOT/apps/api/src:$ROOT/apps/mcp/src"
exec "$PYTHON" -m scripts.host "$@"
