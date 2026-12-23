#!/usr/bin/env sh
set -eu

# Run through `sh start-docker.sh` on bind-mounted Windows/WSL paths; that does
# not depend on the executable bit being preserved by the mount.
BASE_DIR=$(CDPATH= cd -- "$(dirname "$0")" && pwd)

# Open WebUI commonly occupies 7555. Override PORT when another port is needed.
export PORT=${PORT:-7556}
export TANK_USE_VENV=${TANK_USE_VENV:-1}
export TANK_PIP_SYNC=${TANK_PIP_SYNC:-1}
export TANK_PIP_SYNC_STRICT=${TANK_PIP_SYNC_STRICT:-0}
export TANK_PROVIDER_HOT_RELOAD=${TANK_PROVIDER_HOT_RELOAD:-1}

# OS packages are separate from Python requirements. Keep this opt-in because
# apt requires root and installing on every container start is slow.
if [ "${TANK_INSTALL_NANO:-0}" = "1" ] && command -v apt-get >/dev/null 2>&1; then
  if [ "$(id -u)" -eq 0 ] && ! command -v nano >/dev/null 2>&1; then
    apt-get update
    DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends nano
    rm -rf /var/lib/apt/lists/*
  fi
fi

exec sh "$BASE_DIR/start.sh"
