#!/usr/bin/env bash
#
# The one command. Starts Vademecum on this Mac and nothing else:
#
#   ./scripts/dev.sh            backend + web app, ready to use
#   ./scripts/dev.sh --personal original single-owner workspace, never a program directory
#   ./scripts/dev.sh --check    set everything up, prove /health answers, exit
#   ./scripts/dev.sh --api-only backend only
#   ./scripts/dev.sh --pilot    disposable resident and director demo
#   ./scripts/dev.sh --library  persistent, director-only local library
#   ./scripts/dev.sh --library --inventory FOLDER  count files without reading contents
#   ./scripts/dev.sh --rehearse verify 150 synthetic residents on loopback
#
# It creates the Python virtualenv and installs node modules the first time,
# applies any outstanding migrations, waits until /health actually answers, and
# only then starts the web app. If a step fails it stops and says which.

set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
API_DIR="$ROOT/apps/api"
WEB_DIR="$ROOT/apps/web"
VENV="$API_DIR/.venv"

API_HOST="${VADEMECUM_HOST:-127.0.0.1}"
API_PORT="${VADEMECUM_PORT:-8765}"
WEB_PORT="${VADEMECUM_WEB_PORT:-5173}"

MODE="full"
PERSONAL=false
usage() {
  echo "usage: $0 [--personal] [--check|--api-only] | --pilot | --library [--help] | --rehearse"
  echo "  --personal   Open one learner's existing local workspace."
  echo "  --pilot      Try the resident and director desks with temporary data."
  echo "  --library    Prepare a separate director library on this computer."
  echo "  --rehearse   Run the synthetic 150-resident rehearsal."
}
if [ "${1:-}" = "--personal" ]; then
  PERSONAL=true
  shift
  case "${1:-}" in
    ""|--check|--api-only|--help|-h) ;;
    *) usage >&2; exit 64 ;;
  esac
fi
case "${1:-}" in
  --check) MODE="check" ;;
  --api-only) MODE="api" ;;
  --pilot) MODE="pilot" ;;
  --library) MODE="library"; shift ;;
  --rehearse) MODE="rehearse" ;;
  --help|-h) usage; exit 0 ;;
  "") ;;
  *) usage >&2; exit 64 ;;
esac
if [ "$MODE" != "library" ] && [ "$#" -gt 1 ]; then
  usage >&2
  exit 64
fi

say() { printf '\033[1m==>\033[0m %s\n' "$*"; }
die() { printf '\033[1;31m==> %s\033[0m\n' "$*" >&2; exit 1; }

find_node() {
  if command -v node >/dev/null 2>&1; then
    command -v node
    return 0
  fi
  for candidate in /opt/homebrew/bin/node /usr/local/bin/node; do
    if [ -x "$candidate" ]; then
      echo "$candidate"
      return 0
    fi
  done
  return 1
}

find_npm() {
  if command -v npm >/dev/null 2>&1; then
    command -v npm
    return 0
  fi
  for candidate in /opt/homebrew/bin/npm /usr/local/bin/npm; do
    if [ -x "$candidate" ]; then
      echo "$candidate"
      return 0
    fi
  done
  return 1
}

find_python() {
  for candidate in python3.13 python3.12 python3; do
    if command -v "$candidate" >/dev/null 2>&1; then
      if "$candidate" -c 'import sys; sys.exit(0 if sys.version_info >= (3, 12) else 1)'; then
        command -v "$candidate"
        return 0
      fi
    fi
  done
  return 1
}

# Wait until either of two children stops. `wait -n` is Bash 4.3 and macOS ships
# Bash 3.2, so poll instead: return as soon as one child is gone and leave the
# survivor running for the EXIT trap to stop.
supervise() {
  while kill -0 "$1" 2>/dev/null && kill -0 "$2" 2>/dev/null; do
    sleep 1
  done
}

# --- backend -----------------------------------------------------------------

if [ ! -x "$VENV/bin/python" ]; then
  PYTHON="$(find_python)" || die "Python 3.12 or newer is required and was not found on PATH."
  say "Creating the virtualenv with $PYTHON"
  "$PYTHON" -m venv "$VENV"
  # `python -m pip`, never the console script: pip bakes an absolute
  # interpreter path into .venv/bin/* at install time, which breaks the moment
  # the checkout moves (ADR 0005).
  "$VENV/bin/python" -m pip install --quiet --upgrade pip
  "$VENV/bin/python" -m pip install --quiet -e "$API_DIR[dev]"
  # The MCP server (scripts/mcp.sh) shares this virtualenv. Installed here so
  # a fresh checkout has it; mcp.sh installs it into an older venv on demand.
  "$VENV/bin/python" -m pip install --quiet -e "$ROOT/apps/mcp"
fi

# An existing virtualenv may be an editable install from a different checkout
# of Vademecum. In that case the interpreter exists, but `python -m vademecum`
# resolves to the old absolute path and fails after the checkout moves. Rebind
# both editable packages to this checkout before starting the server.
if ! VDM_API_DIR="$API_DIR" "$VENV/bin/python" -c 'from pathlib import Path; import importlib.util, os, sys; expected = Path(os.environ["VDM_API_DIR"]).resolve() / "src" / "vademecum" / "__init__.py"; spec = importlib.util.find_spec("vademecum"); sys.exit(0 if spec is not None and spec.origin is not None and Path(spec.origin).resolve() == expected else 1)' >/dev/null 2>&1 \
  || ! VDM_MCP_DIR="$ROOT/apps/mcp" "$VENV/bin/python" -c 'from pathlib import Path; import importlib.util, os, sys; expected = Path(os.environ["VDM_MCP_DIR"]).resolve() / "src" / "vademecum_mcp" / "__init__.py"; spec = importlib.util.find_spec("vademecum_mcp"); sys.exit(0 if spec is not None and spec.origin is not None and Path(spec.origin).resolve() == expected else 1)' >/dev/null 2>&1; then
  say "Rebinding editable packages to this checkout"
  "$VENV/bin/python" -m pip install --quiet -e "$API_DIR[dev]"
  "$VENV/bin/python" -m pip install --quiet -e "$ROOT/apps/mcp"
fi

# Read the same settings file as the server. Never override a program configuration
# with single-owner defaults or point the personal desk at an existing listener.
if [ "$PERSONAL" = true ]; then
  ports="$(cd "$API_DIR" && "$VENV/bin/python" - <<'PY'
import socket
from vademecum.config import ConfigError, check_pilot_directory, get_settings

settings = get_settings()
if settings.pilot_enabled or settings.tenancy != "single" or settings.sync_role_name != "domi":
    raise SystemExit("Personal use requires the single-owner source computer. Check the workspace settings.")
try:
    settings.check_bind()
    check_pilot_directory(settings.resolve_data_dir(), False)
except ConfigError as exc:
    raise SystemExit(str(exc)) from None
with socket.socket() as probe:
    try:
        probe.bind((settings.host, settings.port))
    except OSError:
        raise SystemExit("The personal API port is already in use. Open the running workspace or choose another port.")
print(f"{settings.port} {settings.web_port}")
PY
)" || die "Personal workspace was not started."
  read -r API_PORT WEB_PORT <<< "$ports"
  export VADEMECUM_PORT="$API_PORT" VADEMECUM_WEB_PORT="$WEB_PORT"
  export VDM_PERSONAL_DESK=1
  say "Vademecum Personal — one learner on this computer"
fi

# --- web ---------------------------------------------------------------------

if [ "$MODE" = "rehearse" ]; then
  exec "$VENV/bin/python" "$ROOT/scripts/pilot_demo.py" --rehearse
fi

if [ "$MODE" = "library" ] && [ "$#" -gt 0 ]; then
  # Folder imports need only Python. Resolve relative input paths from the caller.
  PYTHONPATH="$ROOT${PYTHONPATH:+:$PYTHONPATH}" exec "$VENV/bin/python" -m scripts.director_library "$@"
fi

VAD_NODE_BIN=""
VAD_NPM_BIN=""
if [ "$MODE" = "full" ] || [ "$MODE" = "pilot" ] || [ "$MODE" = "library" ]; then
  VAD_NODE_BIN="$(find_node || true)"
  VAD_NPM_BIN="$(find_npm || true)"
  [ -n "$VAD_NODE_BIN" ] || die "Node.js is required for the web app and was not found on PATH, /opt/homebrew/bin, or /usr/local/bin."
  # Both npm and the Vite launcher use /usr/bin/env node. Include Homebrew's
  # resolved directory even in shells that started with a minimal PATH.
  export PATH="$(dirname "$VAD_NODE_BIN"):$PATH"
fi

# The launcher runs Vite's own binary, so that is what has to be present: a
# node_modules directory left half-installed would otherwise look ready.
if { [ "$MODE" = "full" ] || [ "$MODE" = "pilot" ] || [ "$MODE" = "library" ]; } && [ ! -x "$WEB_DIR/node_modules/.bin/vite" ]; then
  [ -n "$VAD_NPM_BIN" ] || die "npm is required to install the web app dependencies and was not found on PATH, /opt/homebrew/bin, or /usr/local/bin."
  say "Installing node modules"
  (cd "$WEB_DIR" && "$VAD_NPM_BIN" install --no-audit --no-fund)
fi

if [ "$MODE" = "pilot" ] || [ "$MODE" = "library" ]; then
  [ -n "$VAD_NPM_BIN" ] || die "npm is required to build the pilot desk."
  (cd "$WEB_DIR" && "$VAD_NPM_BIN" run build)
  if [ "$MODE" = "library" ]; then
    cd "$ROOT"
    exec "$VENV/bin/python" -m scripts.director_library
  fi
  exec "$VENV/bin/python" "$ROOT/scripts/pilot_demo.py"
fi

# --- run ---------------------------------------------------------------------

API_PID=""
WEB_PID=""
cleanup() {
  [ -n "$API_PID" ] && kill "$API_PID" 2>/dev/null || true
  [ -n "$WEB_PID" ] && kill "$WEB_PID" 2>/dev/null || true
}
trap cleanup EXIT INT TERM

say "Starting the local API on http://$API_HOST:$API_PORT"
# `exec` so that $! is the server itself. Without it the recorded pid is the
# subshell wrapping the cd, and `kill` on that wrapper leaves the server it
# started running and still holding the port.
(cd "$API_DIR" && exec "$VENV/bin/python" -m vademecum) &
API_PID=$!

say "Waiting for /health"
for attempt in $(seq 1 60); do
  if curl -fsS "http://$API_HOST:$API_PORT/api/health" >/dev/null 2>&1; then
    break
  fi
  if ! kill -0 "$API_PID" 2>/dev/null; then
    die "The API stopped while starting. Its error is above."
  fi
  if [ "$attempt" -eq 60 ]; then
    die "The API did not answer /health within 30 seconds."
  fi
  sleep 0.5
done

health="$(curl -fsS "http://$API_HOST:$API_PORT/api/health")"
if [ "$PERSONAL" = true ]; then
  "$VENV/bin/python" -c 'import json, sys
profile = json.load(sys.stdin)
sys.exit(0 if profile.get("tenancy") == "single" and profile.get("pilot_enabled") is False and profile.get("behind_gateway") is False else 1)' <<< "$health" \
    || die "The API did not identify itself as a personal workspace."
fi
printf '%s\n' "$health"

if [ "$MODE" = "check" ]; then
  say "Everything is in place."
  exit 0
fi

if [ "$MODE" = "api" ]; then
  say "API only. Ctrl-C to stop."
  wait "$API_PID"
  exit 0
fi

say "Starting the web app on http://127.0.0.1:$WEB_PORT"
(cd "$WEB_DIR" && exec "$WEB_DIR/node_modules/.bin/vite" --port "$WEB_PORT") &
WEB_PID=$!

say "Open http://127.0.0.1:$WEB_PORT — Ctrl-C to stop both."
supervise "$API_PID" "$WEB_PID"
die "One of the two processes stopped. See the output above."
