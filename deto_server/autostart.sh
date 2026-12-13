#!/usr/bin/env bash
# autostart.sh - start the detonator at login, so it is always there.
#
#   autostart.sh install     set it up and start it now
#   autostart.sh uninstall   remove it
#   autostart.sh start|stop  start or stop it (it stays set up)
#   autostart.sh installed   exit 0 if it is set up
#   autostart.sh print       show what install would write
#
# macOS uses a launchd agent, Linux a systemd user unit. Neither needs root.
# Environment: PY, PORT, DETONATOR_DATA_DIR as for run.sh, and
# LABEL / LAUNCH_AGENTS_DIR / UNIT_DIR to move the files (used by tests).

set -u
HERE="$(cd "$(dirname "$0")" && pwd)"
RUN="$HERE/run.sh"
LABEL="${LABEL:-dev.fencio.network-detonator}"
PORT="${PORT:-8800}"
PY="${PY:-$HERE/../.venv/bin/python}"
DATA="${DETONATOR_DATA_DIR:-$HOME/.detonator}"
OS="$(uname -s)"
AGENTS="${LAUNCH_AGENTS_DIR:-$HOME/Library/LaunchAgents}"
PLIST="$AGENTS/$LABEL.plist"
UNITS="${UNIT_DIR:-${XDG_CONFIG_HOME:-$HOME/.config}/systemd/user}"
UNIT="$UNITS/$LABEL.service"
DOMAIN="gui/$(id -u)"
DOCKER="$(command -v docker 2>/dev/null || echo /usr/local/bin/docker)"
DOCKER_DIR="$(dirname "$DOCKER")"
SERVICE_PATH="$DOCKER_DIR:/usr/local/bin:/opt/homebrew/bin:/usr/bin:/bin"

# xml: escape text for a plist.
# Args: $1 text. Returns: 0 (prints the escaped text).
xml() {
  printf '%s' "$1" | sed -e 's/&/\&amp;/g' -e 's/</\&lt;/g' -e 's/>/\&gt;/g'
}

# plist_text: the launchd agent, with the settings run.sh needs. It sets a
# PATH that includes docker's folder, because launchd's own PATH cannot
# find docker.
# Args: none. Returns: 0 (prints the plist).
plist_text() {
  cat <<PLIST
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN"
  "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
  <key>Label</key><string>$LABEL</string>
  <key>ProgramArguments</key><array>
    <string>/bin/bash</string><string>$(xml "$RUN")</string></array>
  <key>EnvironmentVariables</key><dict>
    <key>PATH</key><string>$(xml "$SERVICE_PATH")</string>
    <key>HOME</key><string>$(xml "$HOME")</string>
    <key>PY</key><string>$(xml "$PY")</string>
    <key>PORT</key><string>$PORT</string>
    <key>DETONATOR_DATA_DIR</key><string>$(xml "$DATA")</string>
  </dict>
  <key>RunAtLoad</key><true/>
  <key>KeepAlive</key><true/>
  <key>StandardOutPath</key><string>$(xml "$DATA")/server.log</string>
  <key>StandardErrorPath</key><string>$(xml "$DATA")/server.log</string>
</dict></plist>
PLIST
}

# unit_text: the systemd user unit.
# Args: none. Returns: 0 (prints the unit).
unit_text() {
  cat <<UNIT
[Unit]
Description=Network detonator

[Service]
ExecStart=/bin/bash $RUN
Environment="PATH=$SERVICE_PATH"
Environment="PY=$PY"
Environment="PORT=$PORT"
Environment="DETONATOR_DATA_DIR=$DATA"
Restart=on-failure

[Install]
WantedBy=default.target
UNIT
}

# need_python: refuse to set up a service that could not start.
# Args: none. Returns: 0 if the server's python exists, otherwise 1.
need_python() {
  [ -x "$PY" ] && return 0
  echo "python not found at $PY; run make setup first" >&2
  return 1
}

# action: do one thing to the login service.
# Args: $1 install|uninstall|start|stop|installed|print. Returns: 0 or 1.
action() {
  case "$OS:$1" in
    Darwin:print) plist_text ;;
    Linux:print) unit_text ;;
    Darwin:install)
      need_python || return 1
      mkdir -p "$AGENTS" "$DATA"
      plist_text >"$PLIST"
      launchctl bootout "$DOMAIN/$LABEL" 2>/dev/null
      launchctl bootstrap "$DOMAIN" "$PLIST" ;;
    Darwin:uninstall)
      launchctl bootout "$DOMAIN/$LABEL" 2>/dev/null
      rm -f "$PLIST" ;;
    Darwin:start)
      launchctl print "$DOMAIN/$LABEL" >/dev/null 2>&1 \
        && launchctl kickstart -k "$DOMAIN/$LABEL" \
        || launchctl bootstrap "$DOMAIN" "$PLIST" ;;
    Darwin:stop) launchctl bootout "$DOMAIN/$LABEL" 2>/dev/null; return 0 ;;
    Darwin:installed) [ -f "$PLIST" ] ;;
    Linux:install)
      need_python || return 1
      mkdir -p "$UNITS" "$DATA"
      unit_text >"$UNIT"
      systemctl --user daemon-reload
      systemctl --user enable --now "$LABEL.service" ;;
    Linux:uninstall)
      systemctl --user disable --now "$LABEL.service" 2>/dev/null
      rm -f "$UNIT"
      systemctl --user daemon-reload ;;
    Linux:start) systemctl --user start "$LABEL.service" ;;
    Linux:stop) systemctl --user stop "$LABEL.service" ;;
    Linux:installed) [ -f "$UNIT" ] ;;
    *) echo "autostart is not supported on $OS" >&2; return 3 ;;
  esac
}

action "${1:-}"
