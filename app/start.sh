#!/usr/bin/env bash
# Start BillPay Review.
#   ./start.sh <data_folder> [--no-serve] [--no-browser] [--port N]
# The first run creates .venv in the repository root and installs app/requirements.txt
# (needs network, once).
set -eu

APP_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
VENV="$(dirname "$APP_DIR")/.venv"   # one virtualenv, in the repository root
DONE_MARK="$VENV/.install-complete"

if [ "$#" -lt 1 ]; then
  echo "usage: ./start.sh <data_folder> [--no-serve] [--no-browser] [--port N]" >&2
  exit 2
fi

# 1. Find Python 3.9 or newer.
PY=""
for candidate in python3 python3.13 python3.12 python3.11 python3.10 python3.9; do
  if command -v "$candidate" >/dev/null 2>&1 &&
     "$candidate" -c 'import sys; sys.exit(0 if sys.version_info >= (3, 9) else 1)' 2>/dev/null; then
    PY="$candidate"
    break
  fi
done
if [ -z "$PY" ]; then
  echo "error: Python 3.9 or newer is required, but none was found (tried python3 and python3.9 to python3.13)." >&2
  exit 1
fi

# 2. Create .venv and install dependencies. The mark file is written only after the
#    install succeeds, so a half-finished install is retried on the next run.
WANTED="$(cksum < "$APP_DIR/requirements.txt" | cut -d' ' -f1,2)"
if [ ! -f "$DONE_MARK" ] || [ "$(cat "$DONE_MARK")" != "$WANTED" ]; then
  echo "Installing dependencies (needs network, first run only)..."
  if [ ! -x "$VENV/bin/python" ]; then
    "$PY" -m venv "$VENV"
  fi
  "$VENV/bin/python" -m pip install --quiet --disable-pip-version-check -r "$APP_DIR/requirements.txt"
  printf '%s\n' "$WANTED" > "$DONE_MARK"
fi

# 3. Run. The data folder is relative to where you called this script.
exec "$VENV/bin/python" "$APP_DIR/run.py" "$@"
