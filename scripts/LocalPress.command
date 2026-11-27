#!/bin/zsh
cd "$(dirname "$0")/.." || exit 1
export PYTHONPATH="$(pwd)/src${PYTHONPATH:+:$PYTHONPATH}"

if [ -x "/opt/homebrew/bin/python3.12" ]; then
  PY="/opt/homebrew/bin/python3.12"
elif [ -x "/opt/homebrew/bin/python3.14" ]; then
  PY="/opt/homebrew/bin/python3.14"
else
  PY="$(command -v python3)"
fi

echo "Starting LocalPress with $PY..."
exec "$PY" -m localpress ui
