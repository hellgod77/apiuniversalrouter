#!/usr/bin/env bash
set -euo pipefail
umask 022
[[ $EUID == 0 ]] || { echo 'Use sudo bash install.sh';exit 1; }
root=/opt/4my-model-router-16.0.0-beta.1
state=/var/lib/tank16
archive=''
while (($#));do
 case "$1" in
 --archive) archive=$2;shift 2;;
 --port) [[ $2 == 8768 ]] || exit 2;shift 2;;
 --service) [[ $2 == 4my-model-router-v16 ]] || exit 2;shift 2;;
 --install-dir) [[ $2 == "$root" ]] || exit 2;shift 2;;
 *) echo 'Usage: sudo bash install.sh [--archive /path/to/zip]';exit 2;;
 esac
done
command -v apt-get >/dev/null || { echo 'Use Ubuntu 24.04 or Debian 13 in WSL2.';exit 1; }
[[ ! -e /usr/local/sbin/tank16 && ! -e "$root" && ! -e "$state" ]] || { echo 'Existing tank16 installation found. No files changed.';exit 1; }
for account in tank16app tank16pg;do if id "$account" &>/dev/null;then echo "Existing account $account. No files changed.";exit 1;fi;done
export DEBIAN_FRONTEND=noninteractive
apt-get update -qq
apt-get install -y --no-install-recommends python3-venv python3-pip openssl curl unzip ca-certificates ffmpeg libgomp1 libstdc++6 util-linux procps
python3 -c 'import sys;sys.exit(sys.version_info<(3,11))' || { echo 'Python 3.11 or later required.';exit 1; }
work=$(mktemp -d /opt/tank16-setup.XXXXXX)
trap 'rm -rf -- "$work"' EXIT
src=$(cd "$(dirname "$0")" && pwd)
if [[ -n "$archive" ]];then
 unzip -q "$archive" -d "$work/app"
 src=$work/app
fi
[[ -f $src/tank16 && -f $src/image.py && -f $src/RELEASE-MANIFEST.json ]]
python3 - "$src" <<'PY'
from pathlib import Path
import json,sys,hashlib
s=Path(sys.argv[1])
manifest=json.loads((s/'RELEASE-MANIFEST.json').read_text())
if manifest['release']!='16.0.0-beta.1':raise SystemExit('Wrong release')
for n,h in manifest['sha256'].items():
 if hashlib.sha256((s/n).read_bytes()).hexdigest()!=h:raise SystemExit('Changed file '+n)
PY
# Extract the distribution's PostgreSQL packages privately. Do not install a system server or run cluster auto-start scripts.
major=$(apt-cache pkgnames | sed -nE 's/^postgresql-([0-9]+)-pgvector$/\1/p' | sort -rn | sed -n '1p')
[[ "$major" =~ ^[0-9]+$ ]] || { echo 'Enable an apt source containing postgresql-N-pgvector (Ubuntu universe or Debian 13).';exit 1; }
mkdir "$work/db" "$work/debs"
cd "$work/debs"
apt-get download "postgresql-$major" "postgresql-client-$major" "postgresql-$major-pgvector"
for p in *.deb;do
 deps=$(dpkg-deb -f "$p" Depends | python3 -c 'import sys;print(", ".join(i.strip() for i in sys.stdin.read().split(",") if i.strip() and not i.strip().startswith("postgresql")))') 
 if [[ -n "$deps" ]];then apt-get satisfy --no-remove -y --no-install-recommends "$deps";fi
 dpkg-deb -x "$p" "$work/db"
done
export LC_ALL=C.UTF-8
bin="$work/db/usr/lib/postgresql/$major/bin"
"$bin/postgres" --version
[[ -e "$work/db/usr/share/postgresql/$major/extension/vector.control" ]]
"$bin/pg_config" --sharedir 2>/dev/null || true
mkdir "$work/target"
python3 - "$src" "$work/target" <<'PY'
from pathlib import Path
import sys,json,shutil
src,dest=map(Path,sys.argv[1:])
for n in [*json.loads((src/'RELEASE-MANIFEST.json').read_text())['sha256'],'RELEASE-MANIFEST.json']:
    (dest/n).parent.mkdir(exist_ok=True,parents=True)
    shutil.copyfile(src/n,dest/n)
PY
mv "$work/db" "$work/target/pg"
echo "$major" > "$work/target/pg.major"
python3 -m venv "$work/target/.venv"
"$work/target/.venv/bin/python" -m pip install --disable-pip-version-check -r "$work/target/requirements.txt"
"$work/target/.venv/bin/python" -c "import psycopg,fastembed,uvicorn,fastapi"
cd /opt
mv "$work/target" "$root"
chmod -R a+rX,go-w "$root"
python3 - "$work/target" "$root" <<'PY'
from pathlib import Path
import sys
old,new=sys.argv[1:]
for p in (Path(new)/'.venv/bin').iterdir():
    if p.is_symlink() or not p.is_file():continue
    b=p.read_bytes()
    if b.startswith(b'#!') or p.name.startswith('activate'):
        p.write_bytes(b.replace(old.encode(),new.encode()))
PY
for account in tank16pg tank16app;do
 useradd --system --user-group --no-create-home --home-dir "$state/$account" --shell /usr/sbin/nologin "$account"
 install -d -m 700 -o "$account" -g "$account" "$state/$account"
done
chmod 711 "$state"
install -d -m 700 -o tank16app -g tank16app "$root/runtime" "$root/runtime/module-backups"
mkdir -p "$root/extensions" "$root/providers/custom"
umask 077
openssl rand -hex 32 > "$state/webui.key"
openssl rand -hex 32 > "$state/router.key"
install -m 755 "$root/tank16" /usr/local/sbin/tank16
echo 'Installed 16.0.0-beta.1. Both services are stopped. Run sudo tank16 start when ready.'
