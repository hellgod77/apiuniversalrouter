#!/usr/bin/env sh
set -eu
BASE_DIR=$(CDPATH= cd -- "$(dirname "$0")" && pwd)
cd "$BASE_DIR"

PYTHON_BIN=${TANK_PYTHON:-python3}
USE_VENV=${TANK_USE_VENV:-1}
VENV_DIR=${TANK_VENV_DIR:-$BASE_DIR/.venv}

if [ "$USE_VENV" != "0" ]; then
  if [ ! -x "$VENV_DIR/bin/python" ]; then
    echo "Tank launcher: creating local Python environment at $VENV_DIR."
    if ! "$PYTHON_BIN" -m venv "$VENV_DIR"; then
      echo "Tank launcher: unable to create the local environment." >&2
      echo "Debian/Ubuntu: apt-get update && apt-get install -y python3-venv" >&2
      exit 1
    fi
  fi
  PYTHON_BIN="$VENV_DIR/bin/python"
fi

exec "$PYTHON_BIN" launcher.py
