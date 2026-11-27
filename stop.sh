#!/usr/bin/env bash
# Stop mondocraft. Note: the unlocked API key lives in server memory, so you
# unlock it again (Options) after the next start.
# Every path ends its output with a date and time stamp.
trap 'date "+%Y-%m-%d %H:%M:%S"' EXIT
cd "$(dirname "$(readlink -f "$0")")" || exit 1
PORT="${PORT:-$(python3 -c 'import json
from pathlib import Path
try: print(int(json.loads(Path("config.json").read_text()).get("listen_port", 8765)))
except (OSError, ValueError, TypeError): print(8765)')}"

# The mondocraft server.py listening on PORT, found by its port when the pid file has lost it.
# lsof works on macOS and most Linux systems; fuser (psmisc) is the Linux fallback.
port_pid() {
  local p pids=
  if command -v lsof >/dev/null 2>&1; then
    pids="$(lsof -nP -iTCP:"$PORT" -sTCP:LISTEN -t 2>/dev/null)"
  fi
  if [ -z "$pids" ] && command -v fuser >/dev/null 2>&1 && [ "$(uname)" = Linux ]; then
    pids="$(fuser -n tcp "$PORT" 2>/dev/null)"
  fi
  for p in $pids; do
    ps -o command= -p "$p" 2>/dev/null | grep -q 'server\.py' && { echo "$p"; return 0; }
  done
  return 1
}

# Running: the process exists and has not exited (an exited child its parent has not collected yet is a zombie, "Z").
alive() { local s; s="$(ps -o stat= -p "$1" 2>/dev/null)"; [ -n "$s" ] && [ "${s#Z}" = "$s" ]; }

PID=
if [ -f mondocraft.pid ] && kill -0 "$(cat mondocraft.pid)" 2>/dev/null; then
  PID="$(cat mondocraft.pid)"
else
  PID="$(port_pid)"
fi
rm -f mondocraft.pid
if [ -z "$PID" ]; then
  echo "mondocraft is not running."
  exit 0
fi
kill "$PID"
# Return once it has exited and freed its port, so a start right after this one does not find the port taken.
while alive "$PID"; do sleep 0.1; done
echo "mondocraft stopped."
