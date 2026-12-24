#!/bin/sh
# Start MyTV on Linux or macOS.
cd "$(dirname "$0")" || exit 1
if [ ! -f .venv/ready ]; then
  echo "Setting up MyTV. This happens once and downloads about 100 MB."
  python3 -m venv .venv && .venv/bin/pip install --disable-pip-version-check -r requirements.txt && touch .venv/ready || exit 1
fi
exec .venv/bin/python run.py "$@"
