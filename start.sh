#!/usr/bin/env sh
# FabLens one-command launcher for macOS/Linux
cd "$(dirname "$0")" || exit 1
for py in python3.12 python3.11 python3 python; do
  if command -v "$py" >/dev/null 2>&1; then exec "$py" start.py "$@"; fi
done
echo "Python 3.11 or 3.12 is required: https://www.python.org/downloads/" >&2
exit 1
