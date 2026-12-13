#!/usr/bin/env bash
# run.sh - run the detonator server in the foreground.
#
# This is the one command behind `make start` and the login service.
# Stopping this script (SIGTERM or Ctrl-C) stops the server.
#
# Environment (all optional):
#   PY               python with the server's requirements installed
#   PORT             the server's port (default 8800)
#   DETONATOR_*      the server's own settings (see deto_server/README.md)

set -u
HERE="$(cd "$(dirname "$0")" && pwd)"
PY="${PY:-$HERE/../.venv/bin/python}"
PORT="${PORT:-8800}"
export DETONATOR_DATA_DIR="${DETONATOR_DATA_DIR:-$HOME/.detonator}"
mkdir -p "$DETONATOR_DATA_DIR"

SRV=""

# cleanup: stop the server if it is still running.
# Args: none. Returns: 0.
cleanup() {
  [ -n "$SRV" ] && kill "$SRV" 2>/dev/null
  return 0
}
trap cleanup EXIT
trap 'exit 143' TERM INT

"$PY" -m uvicorn --app-dir "$HERE/py" service.app:app \
  --host 127.0.0.1 --port "$PORT" --log-level warning &
SRV=$!
wait "$SRV"
