#!/usr/bin/env bash
# Stop mondocraft. Note: the unlocked API key lives in server memory, so you
# unlock it again (Options) after the next start.
# Every path ends its output with a date and time stamp.
trap 'date "+%Y-%m-%d %H:%M:%S"' EXIT
cd "$(dirname "$(readlink -f "$0")")" || exit 1
if [ -f mondocraft.pid ] && kill -0 "$(cat mondocraft.pid)" 2>/dev/null; then
  kill "$(cat mondocraft.pid)"
  rm -f mondocraft.pid
  echo "mondocraft stopped."
else
  rm -f mondocraft.pid
  echo "mondocraft is not running."
fi
