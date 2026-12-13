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
#
# Without DETONATOR_TOKEN, the token `make setup TOKEN=...` saved in
# <data dir>/token is used.

set -u
HERE="$(cd "$(dirname "$0")" && pwd)"
PY="${PY:-$HERE/../.venv/bin/python}"
PORT="${PORT:-8800}"
export DETONATOR_DATA_DIR="${DETONATOR_DATA_DIR:-$HOME/.detonator}"
mkdir -p "$DETONATOR_DATA_DIR"

# a saved token that cannot be read must not leave the server open
TOKEN_FILE="$DETONATOR_DATA_DIR/token"
if [ -z "${DETONATOR_TOKEN:-}" ] && [ -e "$TOKEN_FILE" ]; then
  DETONATOR_TOKEN="$(cat "$TOKEN_FILE")" || exit 1
  if [ -z "$DETONATOR_TOKEN" ]; then
    echo "$TOKEN_FILE is empty; delete it to run without a token" >&2
    exit 1
  fi
  export DETONATOR_TOKEN
fi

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
