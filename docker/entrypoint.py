"""Prepare the single-instance data volume and hand off to the native launcher."""
import json
import os
import shutil
import tempfile
from urllib.parse import quote
from pathlib import Path

SOURCE = Path(__file__).resolve().parents[1]
DATA = Path("/data")
START = Path("/startup")
APP = DATA / "router"
PATHS = {
    "TANK_CONTROL_DB": "tank.v15.control.sqlite3",
    "TANK_ENCRYPTION_KEY_FILE": "tank.v15.encryption.key",
    "TANK_STRUCTURED_LOG_DB": "image.v15.dashboard.sqlite3",
    "TANK_PROXY_LOG": "image.log",
    "TANK_IMAGE_URL_CACHE_DIR": "url-media",
    "TANK_RAW_V1_CAPTURE_LOG": "image.raw_v1_capture.jsonl",
    "TANK_UNREDACTED_CAPTURE_LOG": "image.unredacted_capture.jsonl",
    "TANK_LOCAL_AUDIO_DATA_ROOT": "audio",
    "TANK_LOCAL_AUDIO_SHARED_RUNTIME": "audio-runtime",
    "TANK_LOCAL_SERVICE_RUNTIME_ROOT": "services",
    "TANK_LOCAL_SERVICE_LOG_ROOT": "local-services-logs",
    "TANK_EMBEDDINGS_CACHE_DIR": "embeddings",
    "TANK_LOCALAI_ROOT": "localai",
    "TANK_STATE_DIR": "state",
    "HF_HOME": "huggingface",
    "TANK_VECTOR_DSN_FILE": "vector.dsn",
}


def files(root):
    for path in root.rglob("*"):
        if path.is_symlink():
            raise SystemExit(f"Symbolic links are not accepted in startup inputs: {path}")
        if path.is_file():
            yield path.relative_to(root)


def copy_file(src, dst):
    if dst.is_symlink() or DATA not in dst.resolve().parents:
        raise SystemExit(f"Unsafe destination: {dst}")
    dst.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=dst.parent,delete=False) as out, src.open("rb") as inp:
        tmp=Path(out.name)
        shutil.copyfileobj(inp, out)
    tmp.chmod(0o700 if src.stat().st_mode & 0o111 else 0o600)
    tmp.replace(dst)


def prepare():
    os.umask(0o077)
    if not os.access(DATA,os.W_OK):
        raise SystemExit("/data must be writable by UID 10001. Use a named volume or set host ownership.")
    APP.mkdir(exist_ok=True)
    Path(os.environ["HOME"]).mkdir(parents=True,exist_ok=True)
    for name, rel in PATHS.items():
        os.environ.setdefault(name, str(DATA/rel))
    if os.environ.get("TANK_VECTOR_MANAGED", "1") == "1":
        db_secret = os.environ.get("TANK16_DB_PASSWORD", "")
        dsn = Path(os.environ["TANK_VECTOR_DSN_FILE"])
        if db_secret:
            dsn.parent.mkdir(parents=True, exist_ok=True)
            # Internal service DNS; no PostgreSQL host port is required.
            candidate = f"postgresql://tank_router:{quote(db_secret, safe='')}@vector-db:5432/tank_router\n"
            if not dsn.exists() or dsn.read_text() != candidate:
                with tempfile.NamedTemporaryFile(dir=dsn.parent, mode="w", delete=False) as out:
                    out.write(candidate)
                    temporary = Path(out.name)
                temporary.chmod(0o600)
                temporary.replace(dsn)
        elif not dsn.is_file():
            raise SystemExit("Configure TANK16_DB_PASSWORD or mount an existing TANK_VECTOR_DSN_FILE.")
    password_file = os.environ.get("TANK_ADMIN_PASSWORD_FILE")
    if password_file:
        if os.environ.get("TANK_ADMIN_PASSWORD"):
            raise SystemExit("Choose either TANK_ADMIN_PASSWORD or TANK_ADMIN_PASSWORD_FILE.")
        os.environ["TANK_ADMIN_PASSWORD"] = Path(password_file).read_text().rstrip("\r\n")
    password = os.environ.get("TANK_ADMIN_PASSWORD","")
    if (password or password_file) and len(password)<8:
        raise SystemExit("Initial admin password must contain at least eight characters.")
    seeded = DATA/".seeded"
    if not seeded.exists():
        db = Path(os.environ["TANK_CONTROL_DB"])
        if not db.exists():
            for rel in files(START/"seed"):
                if rel.parts[0] in {"router",".seeded",".managed.json"}:
                    raise SystemExit("Use /startup/app for application files.")
                dst = DATA/rel
                if not dst.exists():
                    copy_file(START/"seed"/rel,dst)
        seeded.touch()
    db = Path(os.environ["TANK_CONTROL_DB"])
    if db.is_file() and db.stat().st_size and not os.environ.get("TANK_ENCRYPTION_KEY") and not Path(os.environ["TANK_ENCRYPTION_KEY_FILE"]).is_file():
        raise SystemExit("Existing control database lacks its encryption key. Restore the matching key before starting.")
    if os.environ.get("ROUTER_REQUIRE_ADMIN")=="1" and not password:
        import sqlite3
        found=False
        if db.is_file():
            with sqlite3.connect(str(db)) as conn:
                found=bool(conn.execute("SELECT 1 FROM users WHERE role='admin' AND active=1 LIMIT 1").fetchone())
        if not found:
            raise SystemExit("Set TANK_ADMIN_PASSWORD for the first Portainer deployment.")
    # Refresh only packaged files. Custom modules created through the UI survive.
    managed = DATA/".managed.json"
    fresh = set(files(SOURCE))
    overrides = set(files(START/"app"))
    for old in json.loads(managed.read_text()) if managed.is_file() else []:
        if Path(old) not in fresh|overrides and APP in (APP/old).resolve().parents:
            (APP/old).unlink(missing_ok=True)
    for name in sorted(fresh|overrides):
        origin = START/"app" if name in overrides else SOURCE
        copy_file(origin/name,APP/name)
    managed.write_text(json.dumps(sorted(map(str,fresh|overrides))))
    import imageio_ffmpeg
    tools = DATA/"bin"
    tools.mkdir(exist_ok=True)
    ffmpeg=tools/"ffmpeg"
    ffmpeg.unlink(missing_ok=True)
    ffmpeg.symlink_to(imageio_ffmpeg.get_ffmpeg_exe())
    os.environ["PATH"]=str(tools)+os.pathsep+os.environ["PATH"]
    os.chdir(APP)


if __name__ == "__main__":
    prepare()
    print("Starting 4My Model Router on container port",os.environ["PORT"],flush=True)
    os.execv("/bin/sh",["sh","start-docker.sh"])
