#!/usr/bin/env bash
# Start mondocraft in the background and print its URL. PORT overrides the port saved in Options.
# Every path ends its output with a date and time stamp.
trap 'date "+%Y-%m-%d %H:%M:%S"' EXIT
cd "$(dirname "$(readlink -f "$0")")" || exit 1
PORT="${PORT:-$(python3 -c 'import json
from pathlib import Path
try: print(int(json.loads(Path("config.json").read_text()).get("listen_port", 8765)))
except (OSError, ValueError, TypeError): print(8765)')}"
URL="http://127.0.0.1:${PORT}"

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

if [ -f mondocraft.pid ] && kill -0 "$(cat mondocraft.pid)" 2>/dev/null; then
  echo "mondocraft is already running (pid $(cat mondocraft.pid))."
  echo "Open: $URL"
  exit 0
fi
# A server already answering without a pid file (one an earlier start gave up on) is adopted, not started twice.
if PID="$(port_pid)"; then
  echo "$PID" > mondocraft.pid
  echo "mondocraft is already running (pid $PID)."
  echo "Open: $URL"
  exit 0
fi

# The project's .venv (see README setup) has spaCy for the remix styles; without it, the system python3 runs.
PY=python3
[ -x .venv/bin/python3 ] && PY=.venv/bin/python3
nohup "$PY" server.py --port "$PORT" > mondocraft.log 2>&1 &
PID=$!
echo "$PID" > mondocraft.pid

# The server opens its port after loading the history, which checks every output file: on a drive mounted from
# Windows that takes a while. Wait for as long as the server process is alive; it exits on a real failure.
WAITED=
while kill -0 "$PID" 2>/dev/null; do
  if curl -fs --max-time 2 "$URL/api/batches" >/dev/null 2>&1; then
    echo "mondocraft is running (pid $PID)."
    echo "Open: $URL"
    # The server looks (free, public pages) for Seedream 5.0 Pro Sequential and 4k; wait briefly for its answer.
    for _ in $(seq 1 25); do
      UP="$(curl -fs --max-time 2 "$URL/api/upcoming" 2>/dev/null)"
      case "$UP" in *'"done": true'*) break ;; esac
      sleep 0.4
    done
    python3 -c 'import json,sys
d=json.loads(sys.argv[1] or "{}")
for n in d.get("notes", []): print("  >>", n)' "$UP" 2>/dev/null
    exit 0
  fi
  if [ -z "$WAITED" ] && [ "$SECONDS" -ge 5 ]; then
    echo "mondocraft is loading its history (pid $PID)…"
    WAITED=1
  fi
  sleep 0.3
done

echo "mondocraft failed to start. Last log lines:" >&2
tail -n 15 mondocraft.log >&2
rm -f mondocraft.pid
exit 1
