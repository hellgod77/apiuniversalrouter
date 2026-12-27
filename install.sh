#!/usr/bin/env bash
set -Eeuo pipefail

RELEASE_TAG="17.0.0-beta.3"
ARCHIVE=""
INSTALL_DIR="${TANK_INSTALL_DIR:-/opt/4my-model-router-${RELEASE_TAG}}"
SERVICE_NAME="${TANK_SERVICE_NAME:-4my-model-router-${RELEASE_TAG}}"
PORT_VALUE="${TANK_PORT:-8767}"
BASE_PATH_VALUE="${TANK_BASE_PATH:-}"

usage() {
  cat <<EOF
Install 4My Model Router ${RELEASE_TAG} on Debian/Ubuntu or RHEL/CentOS.
Usage: sudo bash install.sh --archive FILE [--port N] [--install-dir PATH] [--service NAME]
       TANK_RELEASE_URL=https://private-host/release.zip sudo -E bash install.sh
The script installs into a versioned directory and keeps runtime data in /var/lib.
It never migrates or deletes an existing database.
EOF
}

while (($#)); do
  case "$1" in
    --archive) ARCHIVE="$2"; shift 2 ;;
    --port) PORT_VALUE="$2"; shift 2 ;;
    --install-dir) INSTALL_DIR="$2"; shift 2 ;;
    --service) SERVICE_NAME="$2"; shift 2 ;;
    --base-path) BASE_PATH_VALUE="$2"; shift 2 ;;
    -h|--help) usage; exit 0 ;;
    *) echo "Unknown option: $1" >&2; usage >&2; exit 2 ;;
  esac
done

[[ "${EUID}" -eq 0 ]] || { echo "Run this installer as root." >&2; exit 1; }
[[ "$INSTALL_DIR" == /opt/* && "$INSTALL_DIR" != *".."* ]] || { echo "Install path must be a versioned directory under /opt." >&2; exit 2; }
[[ "$PORT_VALUE" =~ ^[0-9]{1,5}$ ]] && ((PORT_VALUE > 0 && PORT_VALUE < 65536)) || { echo "Invalid port." >&2; exit 2; }
[[ "$SERVICE_NAME" =~ ^[A-Za-z0-9_.-]+$ && "$INSTALL_DIR" =~ ^/opt/[A-Za-z0-9._/-]+$ ]] || { echo "Unsafe service or installation path";exit 2; }
[[ ! -e "/etc/systemd/system/$SERVICE_NAME.service" ]] || { echo "Existing service. Use update.py or choose a separate service name.";exit 2; }
command -v python3 >/dev/null || { echo "Install Python 3 first." >&2; exit 1; }
command -v unzip >/dev/null || { echo "Install unzip first." >&2; exit 1; }

TMP="$(mktemp -d /tmp/tank-router-install.XXXXXX)"
cleanup() { rm -rf -- "$TMP"; }
trap cleanup EXIT

if [[ -z "$ARCHIVE" ]]; then
  [[ -n "${TANK_RELEASE_URL:-}" ]] || { echo "Set TANK_RELEASE_URL or pass --archive." >&2; exit 2; }
  command -v curl >/dev/null || { echo "Install curl first." >&2; exit 1; }
  CURL_ARGS=(--fail --location --silent --show-error)
  [[ -n "${TANK_RELEASE_TOKEN:-}" ]] && CURL_ARGS+=(--header "Authorization: Bearer ${TANK_RELEASE_TOKEN}")
  curl "${CURL_ARGS[@]}" "$TANK_RELEASE_URL" --output "$TMP/release.zip"
  ARCHIVE="$TMP/release.zip"
fi
[[ -f "$ARCHIVE" ]] || { echo "Release ZIP not found: $ARCHIVE" >&2; exit 1; }
unzip -q "$ARCHIVE" -d "$TMP/unpacked"
SOURCE="$TMP/unpacked"
if [[ ! -f "$SOURCE/image.py" ]]; then
  mapfile -t roots < <(find "$TMP/unpacked" -mindepth 1 -maxdepth 2 -type f -name image.py -printf '%h\n' | head -n 1)
  ((${#roots[@]})) || { echo "ZIP does not contain the router application." >&2; exit 1; }
  SOURCE="${roots[0]}"
fi
[[ -f "$SOURCE/requirements.txt" && -f "$SOURCE/control_plane/app.py" ]] || { echo "Release archive is incomplete." >&2; exit 1; }
[[ ! -e "$INSTALL_DIR" ]] || { echo "Install path already exists; choose a new versioned path. No files were changed." >&2; exit 1; }

DATA_DIR="${TANK_DATA_DIR:-/var/lib/${SERVICE_NAME}}"
mkdir -p -- "$(dirname "$INSTALL_DIR")" "$DATA_DIR"
chmod 700 "$DATA_DIR"
STAGE="${INSTALL_DIR}.installing"
[[ ! -e "$STAGE" ]] || { echo "Staging path already exists: $STAGE. Remove it manually after checking it." >&2; exit 1; }
mkdir -p "$STAGE"
cp -a "$SOURCE/." "$STAGE/"
"${TANK_PYTHON:-python3}" -m venv "$STAGE/.venv"
"$STAGE/.venv/bin/pip" install --disable-pip-version-check -r "$STAGE/requirements.txt"
mv -- "$STAGE" "$INSTALL_DIR"
# Refresh venv console entry points after the staging directory moves.
"$INSTALL_DIR/.venv/bin/python" - "$STAGE" "$INSTALL_DIR" <<'PY'
from pathlib import Path
import sys
old,new=sys.argv[1:]
for path in (Path(new)/'.venv/bin').iterdir():
    if path.is_symlink() or not path.is_file():continue
    raw=path.read_bytes()
    if raw.startswith(b'#!') or path.name.startswith('activate'):
        path.write_bytes(raw.replace(old.encode(),new.encode()))
PY
chmod 700 "$INSTALL_DIR"

cat >"/etc/systemd/system/${SERVICE_NAME}.service" <<EOF
[Unit]
Description=4My Model Router ${RELEASE_TAG}
After=network-online.target
Wants=network-online.target

[Service]
Type=simple
User=root
Group=root
WorkingDirectory=${INSTALL_DIR}
Environment=TANK_LOCAL_AUDIO_DATA_ROOT=${DATA_DIR}/audio
Environment=TANK_LOCAL_AUDIO_SHARED_RUNTIME=${DATA_DIR}/audio-runtime
Environment=TANK_LOCAL_SERVICE_RUNTIME_ROOT=${DATA_DIR}/services
Environment=TANK_SERVICE_UNIT=${SERVICE_NAME}.service
Environment=PORT=${PORT_VALUE}
Environment=TANK_BASE_PATH=${BASE_PATH_VALUE}
Environment=TANK_PUBLIC_BASE_PATH=${BASE_PATH_VALUE}
Environment=TANK_LOCALAI_ROOT=${DATA_DIR}/localai
Environment=TANK_LOCALAI_UNIT=${SERVICE_NAME}-localai.service
Environment=TANK_CONTROL_DB=${DATA_DIR}/tank.v15.control.sqlite3
Environment=TANK_STRUCTURED_LOG_DB=${DATA_DIR}/image.v15.dashboard.sqlite3
Environment=TANK_IMAGE_URL_CACHE_DIR=${DATA_DIR}/url-media
Environment=PYTHONDONTWRITEBYTECODE=1
ExecStart=${INSTALL_DIR}/.venv/bin/python ${INSTALL_DIR}/image.py
Restart=on-failure
RestartSec=3
TimeoutStopSec=35
UMask=0077

[Install]
WantedBy=multi-user.target
EOF
systemctl daemon-reload
systemctl enable --now "${SERVICE_NAME}.service"
ready=0
for n in {1..60};do
 if curl --max-time 3 -fsS "http://127.0.0.1:$PORT_VALUE$BASE_PATH_VALUE/api/v15/status" 2>/dev/null | python3 -c 'import sys,json; sys.exit(json.load(sys.stdin)["versions"]["core"]!=sys.argv[1])' "$RELEASE_TAG" 2>/dev/null && systemctl is-active --quiet "$SERVICE_NAME"; then ready=1;break;fi
 sleep 2
done
[[ "$ready" == 1 ]] || { echo "Health check failed. Review journalctl -u $SERVICE_NAME.";exit 1; }
echo "Installed ${RELEASE_TAG} at ${INSTALL_DIR} on port ${PORT_VALUE}. Runtime data: ${DATA_DIR}."
