#!/bin/zsh
set -euo pipefail

cd "$(dirname "$0")"
export PYTHONPATH="$(pwd)/src${PYTHONPATH:+:$PYTHONPATH}"

if [ -x "/opt/homebrew/bin/python3.12" ]; then
  PY="/opt/homebrew/bin/python3.12"
elif [ -x "/opt/homebrew/bin/python3.14" ]; then
  PY="/opt/homebrew/bin/python3.14"
else
  PY="$(command -v python3)"
fi

if [ "$#" -eq 0 ]; then
  exec "$PY" -m localpress ui
else
  exec "$PY" -m localpress "$@"
fi
