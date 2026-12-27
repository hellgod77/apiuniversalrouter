#!/usr/bin/env python3
"""Dashboard, structured logging, and saved route-profile management."""

import html
import hashlib
import json
import os
import re
import secrets
import shutil
import sqlite3
import time
import uuid
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Dict, Iterator, Optional
from urllib.parse import parse_qsl, urlencode

from fastapi import Request
from fastapi.responses import HTMLResponse, JSONResponse

try:
    import psutil
except Exception:
    psutil = None


DASHBOARD_VERSION = "15.6.3-r5.20.25"
REQUEST_FAILURE_OBSERVER = None


def set_request_failure_observer(observer):
    """Register optional asynchronous diagnostics; failures never affect replies."""
    global REQUEST_FAILURE_OBSERVER
    REQUEST_FAILURE_OBSERVER = observer

# The dashboard performs one initial status request. Repeated polling is opt-in
# because SQLite status scans must not compete with active inference returns.
DASHBOARD_AUTO_REFRESH = os.environ.get(
    "TANK_DASHBOARD_AUTO_REFRESH", "0"
).strip().lower() in ("1", "true", "yes", "on")
DASHBOARD_REFRESH_SECONDS = max(
    5, int(os.environ.get("TANK_DASHBOARD_REFRESH_SECONDS", "15"))
)

BASE_DIR = Path(__file__).resolve().parent
DB_PATH = BASE_DIR / "image.v15.dashboard.sqlite3"
CORE_VERSION = "unknown"
LOG_PATH = BASE_DIR / "image.log"
RETENTION_DAYS = 30
HIDDEN_RETENTION_DAYS = 2
DASHBOARD_ADMIN_KEY = ""
INITIALIZED = False
QUERY_CONTROL_REFERENCE = []
RUNTIME = {
    "port": 7555,
    "bind_ipv4": "0.0.0.0",
    "bind_ipv6": "::",
    "provider_workers": 8,
    "anyio_tokens": 16,
}

SECRET_KEYS = {
    "authorization", "api_key", "api_token", "token", "openai_api_key",
    "replicate_api_token", "wavespeed_api_token", "venice_api_token",
    "huggingface_api_token", "huggingface_api_key", "hf_token",
    "x-tank-dashboard-key", "tank_dashboard_admin_key", "dashboard_admin_key",
}
IMAGE_KEYS = {
    "image", "images", "input_image", "input_images", "image_input",
    "image_url", "input_image_url", "input_image_urls", "image_b64", "image_base64",
    "mask", "mask_image", "control_image", "reference_image", "reference_images",
    "image_reference", "image_references", "reference", "source",
}
EDIT_ONLY_PROFILE_KEYS = IMAGE_KEYS | {
    "mask_url", "mask_b64", "inpaint_image", "init_image", "init_images",
    "strength", "denoising_strength", "image_strength",
}
BASE64_RE = re.compile(r"^[A-Za-z0-9+/=\s]{240,}$")


@contextmanager
def db() -> Iterator[sqlite3.Connection]:
    connection = sqlite3.connect(str(DB_PATH), timeout=30)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA busy_timeout=30000")
    connection.execute("PRAGMA foreign_keys=ON")
    try:
        yield connection
        connection.commit()
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.close()


def _directory_is_writable(path: Path) -> bool:
    """Test real create/delete access because WAL needs sidecar files."""
    try:
        path.mkdir(parents=True, exist_ok=True)
        probe = path / f".tank-write-{os.getpid()}-{uuid.uuid4().hex}"
        probe.write_bytes(b"ok")
        probe.unlink()
        return True
    except Exception:
        return False


def _select_database_path(base_dir: Path) -> Path:
    configured = os.environ.get("TANK_STRUCTURED_LOG_DB", "").strip()
    if configured:
        selected = Path(configured).expanduser()
        if not _directory_is_writable(selected.parent):
            raise RuntimeError(
                f"TANK_STRUCTURED_LOG_DB directory is not writable: {selected.parent}"
            )
        if selected.exists() and not os.access(selected, os.W_OK):
            raise RuntimeError(f"TANK_STRUCTURED_LOG_DB is not writable: {selected}")
        return selected

    preferred = base_dir / "image.v15.dashboard.sqlite3"
    if _directory_is_writable(preferred.parent) and (
        not preferred.exists() or os.access(preferred, os.W_OK)
    ):
        return preferred

    state_root = os.environ.get("TANK_STATE_DIR", "").strip()
    if state_root:
        fallback_dir = Path(state_root).expanduser()
    elif os.name == "nt":
        fallback_dir = Path(os.environ.get("LOCALAPPDATA", str(Path.home()))) / "4MY" / "image-proxy"
    else:
        fallback_dir = Path(os.environ.get("XDG_STATE_HOME", str(Path.home() / ".local" / "state"))) / "4my-image-proxy"
    if not _directory_is_writable(fallback_dir):
        fallback_dir = Path(os.environ.get("TMPDIR", "/tmp")) / "4my-image-proxy"
    if not _directory_is_writable(fallback_dir):
        raise RuntimeError("No writable directory is available for the dashboard database.")
    fallback = fallback_dir / "image.v15.dashboard.sqlite3"
    if preferred.exists() and not fallback.exists():
        try:
            shutil.copy2(preferred, fallback)
        except Exception:
            pass
    return fallback


def _ensure_columns(connection: sqlite3.Connection, table: str, definitions: Dict[str, str]):
    existing = {
        row["name"] for row in connection.execute(f'PRAGMA table_info("{table}")')
    }
    for name, definition in definitions.items():
        if name not in existing:
            connection.execute(
                f'ALTER TABLE "{table}" ADD COLUMN "{name}" {definition}'
            )


def initialize(base_dir: Path, core_version: str, log_path: Path, retention_days: int = 30):
    global BASE_DIR, DB_PATH, CORE_VERSION, LOG_PATH, RETENTION_DAYS
    global HIDDEN_RETENTION_DAYS, DASHBOARD_ADMIN_KEY, INITIALIZED
    BASE_DIR = Path(base_dir)
    DB_PATH = _select_database_path(BASE_DIR)
    CORE_VERSION = str(core_version)
    LOG_PATH = Path(log_path)
    RETENTION_DAYS = max(1, int(retention_days))
    HIDDEN_RETENTION_DAYS = max(1, int(os.environ.get("TANK_HIDDEN_LOG_RETENTION_DAYS", "2")))
    DASHBOARD_ADMIN_KEY = os.environ.get("TANK_DASHBOARD_ADMIN_KEY", "").strip()
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    with db() as connection:
        connection.execute("PRAGMA journal_mode=WAL")
        connection.executescript(
            """
            CREATE TABLE IF NOT EXISTS request_logs (
                request_id TEXT PRIMARY KEY,
                created_at REAL NOT NULL,
                updated_at REAL NOT NULL,
                core_version TEXT NOT NULL,
                dashboard_version TEXT NOT NULL,
                provider TEXT,
                endpoint TEXT,
                model TEXT,
                key_suffix TEXT,
                client_ip TEXT,
                path TEXT,
                query TEXT,
                status TEXT,
                stage TEXT,
                prompt TEXT,
                image_count INTEGER,
                source_json TEXT,
                target_json TEXT,
                controls_json TEXT,
                input_json TEXT,
                provider_attempts_json TEXT,
                provider_result_json TEXT,
                return_json TEXT,
                error_text TEXT
            );
            CREATE TABLE IF NOT EXISTS log_privacy (
                key_suffix TEXT PRIMARY KEY,
                readable INTEGER NOT NULL DEFAULT 1,
                updated_at REAL NOT NULL
            );
            CREATE TABLE IF NOT EXISTS schema_profiles (
                provider TEXT NOT NULL,
                model TEXT NOT NULL,
                source_url TEXT,
                fetched_at REAL NOT NULL,
                expires_at REAL NOT NULL,
                schema_hash TEXT,
                status TEXT NOT NULL,
                schema_json TEXT,
                normalized_json TEXT,
                error_text TEXT,
                PRIMARY KEY(provider, model)
            );
            CREATE TABLE IF NOT EXISTS query_executions (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                request_id TEXT NOT NULL,
                created_at REAL NOT NULL,
                provider TEXT,
                model TEXT,
                key_suffix TEXT,
                parameter TEXT NOT NULL,
                value_json TEXT,
                source TEXT NOT NULL,
                outcome TEXT NOT NULL DEFAULT 'pending',
                error_text TEXT
            );
            CREATE TABLE IF NOT EXISTS inbound_captures (
                capture_id TEXT PRIMARY KEY,
                created_at REAL NOT NULL,
                method TEXT,
                path TEXT,
                query TEXT,
                route_hint TEXT,
                key_suffix TEXT,
                key_fingerprint TEXT,
                payload_json TEXT
            );
            CREATE TABLE IF NOT EXISTS route_profiles (
                profile_id TEXT PRIMARY KEY,
                alias TEXT NOT NULL,
                provider TEXT NOT NULL,
                model TEXT NOT NULL,
                capability TEXT NOT NULL,
                endpoint TEXT NOT NULL,
                image_key TEXT,
                controls_json TEXT,
                provider_params_json TEXT,
                transport TEXT,
                created_at REAL NOT NULL,
                updated_at REAL NOT NULL,
                success_count INTEGER NOT NULL DEFAULT 1,
                last_request_id TEXT,
                enabled INTEGER NOT NULL DEFAULT 1,
                UNIQUE(provider, alias)
            );
            CREATE TABLE IF NOT EXISTS provider_catalog (
                provider TEXT NOT NULL,
                model TEXT NOT NULL,
                capability TEXT NOT NULL,
                task TEXT NOT NULL,
                status TEXT NOT NULL,
                provider_mappings_json TEXT,
                model_created_at REAL,
                fetched_at REAL NOT NULL,
                PRIMARY KEY(provider, model, capability)
            );
            CREATE TABLE IF NOT EXISTS provider_runtime_profiles (
                provider TEXT NOT NULL,
                model TEXT NOT NULL,
                capability TEXT NOT NULL,
                profile_json TEXT NOT NULL,
                updated_at REAL NOT NULL,
                success_count INTEGER NOT NULL DEFAULT 1,
                last_request_id TEXT,
                PRIMARY KEY(provider, model, capability)
            );
            """
        )
        _ensure_columns(connection, "request_logs", {
            "created_at": "REAL NOT NULL DEFAULT 0", "updated_at": "REAL NOT NULL DEFAULT 0",
            "core_version": "TEXT NOT NULL DEFAULT ''", "dashboard_version": "TEXT NOT NULL DEFAULT ''",
            "provider": "TEXT", "endpoint": "TEXT", "model": "TEXT", "key_suffix": "TEXT",
            "key_fingerprint": "TEXT", "client_ip": "TEXT", "path": "TEXT", "query": "TEXT",
            "status": "TEXT", "stage": "TEXT", "prompt": "TEXT", "image_count": "INTEGER DEFAULT 0",
            "source_json": "TEXT", "target_json": "TEXT", "controls_json": "TEXT", "input_json": "TEXT",
            "request_capture_json": "TEXT", "provider_attempts_json": "TEXT", "provider_result_json": "TEXT",
            "return_json": "TEXT", "error_text": "TEXT", "audio_owner_id": "INTEGER", "ui_task_id": "TEXT",
        })
        _ensure_columns(connection, "log_privacy", {
            "readable": "INTEGER NOT NULL DEFAULT 1", "updated_at": "REAL NOT NULL DEFAULT 0",
        })
        _ensure_columns(connection, "schema_profiles", {
            "source_url": "TEXT", "fetched_at": "REAL NOT NULL DEFAULT 0",
            "expires_at": "REAL NOT NULL DEFAULT 0", "schema_hash": "TEXT",
            "status": "TEXT NOT NULL DEFAULT 'stale'", "schema_json": "TEXT",
            "normalized_json": "TEXT", "error_text": "TEXT",
        })
        _ensure_columns(connection, "query_executions", {
            "request_id": "TEXT", "created_at": "REAL NOT NULL DEFAULT 0", "provider": "TEXT",
            "model": "TEXT", "key_suffix": "TEXT", "parameter": "TEXT",
            "value_json": "TEXT", "source": "TEXT", "outcome": "TEXT NOT NULL DEFAULT 'pending'",
            "error_text": "TEXT",
        })
        _ensure_columns(connection, "inbound_captures", {
            "created_at": "REAL NOT NULL DEFAULT 0", "method": "TEXT", "path": "TEXT",
            "query": "TEXT", "route_hint": "TEXT", "key_suffix": "TEXT",
            "key_fingerprint": "TEXT", "payload_json": "TEXT",
        })
        _ensure_columns(connection, "route_profiles", {
            "alias": "TEXT NOT NULL DEFAULT ''", "provider": "TEXT NOT NULL DEFAULT ''",
            "model": "TEXT NOT NULL DEFAULT ''", "capability": "TEXT NOT NULL DEFAULT 'images.generate'",
            "endpoint": "TEXT NOT NULL DEFAULT 'create'", "image_key": "TEXT",
            "controls_json": "TEXT", "provider_params_json": "TEXT", "transport": "TEXT",
            "created_at": "REAL NOT NULL DEFAULT 0", "updated_at": "REAL NOT NULL DEFAULT 0",
            "success_count": "INTEGER NOT NULL DEFAULT 0", "last_request_id": "TEXT",
            "enabled": "INTEGER NOT NULL DEFAULT 1",
        })
        _ensure_columns(connection, "provider_catalog", {
            "provider": "TEXT NOT NULL DEFAULT ''", "model": "TEXT NOT NULL DEFAULT ''",
            "capability": "TEXT NOT NULL DEFAULT ''", "task": "TEXT NOT NULL DEFAULT ''",
            "status": "TEXT NOT NULL DEFAULT 'stale'", "provider_mappings_json": "TEXT",
            "model_created_at": "REAL", "fetched_at": "REAL NOT NULL DEFAULT 0",
        })
        _ensure_columns(connection, "provider_runtime_profiles", {
            "provider": "TEXT NOT NULL DEFAULT ''", "model": "TEXT NOT NULL DEFAULT ''",
            "capability": "TEXT NOT NULL DEFAULT ''", "profile_json": "TEXT NOT NULL DEFAULT '{}'",
            "updated_at": "REAL NOT NULL DEFAULT 0", "success_count": "INTEGER NOT NULL DEFAULT 0",
            "last_request_id": "TEXT",
        })
        connection.executescript(
            """
            CREATE INDEX IF NOT EXISTS idx_request_key_time ON request_logs(key_suffix, created_at);
            CREATE INDEX IF NOT EXISTS idx_request_status ON request_logs(status);
            CREATE INDEX IF NOT EXISTS idx_request_provider ON request_logs(provider);
            CREATE INDEX IF NOT EXISTS idx_query_request ON query_executions(request_id);
            CREATE INDEX IF NOT EXISTS idx_query_outcome ON query_executions(outcome, provider, model);
            CREATE INDEX IF NOT EXISTS idx_capture_time ON inbound_captures(created_at);
            CREATE INDEX IF NOT EXISTS idx_route_profiles_provider ON route_profiles(provider, capability, updated_at);
            CREATE INDEX IF NOT EXISTS idx_provider_catalog_lookup ON provider_catalog(provider, capability, status, model);
            CREATE INDEX IF NOT EXISTS idx_provider_runtime_lookup ON provider_runtime_profiles(provider, capability, updated_at);
            """
        )
        connection.commit()
    INITIALIZED = True
    prune()


def key_suffix(token: Any) -> str:
    text = str(token or "").strip()
    if not text:
        return "nokey"
    return text[-6:] if len(text) >= 6 else text


def key_fingerprint(token: Any) -> str:
    text = str(token or "").strip()
    if not text:
        return "nokey"
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def normalized_suffix(value: Any) -> str:
    text = re.sub(r"\s+", "", str(value or ""))
    return text[-6:] if len(text) > 6 else text


def safe_query_string(value: Any) -> str:
    pairs = []
    for key, item in parse_qsl(str(value or ""), keep_blank_values=True):
        pairs.append((key, str(redact(item, key))))
    return urlencode(pairs, doseq=True)


def redact(value: Any, key_hint: str = "") -> Any:
    key = str(key_hint or "").lower()
    secret_suffix = key.endswith("_token") or key.endswith("_api_key")
    if key in SECRET_KEYS or "authorization" in key or secret_suffix:
        return "[REDACTED_SECRET]"
    if key in IMAGE_KEYS:
        if isinstance(value, (list, tuple)):
            return f"[IMAGE_LIST:{len(value)}]"
        return "[IMAGE_VALUE]"
    if isinstance(value, dict):
        return {str(k): redact(v, str(k)) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [redact(item, key_hint) for item in value]
    if isinstance(value, (bytes, bytearray)):
        return f"[BYTES:{len(value)}]"
    if isinstance(value, str):
        stripped = value.strip()
        if stripped.startswith("data:") or BASE64_RE.fullmatch(stripped):
            return f"[BASE64:{len(stripped)}]"
        if stripped.startswith(("http://", "https://")) and any(word in key for word in ("url", "output", "image")):
            host = re.sub(r"^(https?://[^/]+).*$", r"\1", stripped)
            return f"[URL:{host}]"
    return value


def json_text(value: Any) -> str:
    try:
        return json.dumps(redact(value), ensure_ascii=False, sort_keys=True)
    except Exception:
        return json.dumps(str(value), ensure_ascii=False)


def schema_profile_get(provider: str, model: str, *, allow_expired: bool = False) -> Any:
    with db() as connection:
        row = connection.execute(
            "SELECT * FROM schema_profiles WHERE provider = ? AND model = ?",
            (str(provider), str(model)),
        ).fetchone()
    if not row:
        return None
    item = dict(row)
    if not allow_expired and float(item.get("expires_at") or 0) <= time.time():
        return None
    if item.get("status") != "loaded":
        return item
    try:
        item["schema"] = json.loads(item.get("schema_json") or "null")
        item["normalized"] = json.loads(item.get("normalized_json") or "null")
    except Exception:
        return None
    return item


def provider_runtime_profile_get(provider: str, model: str, capability: str) -> Dict[str, Any]:
    with db() as connection:
        row = connection.execute(
            """
            SELECT profile_json, updated_at, success_count, last_request_id
            FROM provider_runtime_profiles
            WHERE provider = ? AND model = ? AND capability = ?
            """,
            (str(provider).lower(), str(model), str(capability)),
        ).fetchone()
    if not row:
        return {}
    try:
        profile = json.loads(row["profile_json"] or "{}")
    except Exception:
        profile = {}
    return {
        "profile": profile if isinstance(profile, dict) else {},
        "updated_at": float(row["updated_at"] or 0),
        "success_count": int(row["success_count"] or 0),
        "last_request_id": str(row["last_request_id"] or ""),
    }


def provider_runtime_profile_delete(provider: str, model: str, capability: str) -> None:
    with db() as connection:
        connection.execute(
            "DELETE FROM provider_runtime_profiles WHERE provider=? AND model=? AND capability=?",
            (str(provider).lower(),str(model),str(capability)),
        )
        connection.commit()


def provider_runtime_profile_put(
    provider: str,
    model: str,
    capability: str,
    learned_profile: Dict[str, Any],
    request_id: str = "",
) -> Dict[str, Any]:
    provider = str(provider or "").strip().lower()
    model = str(model or "").strip()
    capability = str(capability or "").strip()
    learned_profile = dict(learned_profile or {})
    if not provider or not model or not capability or not learned_profile:
        return {}
    existing = provider_runtime_profile_get(provider, model, capability).get("profile") or {}
    merged = dict(existing)
    for key, value in learned_profile.items():
        if isinstance(value, dict) and isinstance(merged.get(key), dict):
            merged[key] = {**merged[key], **value}
        else:
            merged[key] = value
    now = time.time()
    with db() as connection:
        connection.execute(
            """
            INSERT INTO provider_runtime_profiles (
                provider, model, capability, profile_json, updated_at,
                success_count, last_request_id
            ) VALUES (?, ?, ?, ?, ?, 1, ?)
            ON CONFLICT(provider, model, capability) DO UPDATE SET
                profile_json = excluded.profile_json,
                updated_at = excluded.updated_at,
                success_count = provider_runtime_profiles.success_count + 1,
                last_request_id = excluded.last_request_id
            """,
            (provider, model, capability, json_text(merged), now, str(request_id or "")),
        )
        connection.commit()
    return merged


def schema_profile_put(
    provider: str,
    model: str,
    schema: Any,
    normalized: Any,
    source_url: str,
    ttl_seconds: int,
):
    now = time.time()
    schema_raw = json.dumps(schema, ensure_ascii=False, sort_keys=True)
    schema_hash = hashlib.sha256(schema_raw.encode("utf-8")).hexdigest()
    with db() as connection:
        connection.execute(
            """
            INSERT INTO schema_profiles (
                provider, model, source_url, fetched_at, expires_at, schema_hash,
                status, schema_json, normalized_json, error_text
            ) VALUES (?, ?, ?, ?, ?, ?, 'loaded', ?, ?, NULL)
            ON CONFLICT(provider, model) DO UPDATE SET
                source_url = excluded.source_url,
                fetched_at = excluded.fetched_at,
                expires_at = excluded.expires_at,
                schema_hash = excluded.schema_hash,
                status = excluded.status,
                schema_json = excluded.schema_json,
                normalized_json = excluded.normalized_json,
                error_text = NULL
            """,
            (
                str(provider), str(model), str(source_url), now,
                now + max(60, int(ttl_seconds)), schema_hash, schema_raw,
                json.dumps(normalized, ensure_ascii=False, sort_keys=True),
            ),
        )
        connection.commit()


def schema_profile_error(provider: str, model: str, source_url: str, error: Any, retry_seconds: int = 300):
    now = time.time()
    with db() as connection:
        connection.execute(
            """
            INSERT INTO schema_profiles (
                provider, model, source_url, fetched_at, expires_at, schema_hash,
                status, schema_json, normalized_json, error_text
            ) VALUES (?, ?, ?, ?, ?, NULL, 'failed', NULL, NULL, ?)
            ON CONFLICT(provider, model) DO UPDATE SET
                source_url = excluded.source_url,
                fetched_at = excluded.fetched_at,
                expires_at = excluded.expires_at,
                status = excluded.status,
                error_text = excluded.error_text
            """,
            (str(provider), str(model), str(source_url), now, now + max(60, int(retry_seconds)), str(error)),
        )
        connection.commit()


def schema_profile_invalidate(provider: str, model: str, error: Any = None):
    with db() as connection:
        connection.execute(
            """
            UPDATE schema_profiles
            SET expires_at = 0, status = 'stale', error_text = ?
            WHERE provider = ? AND model = ?
            """,
            (str(error) if error else None, str(provider), str(model)),
        )
        connection.commit()


def flattened_query_controls(plan: Dict[str, Any]) -> list:
    controls = dict(plan.get("query_controls") or {})
    provider_params = controls.pop("provider_params", None)
    combined = dict(controls)
    if isinstance(provider_params, dict):
        combined.update(provider_params)
    rows = [("__query_set__", combined, "combined")]
    rows.extend((str(key), value, "proxy") for key, value in controls.items())
    if isinstance(provider_params, dict):
        rows.extend((str(key), value, "provider") for key, value in provider_params.items())
    return rows


def record_query_executions(request_id: str, provider: str, model: str, suffix: str, plan: Dict[str, Any]):
    rows = flattened_query_controls(plan)
    if not rows:
        return
    now = time.time()
    with db() as connection:
        connection.executemany(
            """
            INSERT INTO query_executions (
                request_id, created_at, provider, model, key_suffix,
                parameter, value_json, source, outcome
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'pending')
            """,
            [
                (
                    request_id, now, str(provider), str(model or ""), suffix,
                    parameter, json_text(value), source,
                )
                for parameter, value, source in rows
            ],
        )
        connection.commit()


def finish_query_executions(request_id: str, outcome: str, error: Any = None):
    with db() as connection:
        connection.execute(
            "UPDATE query_executions SET outcome = ?, error_text = ? WHERE request_id = ?",
            (str(outcome), str(error) if error else None, request_id),
        )
        connection.commit()


def record_inbound_capture(request: Request, body: Any, route_hint: str = "") -> str:
    capture_id = uuid.uuid4().hex
    token = request.headers.get("authorization", "")
    if token.lower().startswith("bearer "):
        token = token[7:].strip()
    parsed_body = body
    if isinstance(body, (bytes, bytearray)):
        try:
            parsed_body = json.loads(bytes(body).decode("utf-8"))
        except Exception:
            parsed_body = {"body_bytes": len(body), "sha256": hashlib.sha256(bytes(body)).hexdigest()}
    payload = {
        "headers": dict(request.headers),
        "body": parsed_body,
    }
    with db() as connection:
        connection.execute(
            """
            INSERT INTO inbound_captures (
                capture_id, created_at, method, path, query, route_hint,
                key_suffix, key_fingerprint, payload_json
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                capture_id, time.time(), request.method, request.url.path,
                safe_query_string(request.url.query), str(route_hint),
                key_suffix(token), key_fingerprint(token), json_text(payload),
            ),
        )
        connection.commit()
    return capture_id


def image_summary(plan: Dict[str, Any]) -> list:
    rows = []
    for index, variant in enumerate(plan.get("image_variants") or [], start=1):
        value = variant.get("value")
        rows.append({
            "variant": index,
            "key": variant.get("key"),
            "kind": variant.get("kind"),
            "value_count": len(value) if isinstance(value, list) else 1 if value else 0,
        })
    return rows


def record_request_started(
    request: Request,
    provider: str,
    endpoint: str,
    plan: Dict[str, Any],
    json_data: Dict[str, Any],
    form_data: Dict[str, Any],
    files_data: Dict[str, Any],
) -> str:
    request_id = uuid.uuid4().hex
    now = time.time()
    suffix = key_suffix(plan.get("token"))
    forwarded = request.headers.get("x-forwarded-for", "").split(",", 1)[0].strip()
    client_ip = forwarded or (request.client.host if request.client else "")
    endpoint_name = str(endpoint or "").strip().lower()
    capability = {
        "create": "images.generate", "generation": "images.generate",
        "edit": "images.edit", "speech": "audio.speech",
        "transcription": "audio.transcribe", "transcribe": "audio.transcribe",
        "translation": "audio.translate", "translate": "audio.translate",
        "video": "video.generate",
    }.get(endpoint_name, endpoint_name if endpoint_name in {
        "images.generate", "images.edit", "audio.speech", "audio.transcribe",
        "audio.translate", "video.generate", "video.edit", "chat", "responses", "completions", "embeddings",
    } else "unknown")
    is_image = capability in {"images.generate", "images.edit"}
    is_audio = capability.startswith("audio.")
    geometry = plan.get("geometry") or {} if is_image else {}
    source = ({
        "width": geometry.get("source_width"),
        "height": geometry.get("source_height"),
        "megapixels": geometry.get("source_megapixels"),
        "image_references": geometry.get("source_references", []),
    } if is_image else {})
    target = ({
        "width": geometry.get("width"),
        "height": geometry.get("height"),
        "size": geometry.get("size"),
        "aspect_ratio": geometry.get("aspect_ratio"),
        "megapixels": geometry.get("output_megapixels"),
    } if is_image else {})
    def file_summary(value):
        values = value if isinstance(value, (list, tuple)) else [value]
        rows = []
        for item in values:
            if item is None:
                continue
            byte_count = getattr(item, "size", None)
            if byte_count is None and isinstance(item, (bytes, bytearray, memoryview)):
                byte_count = len(item)
            if byte_count is None:
                stream = getattr(item, "file", None)
                if stream is not None:
                    try:
                        position = stream.tell()
                        stream.seek(0, 2)
                        byte_count = stream.tell()
                        stream.seek(position)
                    except (OSError, AttributeError):
                        byte_count = 0
            rows.append({
                "filename": str(getattr(item, "filename", "") or getattr(item, "name", "") or ""),
                "content_type": str(getattr(item, "content_type", "") or getattr(item, "type", "") or ""),
                "bytes": int(byte_count or 0),
            })
        return rows
    def request_field(name, default=None):
        if name in (json_data or {}):
            return json_data[name]
        if name in (form_data or {}):
            return form_data[name]
        return default
    media_source = {
        str(key): rows for key, value in (files_data or {}).items()
        if (rows := file_summary(value))
    }
    if is_audio:
        audio_input = plan.get("audio_input")
        if not media_source and request_field("input_file"):
            media_source["file"] = [request_field("input_file")]
        if audio_input is not None and not media_source:
            media_source["audio_input"] = [{
                "bytes": len(audio_input) if isinstance(audio_input, (bytes, bytearray, memoryview)) else None,
                "source_type": "bytes" if isinstance(audio_input, (bytes, bytearray, memoryview)) else "url_or_reference",
            }]
        source = {"media_type": "audio", "files": media_source}
        target = {
            "media_type": "audio" if capability == "audio.speech" else "text",
            "response_format": plan.get("response_format") or request_field("response_format"),
        }
    elif capability == "video.generate":
        source = {"media_type": "text", "has_prompt": bool(request_field("prompt"))}
        target = {"media_type": "video", "parameters": redact(plan.get("param_payload") or {})}
    prompt_value = (
        plan.get("speech_input") if capability == "audio.speech" else
        request_field("prompt", "")
    ) or ""
    uri_rewrite = dict(getattr(request.state, "tank_uri_rewrite", {}) or {})
    inputs = {
        "capability": capability,
        "headers": dict(request.headers),
        "json": {k: v for k, v in (json_data or {}).items() if k != "prompt"},
        "form": {k: v for k, v in (form_data or {}).items() if k != "prompt"},
        "file_fields": {str(k): file_summary(v) for k, v in (files_data or {}).items()},
        "provider_params": plan.get("param_payload"),
        "query_provider_params": plan.get("query_direct_param_payload"),
        "direct_prompt_params": plan.get("prompt_direct_param_payload"),
        "uri_rewrite": uri_rewrite,
    }
    request_capture = {
        "capability": capability,
        "method": request.method,
        "path": request.url.path,
        "query": dict(request.query_params),
        "headers": dict(request.headers),
        "json": json_data or {},
        "form": form_data or {},
        "files": {str(key): file_summary(value) for key, value in (files_data or {}).items()},
        "uri_rewrite": uri_rewrite,
    }
    first_image_variant = next(
        (
            variant.get("value")
            for variant in (plan.get("image_variants") or [])
            if variant.get("value")
        ),
        None,
    )
    input_image_count = (
        len(first_image_variant)
        if isinstance(first_image_variant, list)
        else 1 if first_image_variant else 0
    )
    with db() as connection:
        connection.execute(
            """
            INSERT INTO request_logs (
                request_id, created_at, updated_at, core_version, dashboard_version,
                provider, endpoint, model, key_suffix, key_fingerprint, client_ip, path, query,
                status, stage, prompt, image_count, source_json, target_json,
                controls_json, input_json, request_capture_json
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                request_id, now, now, CORE_VERSION, DASHBOARD_VERSION,
                provider, endpoint, plan.get("model"), suffix, key_fingerprint(plan.get("token")), client_ip,
                request.url.path, safe_query_string(request.url.query), "incomplete",
                "request_built", str(prompt_value),
                input_image_count, json_text(source), json_text(target),
                json_text(plan.get("query_controls") or {}), json_text(inputs), json_text(request_capture),
            ),
        )
        connection.execute(
            "INSERT OR IGNORE INTO log_privacy(key_suffix, readable, updated_at) VALUES (?, 1, ?)",
            (suffix, now),
        )
        connection.commit()
    record_query_executions(request_id, provider, plan.get("model"), suffix, plan)
    return request_id


def record_request_rejected(
    request: Request,
    provider: str,
    endpoint: str,
    error: Exception,
    model: str = "",
) -> str:
    """Record failures that occur before a complete provider plan exists."""
    request_id = uuid.uuid4().hex
    now = time.time()
    authorization = str(request.headers.get("authorization") or "").strip()
    token = authorization[7:].strip() if authorization.lower().startswith("bearer ") else authorization
    token = token or str(request.headers.get("x-api-key") or request.headers.get("api-key") or "").strip()
    suffix = key_suffix(token)
    forwarded = request.headers.get("x-forwarded-for", "").split(",", 1)[0].strip()
    client_ip = forwarded or (request.client.host if request.client else "")
    capture = {
        "method": request.method,
        "path": request.url.path,
        "query": dict(request.query_params),
        "headers": dict(request.headers),
        "rejected_before_provider": True,
        "uri_rewrite": dict(getattr(request.state, "tank_uri_rewrite", {}) or {}),
    }
    with db() as connection:
        connection.execute(
            """
            INSERT INTO request_logs (
                request_id, created_at, updated_at, core_version, dashboard_version,
                provider, endpoint, model, key_suffix, key_fingerprint, client_ip, path, query,
                status, stage, prompt, image_count, source_json, target_json,
                controls_json, input_json, request_capture_json, error_text
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                request_id, now, now, CORE_VERSION, DASHBOARD_VERSION,
                str(provider or "unknown"), str(endpoint or "unknown"), str(model or "unknown"),
                suffix, key_fingerprint(token), client_ip, request.url.path,
                safe_query_string(request.url.query), "failed", "request_rejected",
                "", 0, "{}", "{}", "{}", "{}", json_text(capture), str(error),
            ),
        )
        connection.execute(
            "INSERT OR IGNORE INTO log_privacy(key_suffix, readable, updated_at) VALUES (?, 1, ?)",
            (suffix, now),
        )
        connection.commit()
    return request_id


def update(request_id: str, stage: str, status: str = "", **fields: Any):
    allowed = {
        "provider_attempts_json", "provider_result_json", "return_json", "error_text", "audio_owner_id", "ui_task_id"
    }
    assignments = ["updated_at = ?", "stage = ?"]
    values = [time.time(), stage]
    if status:
        assignments.append("status = ?")
        values.append(status)
    for name, value in fields.items():
        if name not in allowed:
            continue
        assignments.append(f"{name} = ?")
        values.append(json_text(value) if name.endswith("_json") else str(value))
    values.append(request_id)
    with db() as connection:
        connection.execute(
            f"UPDATE request_logs SET {', '.join(assignments)} WHERE request_id = ?",
            values,
        )
        connection.commit()


def record_provider_attempt(
    request_id: str,
    provider: str,
    model: str,
    payload: Any,
    attempt: Any = None,
    transport: str = "",
):
    if not request_id:
        return
    with db() as connection:
        row = connection.execute(
            "SELECT provider_attempts_json FROM request_logs WHERE request_id = ?",
            (request_id,),
        ).fetchone()
        try:
            attempts = json.loads(row["provider_attempts_json"] or "[]") if row else []
        except Exception:
            attempts = []
        attempts.append({
            "time": time.time(),
            "provider": provider,
            "model": model,
            "attempt": attempt,
            "transport": transport,
            "payload": redact(payload),
        })
        connection.execute(
            """
            UPDATE request_logs
            SET updated_at = ?, stage = ?, provider_attempts_json = ?
            WHERE request_id = ?
            """,
            (
                time.time(),
                "provider_submitted",
                json.dumps(attempts, ensure_ascii=False, sort_keys=True),
                request_id,
            ),
        )
        connection.commit()


def record_provider_result(request_id: str, result: Any):
    # Provider success is not client delivery; keep it pending until ASGI send.
    update(request_id, "provider_completed_pending_return", "incomplete", provider_result_json=result)


def record_request_complete(request_id: str, response: Any):
    update(request_id, "client_response_built", "incomplete", return_json=response)
    finish_query_executions(request_id, "passed")


def record_request_failed(request_id: str, error: Exception):
    update(request_id, "failed", "failed", error_text=str(error))
    finish_query_executions(request_id, "failed", error)
    observer = REQUEST_FAILURE_OBSERVER
    if observer:
        try:
            observer(request_id, str(error))
        except Exception:
            # Diagnostics are best-effort and must not alter inference failure handling.
            pass


def operational_settings(payload=None):
    from operational_settings import SCHEMA, initial_values, validate
    from image_output_profiles import starter_profiles, validated_profiles
    with db() as connection:
        connection.execute("CREATE TABLE IF NOT EXISTS operational_settings (id INTEGER PRIMARY KEY, value_json TEXT NOT NULL)")
        row = connection.execute("SELECT value_json FROM operational_settings WHERE id=1").fetchone()
        values = initial_values()
        stored = {}
        if row:
            stored = json.loads(row["value_json"])
            if "media_window_minutes" not in stored and "image_rate_limit_window_seconds" in stored:
                stored["media_window_minutes"] = max(1,(int(stored["image_rate_limit_window_seconds"])+59)//60)
            values.update({k:v for k,v in stored.items() if k in SCHEMA})
        seed_presets = not stored.get("image_presets_seeded")
        if seed_presets:
            presets = list(values["image_output_profiles"])
            existing_ids = {item["id"] for item in presets}
            presets.extend(item for item in starter_profiles() if item["id"] not in existing_ids)
            values["image_output_profiles"] = validated_profiles(presets[:24])
        if payload is not None:
            values.update(validate(payload))
            selected = values["default_image_output_profile"]
            if selected and selected not in {row["id"] for row in values["image_output_profiles"]}:
                raise ValueError("Select an existing default image processing preset.")
        if not row or seed_presets or payload is not None:
            connection.execute("INSERT INTO operational_settings VALUES (1, ?) ON CONFLICT(id) DO UPDATE SET value_json=excluded.value_json",
                               (json.dumps({**values,"image_presets_seeded":True}),))
            connection.commit()
    return {"schema": SCHEMA, "values": values}


def record_delivery(request_id: str, evidence: Dict[str, Any]):
    with db() as connection:
        connection.execute("CREATE TABLE IF NOT EXISTS request_delivery (request_id TEXT PRIMARY KEY, evidence_json TEXT NOT NULL)")
        existing = connection.execute("SELECT evidence_json FROM request_delivery WHERE request_id=?", (request_id,)).fetchone()
        previous = json.loads(existing["evidence_json"]) if existing else {}
        is_receipt = evidence.get("kind") == "client_receipt"
        if is_receipt:
            receipt = evidence
            evidence = {**previous, "client_receipt": receipt["client_receipt"], "receipt": receipt}
        elif previous.get("receipt"):
            evidence = {**evidence, "receipt": previous["receipt"], "client_receipt": previous["client_receipt"]}
        downloads = previous.get("media_downloads", [])
        is_download = evidence.get("kind") == "media_download"
        if is_download:
            downloads = (downloads + [evidence])[-20:]
            evidence = previous
        if downloads:
            evidence = {**evidence, "media_downloads": downloads}
        connection.execute(
            "INSERT INTO request_delivery VALUES (?, ?) ON CONFLICT(request_id) DO UPDATE SET evidence_json=excluded.evidence_json",
            (request_id, json_text(evidence)),
        )
        connection.commit()
    if is_download or is_receipt:
        return
    ok = evidence["body_send_complete"] and not evidence["disconnect_observed"] and not evidence["error_type"]
    if not ok:
        update(request_id, "client_transport_interrupted", "failed",
               error_text="Response transfer interrupted; provider may already have completed. Do not blindly regenerate.")
    elif (evidence.get("http_status") or 500) < 400:
        update(request_id, "response_sent", "complete")


def request_overview_by_id(request_id: str):
    with db() as connection:
        row = connection.execute("""
            SELECT request_id,created_at,updated_at,provider,model,endpoint,status,stage,key_suffix,
                   audio_owner_id,image_count,target_json,substr(error_text,1,1200) AS error_text
            FROM request_logs WHERE request_id=?
        """, (request_id,)).fetchone()
    if not row:
        return None
    item = dict(row)
    try:
        item["target"] = json.loads(item.pop("target_json") or "{}")
    except ValueError:
        item["target"] = {}
    delivery = delivery_evidence(request_id)
    item["delivery"] = {key: delivery[key] for key in ("http_status","body_send_complete","disconnect_observed") if key in delivery}
    return item


def request_detail_by_id(request_id: str):
    with db() as connection:
        row = connection.execute("SELECT * FROM request_logs WHERE request_id=?", (request_id,)).fetchone()
    if not row:
        return None
    item = dict(row)
    for field in list(item):
        if field.endswith("_json"):
            try:
                item[field[:-5]] = json.loads(item.pop(field) or "null")
            except ValueError:
                item[field[:-5]] = None
    item["delivery"] = delivery_evidence(request_id)
    return item


def delivery_evidence(request_id: str):
    with db() as connection:
        try:
            row = connection.execute("SELECT evidence_json FROM request_delivery WHERE request_id = ?", (request_id,)).fetchone()
        except sqlite3.OperationalError:
            return {}
    return json.loads(row["evidence_json"]) if row else {}


def readable(suffix: str) -> bool:
    with db() as connection:
        row = connection.execute(
            "SELECT readable FROM log_privacy WHERE key_suffix = ?", (suffix,)
        ).fetchone()
    return True if row is None else bool(row["readable"])


def set_readable(suffix: str, enabled: bool):
    with db() as connection:
        connection.execute(
            """
            INSERT INTO log_privacy(key_suffix, readable, updated_at) VALUES (?, ?, ?)
            ON CONFLICT(key_suffix) DO UPDATE
            SET readable = excluded.readable, updated_at = excluded.updated_at
            """,
            (suffix, 1 if enabled else 0, time.time()),
        )
        connection.commit()


def _profile_capability(endpoint: str) -> str:
    return {
        "create": "images.generate",
        "generation": "images.generate",
        "edit": "images.edit",
        "speech": "audio.speech",
        "transcription": "audio.transcribe",
        "translation": "audio.translate",
        "video": "video.generate",
        "chat": "chat",
        "embeddings": "embeddings",
    }.get(str(endpoint or "").lower(), str(endpoint or "unknown"))


def remember_successful_route(request_id: str, provider: str, endpoint: str, plan: Dict[str, Any]) -> Dict[str, Any]:
    """Store a reusable route recipe only after provider and client normalization succeed."""
    provider = str(provider or "").strip().lower()
    model = str(plan.get("model") or "").strip()
    if not provider or not model:
        return {}
    capability = _profile_capability(endpoint)
    controls = dict(
        plan.get("route_profile_query_controls")
        if plan.get("route_profile_query_controls") is not None
        else plan.get("query_controls") or {}
    )
    controls.pop("image_key", None)
    provider_params = redact(dict(controls.pop("provider_params", {}) or {}))
    controls = redact(controls)
    recipe = {
        "provider": provider,
        "model": model,
        "capability": capability,
        "endpoint": str(endpoint),
        "image_key": str(plan.get("image_key") or "images") if capability == "images.edit" else "",
        "controls": controls,
        "provider_params": provider_params,
    }
    # A successful request should establish one automatic route for a
    # provider/model/capability.  The first working recipe remains the route
    # until an administrator explicitly edits it; URI variations must not
    # create a new public model on every request.
    stable_key = f"auto:{provider}:{model}:{capability}"
    profile_id = hashlib.sha256(stable_key.encode("utf-8")).hexdigest()[:16]
    alias = f"{model}@{capability.replace('.', '-')}-auto"
    now = time.time()
    transport = str((plan.get("selected_transport") or ""))
    with db() as connection:
        existing = connection.execute(
            "SELECT * FROM route_profiles WHERE profile_id=?",
            (profile_id,),
        ).fetchone()
        if existing:
            connection.execute(
                """
                UPDATE route_profiles SET
                    updated_at=?, success_count=success_count + 1,
                    last_request_id=?, enabled=1
                WHERE profile_id=?
                """,
                (now, str(request_id or ""), profile_id),
            )
            connection.commit()
            stored = dict(existing)
            try:
                stored_controls = json.loads(stored.get("controls_json") or "{}")
            except (TypeError, ValueError):
                stored_controls = {}
            try:
                stored_provider_params = json.loads(stored.get("provider_params_json") or "{}")
            except (TypeError, ValueError):
                stored_provider_params = {}
            return {
                "provider": stored.get("provider") or provider,
                "model": stored.get("model") or model,
                "capability": stored.get("capability") or capability,
                "endpoint": stored.get("endpoint") or endpoint,
                "image_key": stored.get("image_key") or recipe["image_key"],
                "controls": stored_controls,
                "provider_params": stored_provider_params,
                "profile_id": profile_id,
                "alias": stored.get("alias") or alias,
                "reused": True,
            }
        try:
            connection.execute(
                """
                INSERT INTO route_profiles (
                    profile_id, alias, provider, model, capability, endpoint,
                    image_key, controls_json, provider_params_json, transport,
                    created_at, updated_at, success_count, last_request_id, enabled
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1, ?, 1)
                """,
                (
                    profile_id, alias, provider, model, capability, str(endpoint),
                    recipe["image_key"], json_text(controls), json_text(provider_params),
                    transport, now, now, str(request_id or ""),
                ),
            )
        except sqlite3.IntegrityError:
            # Preserve a manually-created alias with the same readable name.
            alias = f"{model}@{capability.replace('.', '-')}-auto-{profile_id[:8]}"
            connection.execute(
                """
                INSERT INTO route_profiles (
                    profile_id, alias, provider, model, capability, endpoint,
                    image_key, controls_json, provider_params_json, transport,
                    created_at, updated_at, success_count, last_request_id, enabled
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1, ?, 1)
                """,
                (
                    profile_id, alias, provider, model, capability, str(endpoint),
                    recipe["image_key"], json_text(controls), json_text(provider_params),
                    transport, now, now, str(request_id or ""),
                ),
            )
        connection.commit()
    return {**recipe, "profile_id": profile_id, "alias": alias, "created": True}


def route_profiles(provider: str = "", capability: str = "", include_disabled: bool = False) -> list:
    where = [] if include_disabled else ["enabled = 1"]
    values = []
    if provider:
        where.append("provider = ?")
        values.append(str(provider).lower())
    if capability:
        where.append("capability = ?")
        values.append(str(capability))
    clause = f"WHERE {' AND '.join(where)}" if where else ""
    with db() as connection:
        rows = [
            dict(row) for row in connection.execute(
                f"SELECT * FROM route_profiles {clause} ORDER BY updated_at DESC",
                values,
            )
        ]
    for row in rows:
        for field in ("controls_json", "provider_params_json"):
            try:
                row[field[:-5]] = json.loads(row.pop(field) or "{}")
            except Exception:
                row[field[:-5]] = {}
        row["updated_at_text"] = time.strftime(
            "%Y-%m-%d %H:%M:%S", time.localtime(float(row.get("updated_at") or 0))
        )
    return rows


def successful_model_catalog(provider: str = "", capability: str = "") -> list:
    """Aggregate every route that completed provider and client normalization."""
    grouped: Dict[tuple, Dict[str, Any]] = {}
    for profile in route_profiles(provider=provider, capability=capability, include_disabled=True):
        provider_name = str(profile.get("provider") or "unknown")
        model = str(profile.get("model") or "unknown")
        capability_name = str(profile.get("capability") or "unknown")
        key = (provider_name, model, capability_name)
        item = grouped.setdefault(key, {
            "provider": provider_name,
            "model": model,
            "capability": capability_name,
            "endpoint": str(profile.get("endpoint") or ""),
            "status": "passed",
            "success_count": 0,
            "route_variants": 0,
            "last_success": 0.0,
            "image_keys": [],
            "aliases": [],
            "transports": [],
            "query_patterns": [],
        })
        item["success_count"] += max(1, int(profile.get("success_count") or 1))
        item["route_variants"] += 1
        updated_at = float(profile.get("updated_at") or 0)
        item["last_success"] = max(item["last_success"], updated_at)
        for field, value in (
            ("image_keys", profile.get("image_key")),
            ("aliases", profile.get("alias")),
            ("transports", profile.get("transport")),
        ):
            if value and value not in item[field]:
                item[field].append(value)
        query_pattern = {
            "profile_id": profile.get("profile_id"),
            "alias": profile.get("alias"),
            "endpoint": profile.get("endpoint"),
            "image_key": profile.get("image_key") or "",
            "transport": profile.get("transport") or "",
            "controls": profile.get("controls") or {},
            "provider_params": profile.get("provider_params") or {},
        }
        if query_pattern not in item["query_patterns"]:
            item["query_patterns"].append(query_pattern)
    result = []
    for item in grouped.values():
        item["last_success_text"] = time.strftime(
            "%Y-%m-%d %H:%M:%S", time.localtime(item.pop("last_success") or 0)
        )
        result.append(item)
    return sorted(result, key=lambda item: (item["last_success_text"], item["success_count"]), reverse=True)


def replace_provider_catalog(provider: str, entries: list) -> int:
    """Replace one provider's discoverable model catalog atomically."""
    provider = str(provider or "").strip().lower()
    if not provider:
        raise ValueError("Provider catalog requires a provider name.")
    fetched_at = time.time()
    with db() as connection:
        connection.execute("DELETE FROM provider_catalog WHERE provider = ?", (provider,))
        for entry in entries or []:
            model = str(entry.get("model") or "").strip()
            capability = str(entry.get("capability") or "").strip()
            task = str(entry.get("task") or "").strip()
            if not model or not capability or not task:
                continue
            connection.execute(
                """
                INSERT INTO provider_catalog (
                    provider, model, capability, task, status,
                    provider_mappings_json, model_created_at, fetched_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    provider,
                    model,
                    capability,
                    task,
                    str(entry.get("status") or "live"),
                    json_text(entry.get("provider_mappings") or []),
                    entry.get("model_created_at"),
                    fetched_at,
                ),
            )
        connection.commit()
    return len(entries or [])


def provider_catalog(provider: str = "", capability: str = "") -> list:
    where = []
    values = []
    if provider:
        where.append("provider = ?")
        values.append(str(provider).strip().lower())
    if capability:
        where.append("capability = ?")
        values.append(str(capability).strip())
    clause = f"WHERE {' AND '.join(where)}" if where else ""
    with db() as connection:
        rows = [
            dict(row)
            for row in connection.execute(
                f"SELECT * FROM provider_catalog {clause} ORDER BY capability, model",
                values,
            )
        ]
    for row in rows:
        try:
            row["provider_mappings"] = json.loads(row.pop("provider_mappings_json") or "[]")
        except Exception:
            row["provider_mappings"] = []
    return rows


def resolve_provider_catalog(provider: str, model: str, capability: str = "") -> Optional[Dict[str, Any]]:
    where = ["provider = ?", "model = ?", "status = 'live'"]
    values = [str(provider or "").strip().lower(), str(model or "").strip()]
    if capability:
        where.append("capability = ?")
        values.append(str(capability).strip())
    with db() as connection:
        row = connection.execute(
            f"SELECT * FROM provider_catalog WHERE {' AND '.join(where)} LIMIT 1",
            values,
        ).fetchone()
    if not row:
        return None
    result = dict(row)
    try:
        result["provider_mappings"] = json.loads(result.pop("provider_mappings_json") or "[]")
    except Exception:
        result["provider_mappings"] = []
    return result


def save_route_profile(payload: Dict[str, Any]) -> Dict[str, Any]:
    """Create or update one explicit route profile after dashboard validation."""
    profile_id = str(payload.get("profile_id") or "").strip()
    provider = str(payload.get("provider") or "").strip().lower()
    alias = str(payload.get("alias") or "").strip()
    model = str(payload.get("model") or "").strip()
    capability = str(payload.get("capability") or "images.generate").strip()
    endpoint = str(payload.get("endpoint") or "").strip()
    image_key = str(payload.get("image_key") or "").strip()
    transport = str(payload.get("transport") or "").strip().lower()
    enabled = str(payload.get("enabled", True)).lower() not in ("0", "false", "no", "off")
    controls = payload.get("controls") or {}
    provider_params = payload.get("provider_params") or {}

    if not re.fullmatch(r"[a-z0-9_-]{1,64}", provider):
        raise ValueError("Provider must contain only lowercase letters, numbers, underscore, or dash.")
    if not alias or len(alias) > 240 or any(ord(char) < 32 for char in alias):
        raise ValueError("Alias is required and must not contain control characters.")
    if not model or len(model) > 500 or any(ord(char) < 32 for char in model):
        raise ValueError("Provider model is required and must not contain control characters.")
    allowed_capabilities = {
        "images.generate", "images.edit", "audio.speech", "audio.transcribe",
        "audio.translate", "video.generate", "chat", "embeddings",
    }
    if capability not in allowed_capabilities:
        raise ValueError("Unsupported capability.")
    if capability == "images.edit" and not image_key:
        image_key = "images"
    if capability != "images.edit":
        image_key = ""
    if not endpoint:
        endpoint = {
            "images.generate": "create", "images.edit": "edit",
            "audio.speech": "speech", "audio.transcribe": "transcription",
            "audio.translate": "translation", "video.generate": "video",
            "chat": "chat", "embeddings": "embeddings",
        }[capability]
    if image_key and not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_.-]{0,127}", image_key):
        raise ValueError("Image field must be a provider parameter name such as images or input_image.")
    if not isinstance(controls, dict) or not isinstance(provider_params, dict):
        raise ValueError("Controls and provider parameters must each be JSON objects.")
    if capability != "images.edit":
        edit_only = sorted(
            str(key) for key in provider_params
            if str(key).strip().lower() in EDIT_ONLY_PROFILE_KEYS
        )
        if edit_only:
            raise ValueError(
                "Generation profiles cannot contain edit-only provider fields: "
                + ", ".join(edit_only)
            )
    if transport not in ("", "sdk", "rest", "curl"):
        raise ValueError("Transport must be sdk, rest, curl, or blank.")

    now = time.time()
    with db() as connection:
        existing = None
        if profile_id:
            existing = connection.execute(
                "SELECT * FROM route_profiles WHERE profile_id = ?", (profile_id,)
            ).fetchone()
            if not existing:
                raise ValueError("Saved profile was not found.")
        else:
            profile_id = uuid.uuid4().hex[:16]
        try:
            connection.execute(
                """
                INSERT INTO route_profiles (
                    profile_id, alias, provider, model, capability, endpoint,
                    image_key, controls_json, provider_params_json, transport,
                    created_at, updated_at, success_count, last_request_id, enabled
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(profile_id) DO UPDATE SET
                    alias = excluded.alias,
                    provider = excluded.provider,
                    model = excluded.model,
                    capability = excluded.capability,
                    endpoint = excluded.endpoint,
                    image_key = excluded.image_key,
                    controls_json = excluded.controls_json,
                    provider_params_json = excluded.provider_params_json,
                    transport = excluded.transport,
                    updated_at = excluded.updated_at,
                    enabled = excluded.enabled
                """,
                (
                    profile_id, alias, provider, model, capability, endpoint,
                    image_key, json_text(controls), json_text(provider_params), transport,
                    float(existing["created_at"]) if existing else now, now,
                    int(existing["success_count"]) if existing else 0,
                    str(existing["last_request_id"] or "") if existing else "manual",
                    1 if enabled else 0,
                ),
            )
            connection.commit()
        except sqlite3.IntegrityError as exc:
            raise ValueError(f"That provider and alias combination already exists: {provider}:{alias}") from exc
    return next(
        item for item in route_profiles(include_disabled=True)
        if item.get("profile_id") == profile_id
    )


def dashboard_write_authorized(request: Request) -> bool:
    supplied = request.headers.get("x-tank-dashboard-key", "")
    return bool(DASHBOARD_ADMIN_KEY and supplied) and secrets.compare_digest(
        supplied, DASHBOARD_ADMIN_KEY
    )


def resolve_route_profile(provider: str, alias: str, capability: str = "") -> Any:
    provider = str(provider or "").lower().strip()
    alias = str(alias or "").strip()
    if not provider or not alias:
        return None
    where = ["provider = ?", "alias = ?", "enabled = 1"]
    values = [provider, alias]
    if capability:
        where.append("capability = ?")
        values.append(str(capability))
    with db() as connection:
        row = connection.execute(
            f"SELECT * FROM route_profiles WHERE {' AND '.join(where)} ORDER BY updated_at DESC LIMIT 1",
            values,
        ).fetchone()
    if not row:
        return None
    result = dict(row)
    for field in ("controls_json", "provider_params_json"):
        try:
            result[field[:-5]] = json.loads(result.pop(field) or "{}")
        except Exception:
            result[field[:-5]] = {}
    return result
    prune()


def prune():
    now = time.time()
    with db() as connection:
        connection.execute(
            "DELETE FROM request_logs WHERE created_at < ?",
            (now - RETENTION_DAYS * 86400,),
        )
        connection.execute(
            """
            DELETE FROM request_logs
            WHERE created_at < ?
              AND key_suffix IN (
                  SELECT key_suffix FROM log_privacy WHERE readable = 0
              )
            """,
            (now - HIDDEN_RETENTION_DAYS * 86400,),
        )
        connection.execute(
            "DELETE FROM query_executions WHERE created_at < ?",
            (now - RETENTION_DAYS * 86400,),
        )
        connection.execute(
            "DELETE FROM inbound_captures WHERE created_at < ?",
            (now - RETENTION_DAYS * 86400,),
        )
        connection.commit()


def overview_stats() -> Dict[str, Any]:
    """Counters for the landing page without loading request JSON into Python."""
    with db() as connection:
        totals = {str(row["status"]):row["n"] for row in connection.execute(
            "SELECT status,COUNT(*) AS n FROM request_logs GROUP BY status")}
        model_count = connection.execute(
            "SELECT COUNT(*) FROM (SELECT provider,model FROM request_logs GROUP BY provider,model)"
        ).fetchone()[0]
        output_count = connection.execute("""
            SELECT COALESCE(SUM(CASE WHEN json_valid(return_json)
                THEN json_array_length(return_json,'$.data') ELSE 0 END),0)
            FROM request_logs WHERE status='complete' AND endpoint IN
                ('generation','create','edit','images/generations','images/edits')
        """).fetchone()[0]
    return {"totals":totals,"unique_models":model_count,"output_images":output_count}


def stats() -> Dict[str, Any]:
    with db() as connection:
        totals = {
            row["status"]: row["count"]
            for row in connection.execute(
                "SELECT status, COUNT(*) AS count FROM request_logs GROUP BY status"
            )
        }
        providers = [
            dict(row) for row in connection.execute(
                """
                SELECT provider, COUNT(*) AS count,
                    SUM(CASE WHEN status = 'complete' THEN 1 ELSE 0 END) AS complete,
                    SUM(CASE WHEN status = 'failed' THEN 1 ELSE 0 END) AS failed
                FROM request_logs GROUP BY provider ORDER BY count DESC
                """
            )
        ]
        raw_model_rows = [
            dict(row) for row in connection.execute(
                """
                SELECT provider, model, status, controls_json, return_json,
                       created_at, endpoint
                FROM request_logs
                ORDER BY created_at DESC
                """
            )
        ]
        raw_query_rows = [
            dict(row) for row in connection.execute(
                """
                SELECT provider, model, parameter, value_json, source, outcome,
                       COUNT(*) AS uses, MAX(created_at) AS last_used
                FROM query_executions
                WHERE outcome IN ('passed', 'failed')
                GROUP BY provider, model, parameter, value_json, source, outcome
                ORDER BY last_used DESC
                """
            )
        ]
        schema_rows = [
            dict(row) for row in connection.execute(
                """
                SELECT provider, model, source_url, fetched_at, schema_hash,
                       status, normalized_json, error_text
                FROM schema_profiles ORDER BY fetched_at DESC
                """
            )
        ]
        route_profile_rows = [
            dict(row) for row in connection.execute(
                """
                SELECT profile_id, alias, provider, model, capability, endpoint,
                       image_key, controls_json, provider_params_json,
                       transport, updated_at, success_count, enabled
                FROM route_profiles ORDER BY updated_at DESC
                """
            )
        ]
        runtime_profile_rows = [
            dict(row) for row in connection.execute(
                """
                SELECT provider, model, capability, profile_json, updated_at,
                       success_count, last_request_id
                FROM provider_runtime_profiles WHERE capability NOT LIKE 'images.contract:%' ORDER BY updated_at DESC
                """
            )
        ]
    models: Dict[str, Dict[str, Any]] = {}
    query_profiles: Dict[tuple, Dict[str, Any]] = {}
    output_images = 0
    recent = []
    for row in raw_model_rows:
        provider = str(row.get("provider") or "unknown")
        model = str(row.get("model") or "unknown")
        model_key = f"{provider}:{model}"
        model_stats = models.setdefault(
            model_key,
            {
                "provider": provider,
                "model": model,
                "requests": 0,
                "complete": 0,
                "failed": 0,
                "output_images": 0,
            },
        )
        model_stats["requests"] += 1
        status = str(row.get("status") or "incomplete")
        if status in ("complete", "failed"):
            model_stats[status] += 1
        try:
            return_payload = json.loads(row.get("return_json") or "null")
            output_count = len((return_payload or {}).get("data") or []) if isinstance(return_payload, dict) else 0
        except Exception:
            output_count = 0
        model_stats["output_images"] += output_count
        output_images += output_count
        try:
            controls = json.loads(row.get("controls_json") or "{}")
        except Exception:
            controls = {}
        if isinstance(controls, dict):
            expanded_controls = {}
            for parameter, value in controls.items():
                if parameter == "provider_params" and isinstance(value, dict):
                    expanded_controls.update(value)
                else:
                    expanded_controls[parameter] = value
            for parameter, value in expanded_controls.items():
                normalized_value = json.dumps(value, ensure_ascii=False, sort_keys=True)
                profile_key = (provider, model, str(parameter), normalized_value)
                profile = query_profiles.setdefault(
                    profile_key,
                    {
                        "provider": provider,
                        "model": model,
                        "parameter": str(parameter),
                        "value": value,
                        "uses": 0,
                    },
                )
                profile["uses"] += 1
        if len(recent) < 20:
            recent.append({
                "provider": provider,
                "model": model,
                "endpoint": row.get("endpoint"),
                "status": status,
                "created_at": time.strftime(
                    "%Y-%m-%d %H:%M:%S",
                    time.localtime(float(row.get("created_at") or 0)),
                ),
            })
    disk = shutil.disk_usage(BASE_DIR)
    cpu = psutil.cpu_percent(interval=None) if psutil else None
    memory = psutil.virtual_memory() if psutil else None
    passed_queries = []
    failed_queries = []
    for row in raw_query_rows:
        try:
            row["value"] = json.loads(row.pop("value_json") or "null")
        except Exception:
            row["value"] = row.pop("value_json", None)
        row["last_used_text"] = time.strftime(
            "%Y-%m-%d %H:%M:%S", time.localtime(float(row.pop("last_used") or 0))
        )
        (passed_queries if row.get("outcome") == "passed" else failed_queries).append(row)
    schemas = []
    for row in schema_rows:
        try:
            row["normalized"] = json.loads(row.pop("normalized_json") or "null")
        except Exception:
            row["normalized"] = row.pop("normalized_json", None)
        row["fetched_at_text"] = time.strftime(
            "%Y-%m-%d %H:%M:%S", time.localtime(float(row.get("fetched_at") or 0))
        )
        schemas.append(row)
    profiles = []
    for row in route_profile_rows:
        for field in ("controls_json", "provider_params_json"):
            try:
                row[field[:-5]] = json.loads(row.pop(field) or "{}")
            except Exception:
                row[field[:-5]] = {}
        row["updated_at_text"] = time.strftime(
            "%Y-%m-%d %H:%M:%S", time.localtime(float(row.pop("updated_at") or 0))
        )
        profiles.append(row)
    runtime_profiles = []
    for row in runtime_profile_rows:
        try:
            row["profile"] = json.loads(row.pop("profile_json") or "{}")
        except Exception:
            row["profile"] = {}
        row["updated_at_text"] = time.strftime(
            "%Y-%m-%d %H:%M:%S", time.localtime(float(row.pop("updated_at") or 0))
        )
        runtime_profiles.append(row)
    successful_catalog = successful_model_catalog()
    catalog_summary_map: Dict[tuple, Dict[str, Any]] = {}
    for item in successful_catalog:
        key = (item["provider"], item["capability"])
        summary = catalog_summary_map.setdefault(key, {
            "provider": item["provider"],
            "capability": item["capability"],
            "status": "passed",
            "count": 0,
            "success_count": 0,
        })
        summary["count"] += 1
        summary["success_count"] += int(item.get("success_count") or 0)
    catalog_summary = sorted(
        catalog_summary_map.values(), key=lambda row: (row["provider"], row["capability"])
    )
    return {
        "core_version": CORE_VERSION,
        "dashboard_version": DASHBOARD_VERSION,
        "totals": totals,
        "providers": providers,
        "models": sorted(models.values(), key=lambda item: item["requests"], reverse=True),
        "query_profiles": sorted(query_profiles.values(), key=lambda item: item["uses"], reverse=True),
        "passed_queries": passed_queries,
        "failed_queries": failed_queries,
        "schema_profiles": schemas,
        "route_profiles": profiles,
        "runtime_profiles": runtime_profiles,
        "catalog_summary": catalog_summary,
        "catalog_model_count": len({(row["provider"], row["model"]) for row in successful_catalog}),
        "catalog_providers": sorted({row["provider"] for row in successful_catalog}),
        "output_images": output_images,
        "recent": recent,
        "cpu_percent": cpu,
        "memory_percent": memory.percent if memory else None,
        "memory_total_gb": round(memory.total / 1024 ** 3, 2) if memory else None,
        "disk_percent": round((disk.used / disk.total) * 100, 1) if disk.total else 0,
        "disk_free_gb": round(disk.free / 1024 ** 3, 2),
        "database_path": str(DB_PATH),
        "dashboard_writes": "enabled" if DASHBOARD_ADMIN_KEY else "disabled",
        "runtime": RUNTIME,
    }


def rows(suffix: str, status: str, sort: str, limit: int, search: str = "") -> list:
    suffix = normalized_suffix(suffix)
    if not suffix or not readable(suffix):
        return []
    where = ["key_suffix = ?"]
    values = [suffix]
    if status in ("complete", "failed", "incomplete"):
        where.append("status = ?")
        values.append(status)
    needle = str(search or "").strip().lower()[:256]
    if needle:
        where.append("(lower(request_id || ' ' || coalesce(provider,'') || ' ' || coalesce(endpoint,'') || ' ' || coalesce(model,'') || ' ' || coalesce(path,'') || ' ' || coalesce(client_ip,'') || ' ' || coalesce(prompt,'') || ' ' || coalesce(stage,'') || ' ' || coalesce(error_text,'') || ' ' || coalesce(query,'') || ' ' || coalesce(source_json,'') || ' ' || coalesce(target_json,'') || ' ' || coalesce(controls_json,'') || ' ' || coalesce(input_json,'') || ' ' || coalesce(provider_attempts_json,'') || ' ' || coalesce(provider_result_json,'') || ' ' || coalesce(return_json,'') || ' ' || coalesce(request_capture_json,'')) LIKE ?)")
        values.append("%" + needle + "%")
    direction = "ASC" if sort == "oldest" else "DESC"
    values.append(max(1, min(5000, int(limit))))
    query = (
        "SELECT * FROM request_logs WHERE "
        + " AND ".join(where)
        + f" ORDER BY created_at {direction} LIMIT ?"
    )
    result = []
    with db() as connection:
        for row in connection.execute(query, values):
            item = dict(row)
            item["created_at_text"] = time.strftime(
                "%Y-%m-%d %H:%M:%S", time.localtime(item["created_at"])
            )
            for field in (
                "source_json", "target_json", "controls_json", "input_json",
                "provider_attempts_json", "provider_result_json", "return_json", "request_capture_json",
            ):
                try:
                    item[field[:-5]] = json.loads(item.get(field) or "null")
                except Exception:
                    item[field[:-5]] = item.get(field)
                item.pop(field, None)
            item.pop("key_suffix", None)
            result.append(item)
    return result


def rows_all(status: str = "", sort: str = "newest", limit: int = 500, search: str = "") -> list:
    """Administrator-only caller helper; API authorization lives in control_plane."""
    where = []
    values = []
    if status in ("complete", "failed", "incomplete"):
        where.append("status = ?")
        values.append(status)
    needle = str(search or "").strip().lower()[:256]
    if needle:
        where.append("(lower(request_id || ' ' || coalesce(provider,'') || ' ' || coalesce(endpoint,'') || ' ' || coalesce(model,'') || ' ' || coalesce(path,'') || ' ' || coalesce(client_ip,'') || ' ' || coalesce(prompt,'') || ' ' || coalesce(stage,'') || ' ' || coalesce(error_text,'') || ' ' || coalesce(query,'') || ' ' || coalesce(source_json,'') || ' ' || coalesce(target_json,'') || ' ' || coalesce(controls_json,'') || ' ' || coalesce(input_json,'') || ' ' || coalesce(provider_attempts_json,'') || ' ' || coalesce(provider_result_json,'') || ' ' || coalesce(return_json,'') || ' ' || coalesce(request_capture_json,'')) LIKE ?)")
        values.append("%" + needle + "%")
    direction = "ASC" if sort == "oldest" else "DESC"
    values.append(max(1, min(5000, int(limit))))
    query = "SELECT * FROM request_logs"
    if where:
        query += " WHERE " + " AND ".join(where)
    query += f" ORDER BY created_at {direction} LIMIT ?"
    result = []
    with db() as connection:
        for row in connection.execute(query, values):
            item = dict(row)
            item["created_at_text"] = time.strftime(
                "%Y-%m-%d %H:%M:%S", time.localtime(item["created_at"])
            )
            item["key_suffix"] = item.get("key_suffix") or ""
            for field in (
                "source_json", "target_json", "controls_json", "input_json",
                "provider_attempts_json", "provider_result_json", "return_json", "request_capture_json",
            ):
                try:
                    item[field[:-5]] = json.loads(item.get(field) or "null")
                except Exception:
                    item[field[:-5]] = item.get(field)
                item.pop(field, None)
            result.append(item)
    return result


def log_summaries(suffixes, status="", sort="newest", limit=100, search="", owner_id=None):
    """Read request headers independently of payload and retained media size."""
    fields = ("request_id", "created_at", "updated_at", "provider", "model", "endpoint",
              "path", "stage", "status", "image_count", "ui_task_id")
    clauses, args = [], []
    if suffixes is not None:
        suffixes = tuple(dict.fromkeys(normalized_suffix(value) for value in suffixes if value))
        owner_clause = "audio_owner_id=?" if owner_id else ""
        suffix_clause = "key_suffix IN (" + ",".join("?" for _ in suffixes) + ")" if suffixes else ""
        visibility = " OR ".join(part for part in (owner_clause, suffix_clause) if part)
        if not visibility:
            return []
        clauses.append("(" + visibility + ")")
        if owner_id:
            args.append(int(owner_id))
        args.extend(suffixes)
    if status in {"complete", "failed", "incomplete"}:
        clauses.append("status=?")
        args.append(status)
    if search.strip():
        searchable = (*fields, "prompt", "error_text", "query", "request_capture_json",
                      "provider_attempts_json", "provider_result_json")
        clauses.append("(" + " OR ".join(f"instr(lower(COALESCE({field},'')),?)>0" for field in searchable) + ")")
        args.extend([search.strip().lower()[:256]] * len(searchable))
    condition = " WHERE " + " AND ".join(clauses) if clauses else ""
    direction = "ASC" if sort == "oldest" else "DESC"
    with db() as connection:
        rows = connection.execute(
            "SELECT " + ",".join(fields) + ", substr(error_text,1,500) AS error_text"
            + " FROM request_logs" + condition + f" ORDER BY created_at {direction} LIMIT ?",
            (*args, max(1, min(500, int(limit)))),
        ).fetchall()
    return [dict(row) for row in rows]


def dashboard_html(request: Request) -> str:
    raw_base = str(request.base_url).rstrip("/")
    base = html.escape(raw_base)
    base_json = json.dumps(raw_base, ensure_ascii=True).replace("</", "<\\/")
    query_reference_json = json.dumps(QUERY_CONTROL_REFERENCE, ensure_ascii=True).replace("</", "<\\/")
    return f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>4MY Technologies Media Proxy</title>
<style>
:root{{--bg:#0e1011;--band:#151819;--panel:#1d2122;--line:#353b3d;--text:#f2f4f1;--muted:#aeb6b3;--mint:#55d6b3;--blue:#72a7ff;--amber:#edbd62;--red:#ec7474}}
*{{box-sizing:border-box}}body{{margin:0;background:var(--bg);color:var(--text);font-family:Inter,Segoe UI,Arial,sans-serif;letter-spacing:0}}
a{{color:var(--mint)}}code,pre{{font-family:Consolas,monospace}}header{{position:sticky;top:0;z-index:1000;background:var(--band);border-bottom:1px solid var(--line)}}
.wrap{{max-width:1480px;margin:auto;padding:20px}}h1{{font-size:34px;margin:0 0 8px}}h2{{font-size:19px;margin:0 0 14px}}p{{color:var(--muted);margin:5px 0}}
.version{{display:flex;gap:9px;flex-wrap:wrap;margin-top:14px}}.version span{{border:1px solid var(--line);padding:6px 9px;border-radius:5px;color:var(--muted)}}
.metrics{{display:grid;grid-template-columns:repeat(auto-fit,minmax(190px,1fr));gap:10px;margin:18px 0}}
.metric,.route{{background:var(--panel);border:1px solid var(--line);border-radius:7px;padding:14px}}.value{{font-size:27px;font-weight:700;margin-top:8px}}
.meter{{height:7px;background:#292e30;margin-top:12px;border-radius:4px;overflow:hidden}}.fill{{height:100%;width:0;background:var(--mint)}}.blue{{background:var(--blue)}}.amber{{background:var(--amber)}}.red{{background:var(--red)}}
.section{{border-top:1px solid var(--line);padding:20px 0}}.routes{{display:grid;grid-template-columns:repeat(auto-fit,minmax(300px,1fr));gap:10px}}
.route code{{display:block;color:var(--mint);overflow-wrap:anywhere;margin-top:7px}}.guide{{display:grid;grid-template-columns:repeat(auto-fit,minmax(320px,1fr));gap:14px}}
.query{{background:#111415;border:1px solid var(--line);border-radius:5px;padding:10px;margin:6px 0;overflow-wrap:anywhere}}
.logbar{{display:grid;grid-template-columns:minmax(180px,1fr) 150px 130px auto;gap:8px}}input,select,button{{background:#111415;color:var(--text);border:1px solid var(--line);border-radius:5px;padding:10px}}
button{{cursor:pointer;background:var(--mint);color:#08110e;font-weight:700}}button.secondary{{background:transparent;color:var(--text)}}#records{{display:grid;gap:8px;margin-top:12px}}
.sectionhead{{display:flex;align-items:center;justify-content:space-between;gap:12px;margin-bottom:12px}}.sectionhead h2{{margin:0}}
.iconbutton{{width:38px;height:38px;padding:0;font-size:22px;line-height:1}}dialog{{width:min(760px,calc(100% - 28px));border:1px solid var(--line);border-radius:7px;background:var(--panel);color:var(--text);padding:0}}dialog::backdrop{{background:rgba(0,0,0,.72)}}
.editor{{padding:18px}}.editorgrid{{display:grid;grid-template-columns:1fr 1fr;gap:12px}}label{{display:grid;gap:6px;color:var(--muted);font-size:13px}}textarea{{min-height:110px;resize:vertical;background:#111415;color:var(--text);border:1px solid var(--line);border-radius:5px;padding:10px;font-family:Consolas,monospace}}.wide{{grid-column:1/-1}}.actions{{display:flex;justify-content:flex-end;gap:8px;margin-top:16px}}.check{{display:flex;align-items:center;gap:8px}}.check input{{width:18px;height:18px}}
.record{{background:var(--panel);border-left:4px solid var(--blue);padding:12px;border-radius:4px}}.record.failed{{border-color:var(--red)}}.record.complete{{border-color:var(--mint)}}
details{{margin-top:8px}}pre{{white-space:pre-wrap;overflow-wrap:anywhere;color:#d5ddd9;background:#111415;padding:10px;border-radius:4px;max-height:430px;overflow:auto}}
.tablewrap{{overflow:auto;border:1px solid var(--line);border-radius:6px}}table{{width:100%;border-collapse:collapse;min-width:720px}}th,td{{padding:10px;text-align:left;border-bottom:1px solid var(--line)}}th{{color:var(--muted);font-size:12px;text-transform:uppercase}}tbody tr:last-child td{{border-bottom:0}}.state-complete{{color:var(--mint)}}.state-failed{{color:var(--red)}}
.tabs{{display:flex;gap:8px;margin:0 0 12px}}.tabs button{{background:transparent;color:var(--text)}}.tabs button.active{{background:var(--mint);color:#08110e}}.tabpanel{{display:none}}.tabpanel.active{{display:block}}
.tabs{{flex-wrap:wrap}}.buildergrid{{display:grid;grid-template-columns:repeat(4,minmax(150px,1fr));gap:10px;align-items:end}}.buildergrid .span2{{grid-column:span 2}}
.builderparams{{display:grid;gap:7px;margin:12px 0}}.paramrow{{display:grid;grid-template-columns:minmax(150px,1fr) minmax(180px,2fr) 100px 42px;gap:8px;align-items:center;background:#111415;border:1px solid var(--line);border-radius:5px;padding:8px}}
.urioutput{{display:grid;grid-template-columns:150px minmax(0,1fr) 80px;gap:8px;align-items:center;margin-top:8px}}.urioutput code{{display:block;overflow-wrap:anywhere;color:var(--mint);background:#111415;border:1px solid var(--line);padding:10px;border-radius:5px}}
.discoverybar{{display:grid;grid-template-columns:minmax(220px,1fr) minmax(240px,1.4fr) auto;gap:10px;align-items:end}}.discoveryselect{{width:100%;min-height:44px}}
.discoverydetail{{margin-top:12px;border:1px solid var(--line);border-radius:6px;background:#111415;padding:14px}}.taggrid{{display:grid;grid-template-columns:minmax(150px,.6fr) minmax(240px,2fr) minmax(120px,.5fr);gap:1px;background:var(--line);border:1px solid var(--line);margin-top:10px}}.taggrid>*{{background:#111415;padding:9px;overflow-wrap:anywhere}}
@media(max-width:720px){{.logbar,.editorgrid{{grid-template-columns:1fr}}.wide{{grid-column:auto}}h1{{font-size:28px}}}}
@media(max-width:900px){{.buildergrid{{grid-template-columns:1fr 1fr}}.paramrow,.discoverybar{{grid-template-columns:1fr}}.urioutput{{grid-template-columns:1fr}}.taggrid{{grid-template-columns:1fr}}}}
</style>
</head>
<body>
<header><div class="wrap"><h1>4MY Technologies Media Proxy</h1>
<p>OpenAI-compatible image and audio routing across Replicate, WaveSpeed, Venice, and Hugging Face, with schema-aware provider translation and response normalization.</p>
<p><a href="https://4my.io">4my.io</a></p>
<div class="version"><span>4My Model Router <b>15.6.3-r5.20.25 · Cloud model router</b></span><span id="liveStatus">Telemetry loading</span><span>OpenAI envelope</span><span>IPv4 + IPv6</span></div></div></header>
<main class="wrap">
<div class="metrics">
<div class="metric"><p>Completed</p><div class="value" id="complete">0</div></div>
<div class="metric"><p>Failed</p><div class="value" id="failed">0</div></div>
<div class="metric"><p>Models Seen</p><div class="value" id="modelCount">0</div></div>
<div class="metric"><p>Saved Profiles</p><div class="value" id="profileCount">0</div></div>
<div class="metric"><p>Learned Rules</p><div class="value" id="runtimeCount">0</div></div>
<div class="metric"><p>Schemas Cached</p><div class="value" id="schemaCount">0</div></div>
<div class="metric"><p>Successful Models</p><div class="value" id="catalogCount">0</div></div>
<div class="metric"><p>Images Returned</p><div class="value" id="imageCount">0</div></div>
<div class="metric"><p>CPU</p><div class="value" id="cpu">--</div><div class="meter"><div class="fill blue" id="cpuBar"></div></div></div>
<div class="metric"><p>Memory</p><div class="value" id="memory">--</div><div class="meter"><div class="fill amber" id="memoryBar"></div></div></div>
<div class="metric"><p>Disk</p><div class="value" id="disk">--</div><div class="meter"><div class="fill" id="diskBar"></div></div></div>
</div>
<section class="section"><h2>Provider Endpoints</h2><div class="routes">
{''.join(f'<div class="route"><b>{p}</b><code>{base}/{p}/v1/models</code><code>{base}/{p}/v1/images/generations</code><code>{base}/{p}/v1/images/edits</code><code>{base}/{p}/v1/audio/speech</code><code>{base}/{p}/v1/audio/transcriptions</code><code>{base}/{p}/v1/audio/translations</code><code>{base}/{p}/v1/images/edits?imgkey=images&amp;params={{...}}</code></div>' for p in ('replicate','wavespeed','venice','huggingface'))}
</div></section>
<section class="section" id="modelDiscoverySection"><h2>OpenAI Model Discovery</h2><p>Select the exact <code>/v1/models</code> endpoint used by the client. Each dropdown entry is one saved working route variation, not only a provider model name.</p>
<div class="discoverybar">
<label>Models endpoint<select id="discoveryEndpoint" onchange="loadModelDiscovery()"><option value="/v1/models">All providers · /v1/models</option><option value="/replicate/v1/models">Replicate · /replicate/v1/models</option><option value="/wavespeed/v1/models">WaveSpeed · /wavespeed/v1/models</option><option value="/venice/v1/models">Venice · /venice/v1/models</option><option value="/huggingface/v1/models">Hugging Face · /huggingface/v1/models</option></select></label>
<label>Search models<input id="discoverySearch" placeholder="Model, provider, capability, image key, or parameter" oninput="renderModelDiscovery()"></label>
<button type="button" onclick="loadModelDiscovery()">Refresh models</button>
</div>
<label style="margin-top:10px">Model returned by this endpoint<select id="discoveryModel" class="discoveryselect" onchange="renderSelectedModel()"><option value="">No saved models loaded</option></select></label>
<div id="discoveryDetail" class="discoverydetail"><p>Select a model profile to see its complete client setup and every saved tag.</p></div>
</section>
<section class="section"><h2>Query Controls</h2><div class="guide">
<div><p>Edit image field</p><div class="query">?imgkey=images</div><div class="query">?imgkey=image_input</div><p><code>imgkey</code> is the one standalone image-field selector and only applies to image edits.</p></div>
<div><p>Every other setting</p><div class="query">?params={{"output_format":"png","aspect_ratio":"3:4"}}</div><div class="query">?params={{"sizeset":"resolution:1k","ret":"both"}}</div><p><code>params</code> is one JSON object. It carries known proxy controls and unknown provider parameters without new URI prefixes.</p></div>
<div><p>Hugging Face routing</p><div class="query">/huggingface/v1/images/edits</div><div class="query">/huggingface/v1/audio/speech</div><div class="query">/huggingface/v1/audio/transcriptions</div><p>The SDK defaults to provider <code>auto</code>. Model suffixes such as <code>:fastest</code>, <code>:cheapest</code>, <code>:preferred</code>, or a named provider are preserved.</p></div>
</div></section>
<section class="section" id="queryBuilderSection"><h2>Query URI Builder</h2><p><code>imgkey</code> is the only separate image-field selector. Every other field is encoded inside one <code>params</code> JSON object. Builder values stay in this browser only.</p>
<div class="buildergrid">
<label>Provider<input id="builderProvider" list="builderProviders" value="wavespeed" oninput="renderBuilder()"><datalist id="builderProviders"><option value="wavespeed"><option value="replicate"><option value="venice"><option value="huggingface"></datalist></label>
<label>Endpoint<select id="builderEndpoint" onchange="renderBuilder()"><option value="images/generations">Image generation</option><option value="images/edits">Image editing</option><option value="audio/speech">Audio speech</option><option value="audio/transcriptions">Audio transcription</option><option value="audio/translations">Audio translation</option><option value="models">Models</option><option value="chat/completions">Chat completions</option><option value="responses">Responses</option><option value="embeddings">Embeddings</option><option value="videos/generations">Video generation</option></select></label>
<label class="span2">Model sent in request payload<input id="builderModel" placeholder="owner/model" oninput="renderBuilder()"></label>
<label>Preset or custom key<input id="builderKey" list="queryKeyOptions" placeholder="output_megapixels"><datalist id="queryKeyOptions"></datalist></label>
<label class="span2">Value<input id="builderValue" placeholder="4"></label>
<label>Type<select id="builderType"><option value="auto">Auto</option><option value="string">String</option><option value="number">Number</option><option value="boolean">Boolean</option><option value="json">JSON</option><option value="null">Null</option></select></label>
</div>
<div class="actions"><button type="button" class="secondary" onclick="clearBuilder()">Clear</button><button type="button" onclick="addBuilderParam()">Add parameter</button></div>
<p id="builderMessage"></p><div id="builderParams" class="builderparams"></div>
<div class="urioutput"><b>Client base URL</b><code id="builderBaseUrl"></code><button type="button" class="secondary" onclick="copyBuilder('builderBaseUrl')">Copy</button></div>
<div class="urioutput"><b>Direct final URI</b><code id="builderDirectUrl"></code><button type="button" class="secondary" onclick="copyBuilder('builderDirectUrl')">Copy</button></div>
<div class="urioutput"><b>Model value</b><code id="builderModelValue">Set the model in the client model field or request body.</code><button type="button" class="secondary" onclick="copyBuilder('builderModelValue')">Copy</button></div>
<div class="actions"><button type="button" onclick="openQueryTest()">Test query and cURL</button></div>
</section>
<section class="section"><h2>Searchable Fields and Query Reference</h2><p>Image fields are edit-only. Audio and arbitrary provider parameters can be scoped to speech, transcription, translation, or every endpoint.</p>
<div class="logbar"><input id="queryReferenceSearch" placeholder="Search field or query control" oninput="renderQueryReference()"><select id="queryReferenceScope" onchange="renderQueryReference()"><option value="">All scopes</option><option value="edits">Edits</option><option value="generations">Generations</option><option value="speech">Speech</option><option value="transcription">Transcription</option><option value="translation">Translation</option><option value="audio">All audio</option><option value="client">Client output</option><option value="provider">Provider</option></select><span></span><button class="secondary" onclick="document.getElementById('queryReferenceSearch').value='';renderQueryReference()">Clear</button></div>
<div class="tablewrap" style="margin-top:10px"><table><thead><tr><th>Name</th><th>Scope</th><th>Example</th><th>Behavior</th></tr></thead><tbody id="queryReferenceRows"><tr><td colspan="4">No query controls loaded.</td></tr></tbody></table></div></section>
<section class="section"><h2>Saved Model Profile Index</h2><p>This is the complete searchable index returned by the selected models endpoint. Every row is an individual working variation with its own model ID and tags.</p>
<div class="tablewrap" style="margin-top:10px"><table><thead><tr><th>Model value</th><th>Provider model</th><th>Capability</th><th>Image field</th><th>Saved tags</th><th>Successes</th><th>Updated</th><th></th></tr></thead><tbody id="modelIndexRows"><tr><td colspan="8">No saved model profiles loaded.</td></tr></tbody></table></div></section>
<section class="section"><h2>Model Activity</h2><div class="tablewrap"><table><thead><tr><th>Provider</th><th>Model</th><th>Requests</th><th>Completed</th><th>Failed</th><th>Images</th></tr></thead><tbody id="modelRows"><tr><td colspan="6">No requests recorded.</td></tr></tbody></table></div></section>
<section class="section"><div class="sectionhead"><h2>Saved Route Profiles</h2><button class="iconbutton" title="Add route profile" aria-label="Add route profile" onclick="openProfile()">+</button></div><p>Successful routes are learned automatically. A profile changes only when Save is pressed in the editor.</p><div class="tablewrap"><table><thead><tr><th>Provider</th><th>Alias</th><th>Actual model</th><th>Capability</th><th>Image key</th><th>Controls</th><th>State</th><th>Successes</th><th>Updated</th><th></th></tr></thead><tbody id="profileRows"><tr><td colspan="10">No route profiles recorded.</td></tr></tbody></table></div></section>
<section class="section"><h2>Learned Provider Rules</h2><p>Only provider/model settings confirmed by a successful normalized response are reused.</p><div class="tablewrap"><table><thead><tr><th>Provider</th><th>Model</th><th>Capability</th><th>Learned values</th><th>Successes</th><th>Updated</th></tr></thead><tbody id="runtimeRows"><tr><td colspan="6">No learned provider rules.</td></tr></tbody></table></div></section>
<section class="section"><h2>Query Outcomes</h2><p>Typed query parameters are remembered per provider and model. Passed and failed combinations remain separate so working profiles can be reused without repeating known failures.</p>
<div class="tabs"><button id="passedTab" class="active" onclick="showQueryPanel('passed')">Passed</button><button id="failedTab" onclick="showQueryPanel('failed')">Failed</button></div>
<div id="passedPanel" class="tabpanel active"><div class="tablewrap"><table><thead><tr><th>Provider</th><th>Model</th><th>Parameter</th><th>Value</th><th>Source</th><th>Uses</th><th>Last used</th></tr></thead><tbody id="passedQueryRows"><tr><td colspan="7">No successful query controls recorded.</td></tr></tbody></table></div></div>
<div id="failedPanel" class="tabpanel"><div class="tablewrap"><table><thead><tr><th>Provider</th><th>Model</th><th>Parameter</th><th>Value</th><th>Source</th><th>Failures</th><th>Last failure</th></tr></thead><tbody id="failedQueryRows"><tr><td colspan="7">No failed query controls recorded.</td></tr></tbody></table></div></div></section>
<section class="section"><h2>Schema Profiles</h2><p>Provider schemas are fetched once, normalized, cached in SQLite, and refreshed after expiry or a provider rejection.</p><div class="tablewrap"><table><thead><tr><th>Provider</th><th>Model</th><th>Status</th><th>Image input</th><th>Geometry</th><th>Required</th><th>Fetched</th></tr></thead><tbody id="schemaRows"><tr><td colspan="7">No schemas cached.</td></tr></tbody></table></div></section>
<section class="section"><h2>Recent Activity</h2><div class="tablewrap"><table><thead><tr><th>Time</th><th>Provider</th><th>Model</th><th>Endpoint</th><th>Status</th></tr></thead><tbody id="recentRows"><tr><td colspan="5">No requests recorded.</td></tr></tbody></table></div></section>
<section class="section"><h2>Scoped Request Logs</h2><p>Enter only the last six characters of the provider API key used for the request.</p>
<div class="logbar"><input id="suffix" maxlength="64" placeholder="Last six key characters"><select id="status"><option value="all">All states</option><option value="failed">Failed</option><option value="complete">Complete</option><option value="incomplete">Incomplete</option></select><select id="sort"><option value="newest">Newest first</option><option value="oldest">Oldest first</option></select><button onclick="loadLogs()">Load logs</button></div>
<div class="logbar" style="margin-top:8px"><span></span><span></span><span></span><button class="secondary" onclick="setPrivacy(false)">Disable readable logs</button></div>
<p id="logMessage"></p><div id="records"></div></section>
</main>
<dialog id="queryTestDialog"><form class="editor" onsubmit="runQueryTest(event)">
<div class="sectionhead"><h2>Test Query</h2><button type="button" class="secondary iconbutton" title="Close" aria-label="Close" onclick="closeQueryTest()">×</button></div>
<p>A successful normalized HTTP 200 is recorded as a working route profile. This test can create a paid provider generation.</p>
<div class="editorgrid">
<label class="wide">Provider API key<input id="queryTestKey" type="password" autocomplete="off" placeholder="Used for this request only; not saved by the browser"></label>
<label class="wide">Prompt<textarea id="queryTestPrompt">Test the current route and return one image.</textarea></label>
<label class="wide">Source image URL for edit tests<input id="queryTestImage" placeholder="https://example.com/source.png"></label>
</div>
<details open><summary>Generated cURL</summary><pre id="queryTestCurl"></pre></details>
<p id="queryTestMessage"></p><div class="actions"><button type="button" class="secondary" onclick="closeQueryTest()">Cancel</button><button type="submit">Run paid test</button></div>
</form></dialog>
<dialog id="profileDialog"><form class="editor" onsubmit="saveProfile(event)">
<div class="sectionhead"><h2 id="profileTitle">Add Route Profile</h2><button type="button" class="secondary iconbutton" title="Close" aria-label="Close" onclick="closeProfile()">×</button></div>
<input id="profileId" type="hidden">
<div class="editorgrid">
<label>Provider<input id="profileProvider" required placeholder="replicate"></label>
<label>Alias<input id="profileAlias" required placeholder="my-model-edit"></label>
<label class="wide">Provider model<input id="profileModel" required placeholder="owner/model"></label>
<label>Capability<select id="profileCapability"><option value="images.generate">Image generation</option><option value="images.edit">Image editing</option><option value="audio.speech">Speech</option><option value="audio.transcribe">Transcription</option><option value="audio.translate">Translation</option><option value="video.generate">Video generation</option><option value="chat">Chat</option><option value="embeddings">Embeddings</option></select></label>
<label>Endpoint<input id="profileEndpoint" placeholder="create or edit"></label>
<label>Image field<input id="profileImageKey" value="images" placeholder="images"></label>
<label>Transport<select id="profileTransport"><option value="">Provider default</option><option value="sdk">SDK</option><option value="rest">REST</option><option value="curl">cURL</option></select></label>
<label class="wide">Fixed query controls (JSON)<textarea id="profileControls">{{}}</textarea></label>
<label class="wide">Direct provider parameters (JSON)<textarea id="profileParams">{{}}</textarea></label>
<label class="wide">Dashboard admin key<input id="profileAdminKey" type="password" autocomplete="off" placeholder="Set TANK_DASHBOARD_ADMIN_KEY before saving"></label>
<label class="wide check"><input id="profileEnabled" type="checkbox" checked>Enabled in model discovery and routing</label>
</div>
<p id="profileMessage"></p><div class="actions"><button type="button" class="secondary" onclick="closeProfile()">Cancel</button><button type="submit">Save profile</button></div>
</form></dialog>
<script>
const esc=s=>String(s??'').replace(/[&<>"']/g,c=>({{'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}}[c]));
const dashboardBase={base_json};
let queryReference={query_reference_json};
let routeProfiles=[];
let discoveryModels=[];
let filteredDiscoveryModels=[];
let builderParams=[];
const builderStorageKey='tank-query-builder-v15.00';
function renderQueryKeyOptions(){{document.getElementById('queryKeyOptions').innerHTML=queryReference.map(r=>`<option value="${{esc(r.name)}}">`).join('')}}
function renderQueryReference(){{
 const needle=(document.getElementById('queryReferenceSearch').value||'').trim().toLowerCase(),scope=(document.getElementById('queryReferenceScope').value||'').toLowerCase();
 const rows=queryReference.filter(r=>{{const text=[r.name,r.scope,r.example,r.description].join(' ').toLowerCase();return (!needle||text.includes(needle))&&(!scope||String(r.scope||'').toLowerCase().includes(scope))}});
 document.getElementById('queryReferenceRows').innerHTML=rows.map(r=>`<tr><td><code>${{esc(r.name)}}</code></td><td>${{esc(r.scope)}}</td><td><code>${{esc(r.example||'')}}</code></td><td>${{esc(r.description||'')}}</td></tr>`).join('')||'<tr><td colspan="4">No matching controls.</td></tr>';
 renderQueryKeyOptions();
}}
function showQueryPanel(name){{for(const n of ['passed','failed']){{document.getElementById(n+'Panel').classList.toggle('active',n===name);document.getElementById(n+'Tab').classList.toggle('active',n===name)}}}}
function normalizeBuilderValue(value,type){{
 if(type==='null') return 'null';
 if(type==='number'){{if(!Number.isFinite(Number(value))) throw new Error('Number value is invalid.');return String(Number(value))}}
 if(type==='boolean'){{const v=String(value).trim().toLowerCase();if(['1','true','yes','on'].includes(v))return 'true';if(['0','false','no','off'].includes(v))return 'false';throw new Error('Boolean value must be true/false, yes/no, on/off, or 1/0.')}}
 if(type==='json') return JSON.stringify(JSON.parse(value));
 return String(value);
}}
function saveBuilder(){{
 const state={{params:builderParams,provider:document.getElementById('builderProvider').value,endpoint:document.getElementById('builderEndpoint').value,model:document.getElementById('builderModel').value}};
 localStorage.setItem(builderStorageKey,JSON.stringify(state));
}}
function loadBuilderStorage(){{
 try{{
  const saved=JSON.parse(localStorage.getItem(builderStorageKey)||'null');
  if(Array.isArray(saved)){{builderParams=saved;return}}
  builderParams=Array.isArray(saved?.params)?saved.params:[];
  if(saved?.provider)document.getElementById('builderProvider').value=saved.provider;
  if(saved?.endpoint)document.getElementById('builderEndpoint').value=saved.endpoint;
  if(saved?.model)document.getElementById('builderModel').value=saved.model;
 }}catch(_error){{builderParams=[]}}
}}
function addBuilderParam(){{
 const message=document.getElementById('builderMessage'),key=document.getElementById('builderKey').value.trim(),type=document.getElementById('builderType').value;
 if(!key||key.includes('?')||key.includes('&')||key.includes('=')){{message.textContent='Enter one parameter name without ?, &, or =.';return}}
 try{{const value=normalizeBuilderValue(document.getElementById('builderValue').value,type);const existing=builderParams.findIndex(p=>p.key===key);const row={{key,value,type}};if(existing>=0)builderParams[existing]=row;else builderParams.push(row);message.textContent='Parameter added.';document.getElementById('builderKey').value='';document.getElementById('builderValue').value='';saveBuilder();renderBuilder()}}catch(error){{message.textContent=error.message}}
}}
function removeBuilderParam(index){{builderParams.splice(index,1);saveBuilder();renderBuilder()}}
function clearBuilder(){{builderParams=[];document.getElementById('builderProvider').value='wavespeed';document.getElementById('builderEndpoint').value='images/generations';document.getElementById('builderModel').value='';localStorage.removeItem(builderStorageKey);document.getElementById('builderMessage').textContent='Builder cleared.';renderBuilder()}}
function renderBuilder(){{
 const provider=(document.getElementById('builderProvider').value||'provider').trim(),endpoint=document.getElementById('builderEndpoint').value,model=document.getElementById('builderModel').value.trim();
 document.getElementById('builderParams').innerHTML=builderParams.map((p,i)=>`<div class="paramrow"><code>${{esc(p.key)}}</code><span>${{esc(p.value)}}</span><small>${{esc(p.type)}}</small><button type="button" class="secondary iconbutton" title="Remove" onclick="removeBuilderParam(${{i}})">×</button></div>`).join('')||'<p>No parameters added. Type any key above, including a provider field not listed in the reference.</p>';
 const query=new URLSearchParams(),params={{}};for(const p of builderParams){{if(String(p.key).toLowerCase()==='imgkey'){{if(endpoint==='images/edits')query.set('imgkey',p.value)}}else params[p.key]=p.value}}if(Object.keys(params).length)query.set('params',JSON.stringify(params));const tail=query.toString(),root=dashboardBase+'/'+encodeURIComponent(provider)+'/v1';
 document.getElementById('builderBaseUrl').textContent=root+(tail?'?'+tail:'');
 document.getElementById('builderDirectUrl').textContent=root+'/'+endpoint+(tail?'?'+tail:'');
 document.getElementById('builderModelValue').textContent=model||'Set the model in the client model field or request body.';
 saveBuilder();
}}
async function copyBuilder(id){{const text=document.getElementById(id).textContent;await navigator.clipboard.writeText(text);document.getElementById('builderMessage').textContent='Copied.'}}
function capabilityEndpoint(capability){{return ({{'images.generate':'images/generations','images.edit':'images/edits','audio.speech':'audio/speech','audio.transcribe':'audio/transcriptions','audio.translate':'audio/translations','video.generate':'videos/generations','chat':'chat/completions','embeddings':'embeddings'}})[capability]||'images/generations'}}
function controlsToBuilder(pattern){{
 const controls=pattern.controls||{{}},params=pattern.provider_params||{{}},rows=[];
 const put=(key,value,type='auto')=>{{if(value!==undefined&&value!==null)rows.push({{key,value:String(value),type}})}};
 if(pattern.capability==='images.edit')put('imgkey',controls.image_key);if(controls.return_url&&controls.return_b64)put('ret','both');else if(controls.return_url)put('ret','url');else if(controls.return_b64)put('ret','b64');put('fmt',controls.return_format);put('q',controls.return_quality,'number');if(controls.return_passthrough)put('passthrough','1','boolean');if(controls.disable_provider_geometry)put('geom','off');if(controls.provider_size_set)put('sizeset',Object.keys(controls.provider_size_set).includes('key')?(controls.provider_size_set.key+':'+controls.provider_size_set.value):JSON.stringify(controls.provider_size_set));if(controls.hard_edge_lock)put('edge_lock','1','boolean');if(controls.single_output)put('single','1','boolean');put('provider_input',controls.provider_input_mode);put('provider_output',controls.provider_output_mode);put('image_ack',controls.image_ack_mode);for(const [key,value] of Object.entries(params))put(key,typeof value==='object'?JSON.stringify(value):value,typeof value==='object'?'json':'auto');return rows;
}}
function discoveryText(model){{return [model.id,model.provider,model.provider_model,model.capability,model.capability_path,model.image_key,model.transport,JSON.stringify(model.query_parameters||{{}}),JSON.stringify(model.controls||{{}}),JSON.stringify(model.provider_params||{{}})].join(' ').toLowerCase()}}
function selectedDiscoveryModel(){{const id=document.getElementById('discoveryModel').value;return discoveryModels.find(model=>model.id===id)}}
function discoveryClientBase(model){{return dashboardBase+(document.getElementById('discoveryEndpoint').value==='/v1/models'?'/v1':(model.provider_base_path||('/'+model.provider+'/v1')))}}
function renderModelDiscovery(){{
 const needle=(document.getElementById('discoverySearch').value||'').trim().toLowerCase(),select=document.getElementById('discoveryModel'),previous=select.value;
 filteredDiscoveryModels=discoveryModels.filter(model=>!needle||discoveryText(model).includes(needle));
 select.innerHTML=filteredDiscoveryModels.map(model=>`<option value="${{esc(model.id)}}">${{esc(model.id)}} · ${{esc(model.capability||'unknown')}}</option>`).join('')||'<option value="">No matching saved models</option>';
 if(filteredDiscoveryModels.some(model=>model.id===previous))select.value=previous;
 const savedRows=filteredDiscoveryModels.map((model,index)=>({{model,index}})).filter(row=>row.model.source==='successful_route');
 document.getElementById('modelIndexRows').innerHTML=savedRows.map((row)=>{{const model=row.model,index=row.index;return `<tr><td><code>${{esc(model.id)}}</code></td><td>${{esc(model.provider_model||'')}}</td><td>${{esc(model.capability||'')}}</td><td><code>${{esc(model.image_key||'')}}</code></td><td><details><summary>${{Object.keys(model.query_parameters||{{}}).length}} tag(s)</summary><pre>${{esc(JSON.stringify(model.query_parameters||{{}},null,2))}}</pre></details></td><td>${{model.success_count||0}}</td><td>${{model.updated_at?new Date(model.updated_at*1000).toLocaleString():''}}</td><td><button class="secondary" onclick="selectDiscoveryModel(${{index}})">Inspect</button></td></tr>`}}).join('')||'<tr><td colspan="8">No saved model profiles match this search.</td></tr>';
 renderSelectedModel();
}}
function selectDiscoveryModel(index){{const model=filteredDiscoveryModels[index];if(!model)return;document.getElementById('discoveryModel').value=model.id;renderSelectedModel();document.getElementById('modelDiscoverySection').scrollIntoView({{behavior:'smooth'}})}}
function renderSelectedModel(){{
 const model=selectedDiscoveryModel(),detail=document.getElementById('discoveryDetail');if(!model){{detail.innerHTML='<p>No saved model profile matches this endpoint and search.</p>';return}}
 const clientBase=discoveryClientBase(model),query=model.query_string?('?'+model.query_string):'',direct=clientBase+(model.capability_path||'')+query,variations=discoveryModels.filter(row=>row.provider===model.provider&&row.provider_model===model.provider_model);
 const metadata=[['model',model.id,'client'],['provider_model',model.provider_model||'','provider'],['capability_path',model.capability_path||'','client'],['image_key',model.image_key||'','edit'],['transport',model.transport||'','provider']];
 const tags=[...metadata,...Object.entries(model.query_parameters||{{}}).map(([key,value])=>[key,typeof value==='object'?JSON.stringify(value):String(value),'query'])];
 detail.innerHTML=`<div class="urioutput"><b>Models endpoint</b><code id="discoveryModelsEndpoint">${{esc(dashboardBase+document.getElementById('discoveryEndpoint').value)}}</code><button type="button" class="secondary" onclick="copyDiscovery('discoveryModelsEndpoint')">Copy</button></div><div class="urioutput"><b>Client base URL</b><code id="discoveryClientBase">${{esc(clientBase+query)}}</code><button type="button" class="secondary" onclick="copyDiscovery('discoveryClientBase')">Copy</button></div><div class="urioutput"><b>Direct endpoint</b><code id="discoveryDirectUri">${{esc(direct)}}</code><button type="button" class="secondary" onclick="copyDiscovery('discoveryDirectUri')">Copy</button></div><div class="urioutput"><b>Model value</b><code id="discoveryModelValue">${{esc(model.id)}}</code><button type="button" class="secondary" onclick="copyDiscovery('discoveryModelValue')">Copy</button></div><div class="sectionhead" style="margin-top:14px"><p>${{variations.length}} saved variation(s) for <code>${{esc(model.provider_model||model.id)}}</code></p><button type="button" onclick="useDiscoveredModel()">Open in URI builder</button></div><div class="taggrid">${{tags.map(tag=>`<code>${{esc(tag[0])}}</code><span>${{esc(tag[1])}}</span><small>${{esc(tag[2])}}</small>`).join('')}}</div><details><summary>Complete model-discovery record</summary><pre>${{esc(JSON.stringify(model,null,2))}}</pre></details>`;
}}
async function copyDiscovery(id){{await navigator.clipboard.writeText(document.getElementById(id).textContent)}}
function queryTestBody(){{
 const endpoint=document.getElementById('builderEndpoint').value,model=document.getElementById('builderModel').value.trim(),prompt=document.getElementById('queryTestPrompt').value;
 const body={{model,prompt}};
 if(endpoint==='images/edits'){{const imageUrl=document.getElementById('queryTestImage').value.trim(),imageControl=builderParams.find(p=>['image_key','imgkey','imagekey'].includes(String(p.key).toLowerCase())),imageKey=imageControl?imageControl.value:'images';if(imageUrl)body[imageKey]=[imageUrl]}}
 return body;
}}
function updateQueryTestCurl(){{
 const uri=document.getElementById('builderDirectUrl').textContent,key=document.getElementById('queryTestKey').value||'PROVIDER_API_KEY',body=JSON.stringify(queryTestBody()).replaceAll("'","'\\''");
 document.getElementById('queryTestCurl').textContent=`curl '${{uri}}' \\\n+  -H 'Authorization: Bearer ${{key}}' \\\n+  -H 'Content-Type: application/json' \\\n+  --data '${{body}}'`;
}}
function openQueryTest(){{document.getElementById('queryTestMessage').textContent='';updateQueryTestCurl();document.getElementById('queryTestDialog').showModal()}}
function closeQueryTest(){{document.getElementById('queryTestDialog').close()}}
async function runQueryTest(event){{
 event.preventDefault();const message=document.getElementById('queryTestMessage'),key=document.getElementById('queryTestKey').value,uri=document.getElementById('builderDirectUrl').textContent,body=queryTestBody();
 if(!key){{message.textContent='Enter the provider API key.';return}}if(!body.model){{message.textContent='Set the provider model in the URI builder first.';return}}if(document.getElementById('builderEndpoint').value==='images/edits'&&!document.getElementById('queryTestImage').value.trim()){{message.textContent='An edit test requires a source image URL.';return}}
 updateQueryTestCurl();message.textContent='Running request...';
 try{{const response=await fetch(uri,{{method:'POST',cache:'no-store',headers:{{authorization:'Bearer '+key,'content-type':'application/json','cache-control':'no-cache'}},body:JSON.stringify(body)}}),text=await response.text();let data;try{{data=JSON.parse(text)}}catch(_error){{data=text}}message.textContent='HTTP '+response.status+' · '+(response.ok?'working route saved after normalization':(data?.error?.message||String(data).slice(0,400)));if(response.ok)await refresh()}}catch(error){{message.textContent='Request failed before an HTTP response: '+error.message}}
}}
function useDiscoveredModel(){{const model=selectedDiscoveryModel();if(!model)return;document.getElementById('builderProvider').value=model.provider;document.getElementById('builderEndpoint').value=capabilityEndpoint(model.capability);document.getElementById('builderModel').value=model.profile_alias||model.provider_model||model.id;const controls={{...(model.controls||{{}})}};if(model.image_key)controls.image_key=model.image_key;builderParams=controlsToBuilder({{capability:model.capability,controls,provider_params:model.provider_params||{{}}}});saveBuilder();renderBuilder();document.getElementById('queryBuilderSection').scrollIntoView({{behavior:'smooth'}})}}
async function loadModelDiscovery(){{
 const endpoint=document.getElementById('discoveryEndpoint').value,detail=document.getElementById('discoveryDetail');detail.innerHTML='<p>Loading model profiles…</p>';
 try{{const response=await fetch(endpoint+(endpoint.includes('?')?'&':'?')+'_='+Date.now(),{{cache:'no-store',headers:{{'cache-control':'no-cache'}}}}),data=await response.json();if(!response.ok)throw new Error(data?.error?.message||('HTTP '+response.status));discoveryModels=Array.isArray(data.data)?data.data:[];renderModelDiscovery()}}catch(error){{discoveryModels=[];filteredDiscoveryModels=[];document.getElementById('discoveryModel').innerHTML='<option value="">Model discovery failed</option>';document.getElementById('modelIndexRows').innerHTML='<tr><td colspan="8">Model discovery failed.</td></tr>';detail.innerHTML='<p class="state-failed">'+esc(error.message)+'</p>'}}
}}
async function refreshData(){{
 const response=await fetch('/_dash/status?_='+Date.now(),{{cache:'no-store',headers:{{'cache-control':'no-cache'}}}});
 const s=await response.json();
 if(!response.ok||!s.totals) throw new Error(s.message||('Dashboard status failed with HTTP '+response.status));
 const dynamicImageFields=[];
 for(const p of (s.route_profiles||[])) if(p.capability==='images.edit'&&p.image_key) dynamicImageFields.push(p.image_key);
 for(const p of (s.schema_profiles||[])){{const image=(p.normalized||{{}}).image||[];const entries=Array.isArray(image)?image:[image];for(const entry of entries) for(const key of [entry.key,...(entry.keys||[])]) if(key) dynamicImageFields.push(key)}}
 const known=new Set(queryReference.map(r=>String(r.name||'').toLowerCase()));
 for(const key of dynamicImageFields){{if(key)known.add(String(key).toLowerCase())}}
 renderQueryReference();
 document.getElementById('complete').textContent=s.totals.complete||0;document.getElementById('failed').textContent=s.totals.failed||0;
 document.getElementById('modelCount').textContent=(s.models||[]).length;routeProfiles=s.route_profiles||[];document.getElementById('profileCount').textContent=routeProfiles.length;document.getElementById('runtimeCount').textContent=(s.runtime_profiles||[]).length;document.getElementById('schemaCount').textContent=(s.schema_profiles||[]).length;document.getElementById('catalogCount').textContent=s.catalog_model_count||0;document.getElementById('imageCount').textContent=s.output_images||0;
 for(const [id,val] of [['cpu',s.cpu_percent],['memory',s.memory_percent],['disk',s.disk_percent]]){{document.getElementById(id).textContent=(val??0)+'%';document.getElementById(id+'Bar').style.width=(val??0)+'%'}}
 document.getElementById('modelRows').innerHTML=(s.models||[]).map(m=>`<tr><td>${{esc(m.provider)}}</td><td>${{esc(m.model)}}</td><td>${{m.requests}}</td><td>${{m.complete}}</td><td>${{m.failed}}</td><td>${{m.output_images}}</td></tr>`).join('')||'<tr><td colspan="6">No requests recorded.</td></tr>';
 document.getElementById('profileRows').innerHTML=routeProfiles.map(p=>`<tr><td>${{esc(p.provider)}}</td><td><code>${{esc(p.alias)}}</code></td><td>${{esc(p.model)}}</td><td>${{esc(p.capability)}}</td><td><code>${{esc(p.image_key)}}</code></td><td><code>${{esc(JSON.stringify(p.controls||{{}}))}}</code></td><td class="state-${{p.enabled?'complete':'failed'}}">${{p.enabled?'Enabled':'Disabled'}}</td><td>${{p.success_count}}</td><td>${{esc(p.updated_at_text)}}</td><td><button class="secondary" onclick="openProfile('${{esc(p.profile_id)}}')">Edit</button></td></tr>`).join('')||'<tr><td colspan="10">No route profiles recorded.</td></tr>';
 document.getElementById('runtimeRows').innerHTML=(s.runtime_profiles||[]).map(p=>`<tr><td>${{esc(p.provider)}}</td><td>${{esc(p.model)}}</td><td>${{esc(p.capability)}}</td><td><code>${{esc(JSON.stringify(p.profile||{{}}))}}</code></td><td>${{p.success_count}}</td><td>${{esc(p.updated_at_text)}}</td></tr>`).join('')||'<tr><td colspan="6">No learned provider rules.</td></tr>';
 const queryRow=q=>`<tr><td>${{esc(q.provider)}}</td><td>${{esc(q.model)}}</td><td>${{esc(q.parameter==='__query_set__'?'Complete query set':q.parameter)}}</td><td><code>${{esc(JSON.stringify(q.value))}}</code></td><td>${{esc(q.source)}}</td><td>${{q.uses}}</td><td>${{esc(q.last_used_text)}}</td></tr>`;
 document.getElementById('passedQueryRows').innerHTML=(s.passed_queries||[]).map(queryRow).join('')||'<tr><td colspan="7">No successful query controls recorded.</td></tr>';
 document.getElementById('failedQueryRows').innerHTML=(s.failed_queries||[]).map(queryRow).join('')||'<tr><td colspan="7">No failed query controls recorded.</td></tr>';
 document.getElementById('schemaRows').innerHTML=(s.schema_profiles||[]).map(p=>{{const n=p.normalized||{{}};return `<tr><td>${{esc(p.provider)}}</td><td>${{esc(p.model)}}</td><td class="state-${{p.status==='loaded'?'complete':'failed'}}">${{esc(p.status)}}</td><td><code>${{esc(JSON.stringify(n.image||null))}}</code></td><td><code>${{esc(JSON.stringify(n.geometry||null))}}</code></td><td><code>${{esc(JSON.stringify(n.required||[]))}}</code></td><td>${{esc(p.fetched_at_text)}}</td></tr>`}}).join('')||'<tr><td colspan="7">No schemas cached.</td></tr>';
 document.getElementById('recentRows').innerHTML=(s.recent||[]).map(r=>`<tr><td>${{esc(r.created_at)}}</td><td>${{esc(r.provider)}}</td><td>${{esc(r.model)}}</td><td>${{esc(r.endpoint)}}</td><td class="state-${{esc(r.status)}}">${{esc(r.status)}}</td></tr>`).join('')||'<tr><td colspan="5">No requests recorded.</td></tr>';
 document.getElementById('liveStatus').textContent='Telemetry live · '+new Date().toLocaleTimeString();
 document.getElementById('liveStatus').className='state-complete';
}}
async function refresh(){{
 try{{await refreshData()}}catch(error){{
  const live=document.getElementById('liveStatus');live.textContent='Telemetry error · '+error.message;live.className='state-failed';
  console.error('Dashboard refresh failed',error);
 }}
}}
async function loadLogs(){{
 const k=document.getElementById('suffix').value,s=document.getElementById('status').value,o=document.getElementById('sort').value;
 const data=await fetch('/_dash/logs?key_suffix='+encodeURIComponent(k)+'&status='+s+'&sort='+o).then(r=>r.json());
 document.getElementById('logMessage').textContent=data.message||('Found '+(data.records||[]).length+' records.');
 document.getElementById('records').innerHTML=(data.records||[]).map(r=>`<article class="record ${{esc(r.status)}}"><b>${{esc(r.status)}} · ${{esc(r.provider)}} · ${{esc(r.model)}}</b><p>${{esc(r.created_at_text)}} · ${{esc(r.stage)}} · ${{esc(r.endpoint)}}</p>${{r.error_text?'<pre>'+esc(r.error_text)+'</pre>':''}}<details><summary>Request details</summary><pre>${{esc(JSON.stringify(r,null,2))}}</pre></details></article>`).join('');
}}
async function setPrivacy(enabled){{
 const key=document.getElementById('suffix').value;
 const data=await fetch('/_dash/privacy',{{method:'POST',headers:{{'content-type':'application/json'}},body:JSON.stringify({{key_suffix:key,readable:enabled}})}}).then(r=>r.json());
 document.getElementById('logMessage').textContent=data.message||'Updated.';
}}
function closeProfile(){{document.getElementById('profileDialog').close()}}
function openProfile(id=''){{
 const p=routeProfiles.find(x=>x.profile_id===id)||{{provider:'',alias:'',model:'',capability:'images.generate',endpoint:'',image_key:'',transport:'',controls:{{}},provider_params:{{}},enabled:1}};
 document.getElementById('profileTitle').textContent=id?'Edit Route Profile':'Add Route Profile';
 for(const [field,value] of [['profileId',id],['profileProvider',p.provider],['profileAlias',p.alias],['profileModel',p.model],['profileCapability',p.capability],['profileEndpoint',p.endpoint],['profileImageKey',p.capability==='images.edit'?(p.image_key||'images'):''],['profileTransport',p.transport||'']]) document.getElementById(field).value=value||'';
 document.getElementById('profileControls').value=JSON.stringify(p.controls||{{}},null,2);document.getElementById('profileParams').value=JSON.stringify(p.provider_params||{{}},null,2);document.getElementById('profileEnabled').checked=Boolean(p.enabled);document.getElementById('profileMessage').textContent='';document.getElementById('profileDialog').showModal();
}}
async function saveProfile(event){{
 event.preventDefault();const message=document.getElementById('profileMessage');
 let controls,provider_params;try{{controls=JSON.parse(document.getElementById('profileControls').value||'{{}}');provider_params=JSON.parse(document.getElementById('profileParams').value||'{{}}')}}catch(error){{message.textContent='Controls and provider parameters must contain valid JSON objects.';return}}
 const payload={{profile_id:document.getElementById('profileId').value,provider:document.getElementById('profileProvider').value,alias:document.getElementById('profileAlias').value,model:document.getElementById('profileModel').value,capability:document.getElementById('profileCapability').value,endpoint:document.getElementById('profileEndpoint').value,image_key:document.getElementById('profileImageKey').value,transport:document.getElementById('profileTransport').value,controls,provider_params,enabled:document.getElementById('profileEnabled').checked}};
 const response=await fetch('/_dash/profiles',{{method:'POST',headers:{{'content-type':'application/json','x-tank-dashboard-key':document.getElementById('profileAdminKey').value}},body:JSON.stringify(payload)}});const data=await response.json();
 if(!response.ok){{message.textContent=data.message||'Profile was not saved.';return}}closeProfile();await refresh();
}}
loadBuilderStorage();renderQueryReference();renderBuilder();loadModelDiscovery();refresh();
const dashboardAutoRefresh={json.dumps(DASHBOARD_AUTO_REFRESH)};
const dashboardRefreshMs={DASHBOARD_REFRESH_SECONDS * 1000};
if(dashboardAutoRefresh){{setInterval(()=>{{if(!document.hidden)refresh()}},dashboardRefreshMs)}}
</script>
</body></html>"""


def provider_html(request: Request, provider: str) -> str:
    base = html.escape(str(request.base_url).rstrip("/"))
    provider = html.escape(provider)
    audio_routes = (
        f"<code>{base}/{provider}/v1/audio/speech</code>"
        f"<code>{base}/{provider}/v1/audio/transcriptions</code>"
        f"<code>{base}/{provider}/v1/audio/translations</code>"
    )
    return f"""<!doctype html><html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width">
<title>{provider} - 4MY Technologies</title><style>body{{font-family:Segoe UI,Arial;background:#0e1011;color:#f2f4f1;padding:24px}}code{{display:block;background:#1d2122;border:1px solid #353b3d;padding:12px;margin:8px 0;color:#55d6b3;overflow-wrap:anywhere}}a{{color:#55d6b3}}</style></head>
<body><a href="/">Back to dashboard</a><h1>{provider}</h1><p>Core {html.escape(CORE_VERSION)}</p>
<code>{base}/{provider}/v1/images/generations</code><code>{base}/{provider}/v1/images/edits</code>
{audio_routes}<code>{base}/{provider}/v1/images/edits?imgkey=images&amp;params={{...}}</code><h2>Examples</h2>
<code>?ret=b64&amp;fmt=webp&amp;q=95</code><code>?passthrough=1</code><code>?geom=off</code></body></html>"""


def mount(
    app,
    core_version: str,
    port: int,
    bind_ipv4: str,
    bind_ipv6: str,
    provider_workers: int,
    anyio_tokens: int,
    log_path: Path,
    query_control_reference=None,
):
    global CORE_VERSION, LOG_PATH, QUERY_CONTROL_REFERENCE
    CORE_VERSION = core_version
    LOG_PATH = Path(log_path)
    QUERY_CONTROL_REFERENCE = list(query_control_reference or [])
    RUNTIME.update({
        "port": port,
        "bind_ipv4": bind_ipv4,
        "bind_ipv6": bind_ipv6,
        "provider_workers": provider_workers,
        "anyio_tokens": anyio_tokens,
    })
    @app.get("/", response_class=HTMLResponse, include_in_schema=False)
    async def dashboard_root(request: Request):
        return HTMLResponse(
            dashboard_html(request),
            headers={"Cache-Control": "no-store, no-cache, must-revalidate, max-age=0"},
        )

    @app.get("/_dash/status", include_in_schema=False)
    async def dashboard_status():
        try:
            return JSONResponse(
                stats(),
                headers={"Cache-Control": "no-store, no-cache, must-revalidate, max-age=0"},
            )
        except Exception as exc:
            return JSONResponse(
                status_code=503,
                content={
                    "ok": False,
                    "core_version": CORE_VERSION,
                    "dashboard_version": DASHBOARD_VERSION,
                    "message": f"Dashboard database unavailable: {exc}",
                },
                headers={"Cache-Control": "no-store, no-cache, must-revalidate, max-age=0"},
            )

    @app.get("/_dash/catalog", include_in_schema=False)
    async def dashboard_catalog(
        provider: str = "",
        capability: str = "",
        search: str = "",
        limit: int = 500,
    ):
        models = successful_model_catalog(provider=provider, capability=capability)
        needle = str(search or "").strip().lower()
        if needle:
            models = [
                row for row in models
                if needle in " ".join((
                    str(row.get("provider") or ""),
                    str(row.get("model") or ""),
                    str(row.get("capability") or ""),
                    json_text(row.get("query_patterns") or []),
                )).lower()
            ]
        return JSONResponse({
            "ok": True,
            "models": models[:max(1, min(int(limit), 1000))],
            "count": len(models),
            "provider": provider,
        })

    @app.post("/_dash/profiles", include_in_schema=False)
    async def dashboard_save_profile(request: Request):
        if not dashboard_write_authorized(request):
            return JSONResponse(
                status_code=403,
                content={
                    "ok": False,
                    "message": (
                        "Dashboard writes are disabled until TANK_DASHBOARD_ADMIN_KEY is configured, or the supplied key is incorrect."
                    ),
                },
            )
        try:
            payload = await request.json()
            profile = save_route_profile(payload if isinstance(payload, dict) else {})
            return JSONResponse({"ok": True, "profile": profile})
        except ValueError as exc:
            return JSONResponse(status_code=400, content={"ok": False, "message": str(exc)})
        except Exception as exc:
            return JSONResponse(status_code=500, content={"ok": False, "message": str(exc)})

    @app.get("/_dash/logs", include_in_schema=False)
    async def dashboard_logs(
        key_suffix: str = "", status: str = "all", sort: str = "newest", limit: int = 100
    ):
        suffix = normalized_suffix(key_suffix)
        if not suffix:
            return JSONResponse(
                status_code=400,
                content={"ok": False, "message": "Enter the last six key characters.", "records": []},
            )
        if not readable(suffix):
            return JSONResponse({
                "ok": True,
                "readable": False,
                "message": "Readable logs are disabled for this key suffix.",
                "records": [],
            })
        return JSONResponse({
            "ok": True,
            "readable": True,
            "core_version": CORE_VERSION,
            "dashboard_version": DASHBOARD_VERSION,
            "records": rows(suffix, status.lower(), sort.lower(), limit),
        })

    @app.post("/_dash/privacy", include_in_schema=False)
    async def dashboard_privacy(request: Request):
        try:
            payload = await request.json()
        except Exception:
            payload = {}
        suffix = normalized_suffix(payload.get("key_suffix"))
        if not suffix:
            return JSONResponse(status_code=400, content={"ok": False, "message": "Missing key suffix."})
        enabled = str(payload.get("readable", True)).lower() not in ("0", "false", "no", "off")
        set_readable(suffix, enabled)
        return JSONResponse({
            "ok": True,
            "readable": enabled,
            "message": "Readable logs enabled." if enabled else "Readable logs disabled for this key suffix.",
        })

    @app.get("/{dashboard_provider}/v1", response_class=HTMLResponse, include_in_schema=False)
    @app.get("/{dashboard_provider}/v1/", response_class=HTMLResponse, include_in_schema=False)
    @app.get("/{dashboard_provider}", response_class=HTMLResponse, include_in_schema=False)
    async def dashboard_provider_page(dashboard_provider: str, request: Request):
        if dashboard_provider.startswith("_"):
            return HTMLResponse("Not found", status_code=404)
        return HTMLResponse(provider_html(request, dashboard_provider))
