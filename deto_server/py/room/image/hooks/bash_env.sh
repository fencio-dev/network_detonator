# Sourced by every non-interactive bash in the room: trace commands to fd 9.
if [ -z "$ROOM_XTRACE_ON" ]; then
  export ROOM_XTRACE_ON=1
fi
exec 9>>/tmp/room-xtrace.log
BASH_XTRACEFD=9
set -x
