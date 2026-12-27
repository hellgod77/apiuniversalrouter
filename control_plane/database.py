"""SQLite persistence for users, credentials, router profiles, and audit data."""

from __future__ import annotations

import json
import os
import re
import sqlite3
import time
from contextlib import contextmanager, nullcontext
from pathlib import Path
from typing import Any, Dict, Iterable, Iterator, List, Optional, Tuple

from .security import (
    SecretBox,
    generate_bootstrap_token,
    generate_csrf_token,
    generate_router_key,
    generate_session_token,
    hash_password,
    token_digest,
    verify_password,
)


ROLE_NAMES = ("admin", "user", "viewer")
SLUG_PATTERN = re.compile(r"^[a-z][a-z0-9_-]{1,63}$")
ROUTER_KEY_IDLE_DAYS = max(1, int(os.environ.get("TANK_ROUTER_KEY_IDLE_DAYS", "60")))
STALE_ACCOUNT_DAYS = max(1, int(os.environ.get("TANK_STALE_ACCOUNT_DAYS", "90")))
API_REQUEST_RETENTION_DAYS = 7


DEFAULT_PROVIDERS = (
    {
        "slug": "wavespeed",
        "display_name": "WaveSpeed",
        "driver": "wavespeed",
        "base_url": "https://api.wavespeed.ai",
        "capabilities": ["images.generate", "images.edit", "audio.speech", "audio.transcribe", "video.generate"],
    },
    {
        "slug": "replicate",
        "display_name": "Replicate",
        "driver": "replicate",
        "base_url": "https://api.replicate.com",
        "capabilities": ["images.generate", "images.edit", "audio.speech", "audio.transcribe", "video.generate"],
    },
    {
        "slug": "venice",
        "display_name": "Venice",
        "driver": "venice",
        "base_url": "https://api.venice.ai",
        "capabilities": ["images.generate", "images.edit", "audio.speech", "chat", "embeddings"],
    },
    {
        "slug": "imagerouter",
        "display_name": "ImageRouter.io",
        "driver": "openai_compatible",
        "base_url": "https://api.imagerouter.io/v1/openai",
        "capabilities": ["chat", "responses", "images.generate", "images.edit", "video.generate"],
    },
    {
        "slug": "cloud",
        "display_name": "OpenAI-compatible cloud endpoint",
        "driver": "openai_compatible",
        "base_url": "https://api.openai.com/v1",
        "capabilities": ["chat", "responses", "completions", "embeddings", "images.generate",
                         "images.edit", "audio.speech", "audio.transcribe", "audio.translate"],
    },
    {
        "slug": "huggingface",
        "display_name": "Hugging Face Inference",
        "driver": "huggingface",
        "base_url": "sdk://huggingface",
        "capabilities": ["images.generate", "images.edit", "audio.speech", "audio.transcribe", "chat", "embeddings"],
    },
    {
        "slug": "local-edge-tts",
        "display_name": "Local Edge TTS",
        "driver": "openai_compatible",
        "base_url": "http://127.0.0.1:5050/v1",
        "capabilities": ["audio.speech"],
    },
    {
        "slug": "local-whisper",
        "display_name": "Local Whisper",
        "driver": "openai_compatible",
        "base_url": "http://127.0.0.1:5051/v1",
        "capabilities": ["audio.transcribe", "audio.translate"],
    },
)


DEFAULT_LOCAL_SERVICES = (
    {
        "slug": "local-edge-tts",
        "display_name": "OpenAI Edge TTS",
        "kind": "edge_tts",
        "base_url": "http://127.0.0.1:5050/v1",
        "config": {"port": 5050, "repository": "https://github.com/travisvn/openai-edge-tts"},
    },
    {
        "slug": "local-whisper",
        "display_name": "Faster Whisper",
        "kind": "whisper",
        "base_url": "http://127.0.0.1:5051/v1",
        "config": {"port": 5051, "model": "small.en", "device": "cpu", "compute_type": "int8"},
    },
)


DEFAULT_INTERNAL_LLM_PROMPT = """You are the Tank model-profile assistant. Analyze only provider schemas, request payloads, and returned errors supplied by the proxy. Return concise JSON suggestions for provider field mapping, image-input keys, capability paths, and retry-safe parameter changes. Preserve the user's prompt. Never invent or expose credentials. Never submit a second paid generation after a provider accepted a task. If an edit contains an image but the selected route is generation, recommend the edit route. Mark every uncertain suggestion as unverified until a 200 response confirms it."""


def _json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=True, separators=(",", ":"), sort_keys=True)


def _object(value: Any, default: Any) -> Any:
    if value in (None, ""):
        return default
    if isinstance(value, (dict, list)):
        return value
    try:
        parsed = json.loads(str(value))
    except (TypeError, ValueError):
        return default
    return parsed


def _clean_slug(value: str) -> str:
    slug = str(value or "").strip().lower()
    if not SLUG_PATTERN.fullmatch(slug):
        raise ValueError("Slug must start with a letter and contain only letters, numbers, dashes, or underscores.")
    return slug


class ControlDatabase:
    def __init__(self, base_dir: Path, database_path: Optional[Path] = None):
        self.base_dir = Path(base_dir).resolve()
        self.base_dir.mkdir(parents=True, exist_ok=True)
        self.path = Path(database_path or self.base_dir / "tank.v15.control.sqlite3").resolve()
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.secret_box = SecretBox(self.base_dir / "tank.v15.encryption.key")
        from runtime_cache import DiskResponseCache
        self.response_cache = DiskResponseCache(self.path.parent / "text-response-cache.sqlite3", self.secret_box)
        self.bootstrap_path = self.base_dir / "tank.v15.bootstrap-token.txt"

    @contextmanager
    def connect(self) -> Iterator[sqlite3.Connection]:
        connection = sqlite3.connect(self.path, timeout=30)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys=ON")
        connection.execute("PRAGMA journal_mode=WAL")
        connection.execute("PRAGMA synchronous=NORMAL")
        connection.execute("PRAGMA busy_timeout=30000")
        try:
            yield connection
            connection.commit()
        except Exception:
            connection.rollback()
            raise
        finally:
            connection.close()

    def consume_request_rate_limit(self, identity_hash: str, scope: str, limit: int, window_seconds: int) -> int:
        """Atomically record one request; return retry seconds, or zero when allowed."""
        limit = max(0, int(limit or 0))
        if limit == 0:
            return 0
        now = time.time()
        window = max(1, int(window_seconds or 60))
        identity_hash = str(identity_hash or "")[:128]
        scope = str(scope or "global")[:100]
        if not identity_hash:
            raise ValueError("Rate limit identity is missing.")
        with self.connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            connection.execute(
                "DELETE FROM request_rate_events WHERE identity_hash=? AND model_scope=? AND created_at<=?",
                (identity_hash, scope, now - window),
            )
            row = connection.execute(
                "SELECT COUNT(*) AS n, MIN(created_at) AS first_at FROM request_rate_events "
                "WHERE identity_hash=? AND model_scope=? AND created_at>?",
                (identity_hash, scope, now - window),
            ).fetchone()
            if int(row["n"] or 0) >= limit:
                return max(1, int(window - max(0.0, now - float(row["first_at"] or now))))
            connection.execute(
                "INSERT INTO request_rate_events(user_id,model_scope,created_at,identity_hash) VALUES(0,?,?,?)",
                (scope, now, identity_hash),
            )
            connection.execute(
                "DELETE FROM request_rate_events WHERE created_at<?",
                (now - max(window * 4, 86400),),
            )
        return 0

    def initialize(self) -> None:
        with self.connect() as connection:
            connection.executescript(
                """
                CREATE TABLE IF NOT EXISTS internal_llm_profile (
                    id INTEGER PRIMARY KEY CHECK(id=1),
                    user_id INTEGER NOT NULL,
                    profile_id INTEGER NOT NULL
                );
                CREATE TABLE IF NOT EXISTS hidden_catalog_items (
                    item_id TEXT PRIMARY KEY
                );
                CREATE TABLE IF NOT EXISTS users (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    username TEXT NOT NULL UNIQUE COLLATE NOCASE,
                    display_name TEXT NOT NULL DEFAULT '',
                    role TEXT NOT NULL CHECK(role IN ('admin','user','viewer')),
                    password_hash TEXT NOT NULL,
                    active INTEGER NOT NULL DEFAULT 1,
                    created_at REAL NOT NULL,
                    updated_at REAL NOT NULL,
                    last_login_at REAL
                );
                CREATE TABLE IF NOT EXISTS sessions (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                    token_hash TEXT NOT NULL UNIQUE,
                    csrf_token TEXT NOT NULL,
                    created_at REAL NOT NULL,
                    expires_at REAL NOT NULL,
                    last_seen_at REAL NOT NULL,
                    user_agent TEXT NOT NULL DEFAULT '',
                    client_ip TEXT NOT NULL DEFAULT ''
                );
                CREATE TABLE IF NOT EXISTS removed_router_keys (
                    key_id INTEGER PRIMARY KEY,
                    removed_at REAL NOT NULL
                );
                CREATE TABLE IF NOT EXISTS router_keys (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                    name TEXT NOT NULL DEFAULT 'default',
                    key_hash TEXT NOT NULL UNIQUE,
                    key_encrypted TEXT NOT NULL DEFAULT '',
                    key_prefix TEXT NOT NULL,
                    key_suffix TEXT NOT NULL,
                    access_scope TEXT NOT NULL DEFAULT 'full',
                    expires_at REAL,
                    active INTEGER NOT NULL DEFAULT 1,
                    created_at REAL NOT NULL,
                    last_used_at REAL
                );
                CREATE TABLE IF NOT EXISTS provider_definitions (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    slug TEXT NOT NULL UNIQUE COLLATE NOCASE,
                    display_name TEXT NOT NULL,
                    driver TEXT NOT NULL,
                    base_url TEXT NOT NULL DEFAULT '',
                    capabilities_json TEXT NOT NULL DEFAULT '[]',
                    config_schema_json TEXT NOT NULL DEFAULT '{}',
                    module_path TEXT NOT NULL DEFAULT '',
                    enabled INTEGER NOT NULL DEFAULT 1,
                    builtin INTEGER NOT NULL DEFAULT 0,
                    created_by INTEGER REFERENCES users(id) ON DELETE SET NULL,
                    created_at REAL NOT NULL,
                    updated_at REAL NOT NULL
                );
                CREATE TABLE IF NOT EXISTS provider_accounts (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                    provider_id INTEGER NOT NULL REFERENCES provider_definitions(id) ON DELETE CASCADE,
                    label TEXT NOT NULL,
                    secret_encrypted TEXT NOT NULL DEFAULT '',
                    config_json TEXT NOT NULL DEFAULT '{}',
                    enabled INTEGER NOT NULL DEFAULT 1,
                    created_at REAL NOT NULL,
                    updated_at REAL NOT NULL,
                    UNIQUE(user_id, provider_id, label)
                );
                CREATE TABLE IF NOT EXISTS model_profiles (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                    provider_account_id INTEGER NOT NULL REFERENCES provider_accounts(id) ON DELETE CASCADE,
                    public_id TEXT NOT NULL,
                    display_name TEXT NOT NULL DEFAULT '',
                    provider_model TEXT NOT NULL,
                    capability TEXT NOT NULL,
                    endpoint_path TEXT NOT NULL DEFAULT '',
                    image_key TEXT NOT NULL DEFAULT '',
                    query_controls_json TEXT NOT NULL DEFAULT '{}',
                    provider_params_json TEXT NOT NULL DEFAULT '{}',
                    stream_policy TEXT NOT NULL DEFAULT 'client',
                    rate_limit_count INTEGER NOT NULL DEFAULT 0,
                    rate_limit_window_seconds INTEGER NOT NULL DEFAULT 300,
                    ai_intercept_mode TEXT NOT NULL DEFAULT 'none',
                    cloud_exposed INTEGER NOT NULL DEFAULT 0,
                    imb_enabled INTEGER NOT NULL DEFAULT 1,
                    skills_json TEXT NOT NULL DEFAULT '[]',
                    enabled INTEGER NOT NULL DEFAULT 1,
                    created_at REAL NOT NULL,
                    updated_at REAL NOT NULL,
                    UNIQUE(user_id, public_id, capability)
                );
                CREATE TABLE IF NOT EXISTS model_routers (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                    public_id TEXT NOT NULL,
                    display_name TEXT NOT NULL DEFAULT '',
                    bindings_json TEXT NOT NULL DEFAULT '{}',
                    ai_routing_enabled INTEGER NOT NULL DEFAULT 0,
                    route_instruction TEXT NOT NULL DEFAULT '',
                    rate_limit_count INTEGER NOT NULL DEFAULT 0,
                    rate_limit_window_seconds INTEGER NOT NULL DEFAULT 300,
                    ai_intercept_mode TEXT NOT NULL DEFAULT 'none',
                    cloud_exposed INTEGER NOT NULL DEFAULT 0,
                    imb_enabled INTEGER NOT NULL DEFAULT 1,
                    skills_json TEXT NOT NULL DEFAULT '[]',
                    enabled INTEGER NOT NULL DEFAULT 1,
                    created_at REAL NOT NULL,
                    updated_at REAL NOT NULL,
                    UNIQUE(user_id, public_id)
                );
                CREATE INDEX IF NOT EXISTS model_routers_user_idx ON model_routers(user_id, enabled);
                CREATE TABLE IF NOT EXISTS local_services (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    slug TEXT NOT NULL UNIQUE COLLATE NOCASE,
                    display_name TEXT NOT NULL,
                    kind TEXT NOT NULL,
                    base_url TEXT NOT NULL,
                    config_json TEXT NOT NULL DEFAULT '{}',
                    installed INTEGER NOT NULL DEFAULT 0,
                    desired_state TEXT NOT NULL DEFAULT 'stopped',
                    pid INTEGER,
                    last_status TEXT NOT NULL DEFAULT 'unknown',
                    last_error TEXT NOT NULL DEFAULT '',
                    updated_at REAL NOT NULL
                );
                CREATE TABLE IF NOT EXISTS internal_llm (
                    id INTEGER PRIMARY KEY CHECK(id=1),
                    enabled INTEGER NOT NULL DEFAULT 0,
                    base_url TEXT NOT NULL DEFAULT '',
                    model TEXT NOT NULL DEFAULT '',
                    endpoint_kind TEXT NOT NULL DEFAULT 'chat/completions',
                    secret_encrypted TEXT NOT NULL DEFAULT '',
                    system_prompt TEXT NOT NULL DEFAULT '',
                    updated_at REAL NOT NULL
                );
                CREATE TABLE IF NOT EXISTS audit_events (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    created_at REAL NOT NULL,
                    user_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
                    action TEXT NOT NULL,
                    object_type TEXT NOT NULL DEFAULT '',
                    object_id TEXT NOT NULL DEFAULT '',
                    detail_json TEXT NOT NULL DEFAULT '{}',
                    client_ip TEXT NOT NULL DEFAULT ''
                );
                CREATE TABLE IF NOT EXISTS route_backups(
                    id INTEGER PRIMARY KEY AUTOINCREMENT,router_id INTEGER NOT NULL REFERENCES model_routers(id) ON DELETE CASCADE,
                    saved_at REAL NOT NULL,actor INTEGER NOT NULL,snapshot TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS model_links(
                    slug TEXT PRIMARY KEY COLLATE NOCASE, capability TEXT NOT NULL,
                    router_id INTEGER NOT NULL REFERENCES model_routers(id) ON DELETE CASCADE,
                    UNIQUE(router_id,capability));
                CREATE TABLE IF NOT EXISTS event_options (id INTEGER PRIMARY KEY,level TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS api_request_events (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    created_at REAL NOT NULL,
                    completed_at REAL NOT NULL,
                    user_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
                    key_suffix TEXT NOT NULL DEFAULT '',
                    method TEXT NOT NULL DEFAULT '',
                    path TEXT NOT NULL DEFAULT '',
                    query_keys TEXT NOT NULL DEFAULT '',
                    status_code INTEGER NOT NULL DEFAULT 500,
                    outcome TEXT NOT NULL DEFAULT 'failed',
                    elapsed_ms REAL NOT NULL DEFAULT 0,
                    client_ip TEXT NOT NULL DEFAULT '',
                    user_agent TEXT NOT NULL DEFAULT '',
                    model TEXT NOT NULL DEFAULT '',
                    provider TEXT NOT NULL DEFAULT '',
                    request_id TEXT NOT NULL DEFAULT '',
                    detail_json TEXT NOT NULL DEFAULT '{}'
                );
                CREATE TABLE IF NOT EXISTS user_preferences (
                    user_id INTEGER PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
                    retain_image_artifacts INTEGER NOT NULL DEFAULT 0,
                    updated_at REAL NOT NULL
                );
                CREATE TABLE IF NOT EXISTS request_artifacts (
                    request_id TEXT PRIMARY KEY,
                    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                    provider TEXT NOT NULL DEFAULT '',
                    model TEXT NOT NULL DEFAULT '',
                    endpoint TEXT NOT NULL DEFAULT '',
                    status TEXT NOT NULL DEFAULT 'complete',
                    created_at REAL NOT NULL,
                    expires_at REAL NOT NULL,
                    provider_request_json TEXT NOT NULL DEFAULT '{}',
                    provider_response_json TEXT NOT NULL DEFAULT '{}',
                    client_response_json TEXT NOT NULL DEFAULT '{}',
                    files_json TEXT NOT NULL DEFAULT '[]'
                );
                CREATE TABLE IF NOT EXISTS request_rate_events (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    user_id INTEGER NOT NULL,
                    model_scope TEXT NOT NULL,
                    created_at REAL NOT NULL,
                    identity_hash TEXT NOT NULL DEFAULT ''
                );
                CREATE INDEX IF NOT EXISTS request_rate_window_idx
                    ON request_rate_events(user_id, model_scope, created_at);
                CREATE TABLE IF NOT EXISTS skills (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    owner_user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                    name TEXT NOT NULL,
                    content_encrypted TEXT NOT NULL,
                    index_json TEXT NOT NULL DEFAULT '{}',
                    index_model TEXT NOT NULL DEFAULT '',
                    replacement_of INTEGER REFERENCES skills(id) ON DELETE SET NULL,
                    active INTEGER NOT NULL DEFAULT 1,
                    created_at REAL NOT NULL,
                    updated_at REAL NOT NULL,
                    UNIQUE(owner_user_id, name)
                );
                CREATE TABLE IF NOT EXISTS skill_assignments (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    owner_user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                    skill_id INTEGER NOT NULL REFERENCES skills(id) ON DELETE CASCADE,
                    scope_type TEXT NOT NULL CHECK(scope_type IN ('global','provider','profile','router')),
                    scope_id TEXT NOT NULL DEFAULT '',
                    priority INTEGER NOT NULL DEFAULT 0,
                    UNIQUE(owner_user_id, skill_id, scope_type, scope_id)
                );
                CREATE INDEX IF NOT EXISTS sessions_expiry_idx ON sessions(expires_at);
                CREATE INDEX IF NOT EXISTS router_keys_user_idx ON router_keys(user_id, active);
                CREATE INDEX IF NOT EXISTS accounts_user_idx ON provider_accounts(user_id, enabled);
                CREATE INDEX IF NOT EXISTS profiles_user_idx ON model_profiles(user_id, enabled);
                CREATE INDEX IF NOT EXISTS audit_created_idx ON audit_events(created_at DESC);
                CREATE INDEX IF NOT EXISTS api_request_created_idx ON api_request_events(created_at DESC);
                CREATE INDEX IF NOT EXISTS api_request_outcome_idx ON api_request_events(outcome, created_at DESC);
                CREATE INDEX IF NOT EXISTS api_request_user_idx ON api_request_events(user_id, created_at DESC);
                CREATE INDEX IF NOT EXISTS artifacts_user_created_idx ON request_artifacts(user_id, created_at DESC);
                CREATE INDEX IF NOT EXISTS artifacts_expiry_idx ON request_artifacts(expires_at);
                """
            )
            router_key_columns = {
                str(row["name"])
                for row in connection.execute("PRAGMA table_info(router_keys)").fetchall()
            }
            if "key_encrypted" not in router_key_columns:
                connection.execute(
                    "ALTER TABLE router_keys ADD COLUMN key_encrypted TEXT NOT NULL DEFAULT ''"
                )
            if "access_scope" not in router_key_columns:
                connection.execute("ALTER TABLE router_keys ADD COLUMN access_scope TEXT NOT NULL DEFAULT 'full'")
            if "expires_at" not in router_key_columns:
                connection.execute("ALTER TABLE router_keys ADD COLUMN expires_at REAL")
            rate_columns = {
                str(row["name"])
                for row in connection.execute("PRAGMA table_info(request_rate_events)").fetchall()
            }
            if "identity_hash" not in rate_columns:
                connection.execute("ALTER TABLE request_rate_events ADD COLUMN identity_hash TEXT NOT NULL DEFAULT ''")
            connection.execute(
                "CREATE INDEX IF NOT EXISTS request_rate_identity_idx "
                "ON request_rate_events(identity_hash, model_scope, created_at)"
            )
            migrations = {
                "model_profiles": {
                    "media_guard_enabled": "INTEGER NOT NULL DEFAULT 1",
                    "stream_policy": "TEXT NOT NULL DEFAULT 'client'",
                    "rate_limit_count": "INTEGER NOT NULL DEFAULT 0",
                    "rate_limit_window_seconds": "INTEGER NOT NULL DEFAULT 300",
                    "ai_intercept_mode": "TEXT NOT NULL DEFAULT 'none'",
                    "cloud_exposed": "INTEGER NOT NULL DEFAULT 0",
                    "imb_enabled": "INTEGER NOT NULL DEFAULT 1",
                    "skills_json": "TEXT NOT NULL DEFAULT '[]'",
                },
                "model_routers": {
                    "policy_json": "TEXT NOT NULL DEFAULT '{}'",
                    "rate_limit_count": "INTEGER NOT NULL DEFAULT 0",
                    "rate_limit_window_seconds": "INTEGER NOT NULL DEFAULT 300",
                    "ai_intercept_mode": "TEXT NOT NULL DEFAULT 'none'",
                    "cloud_exposed": "INTEGER NOT NULL DEFAULT 0",
                    "imb_enabled": "INTEGER NOT NULL DEFAULT 1",
                    "skills_json": "TEXT NOT NULL DEFAULT '[]'",
                },
            }
            for table_name, columns in migrations.items():
                existing_columns = {
                    str(row["name"])
                    for row in connection.execute(f"PRAGMA table_info({table_name})").fetchall()
                }
                for column_name, declaration in columns.items():
                    if column_name not in existing_columns:
                        connection.execute(
                            f"ALTER TABLE {table_name} ADD COLUMN {column_name} {declaration}"
                        )
            now = time.time()
            for provider in DEFAULT_PROVIDERS:
                connection.execute(
                    """
                    INSERT INTO provider_definitions
                        (slug, display_name, driver, base_url, capabilities_json,
                         config_schema_json, module_path, enabled, builtin,
                         created_at, updated_at)
                    VALUES (?, ?, ?, ?, ?, '{}', '', 1, 1, ?, ?)
                    ON CONFLICT(slug) DO UPDATE SET builtin=1
                    """,
                    (
                        provider["slug"], provider["display_name"], provider["driver"],
                        provider["base_url"], _json(provider["capabilities"]), now, now,
                    ),
                )
            # Preserve existing Abliteration credentials/profiles while treating it as
            # a normal OpenAI-compatible cloud account. The URL is account-scoped.
            cloud = connection.execute(
                "SELECT id FROM provider_definitions WHERE slug='cloud'"
            ).fetchone()
            legacy = connection.execute(
                "SELECT id FROM provider_definitions WHERE slug='abliteration'"
            ).fetchone()
            if cloud and legacy:
                rows = connection.execute(
                    "SELECT id, config_json FROM provider_accounts WHERE provider_id=?",
                    (int(legacy["id"]),),
                ).fetchall()
                for account in rows:
                    config = _object(account["config_json"], {})
                    config.setdefault("base_url", "https://api.abliteration.ai/v1")
                    connection.execute(
                        "UPDATE provider_accounts SET provider_id=?, config_json=? WHERE id=?",
                        (int(cloud["id"]), _json(config), int(account["id"])),
                    )
                connection.execute("UPDATE provider_definitions SET enabled=0 WHERE id=?", (int(legacy["id"]),))
            for service in DEFAULT_LOCAL_SERVICES:
                connection.execute(
                    """
                    INSERT INTO local_services
                        (slug, display_name, kind, base_url, config_json, updated_at)
                    VALUES (?, ?, ?, ?, ?, ?)
                    ON CONFLICT(slug) DO UPDATE SET
                        display_name=excluded.display_name,
                        kind=excluded.kind,
                        config_json=CASE
                            WHEN local_services.config_json='{}' THEN excluded.config_json
                            ELSE local_services.config_json
                        END
                    """,
                    (
                        service["slug"], service["display_name"], service["kind"],
                        service["base_url"], _json(service["config"]), now,
                    ),
                )
            connection.execute(
                """
                INSERT OR IGNORE INTO internal_llm
                    (id, enabled, base_url, model, endpoint_kind, secret_encrypted,
                     system_prompt, updated_at)
                VALUES (1, 0, '', '', 'chat/completions', '', ?, ?)
                """,
                (DEFAULT_INTERNAL_LLM_PROMPT, now),
            )
            connection.execute(
                "UPDATE internal_llm SET system_prompt=? WHERE id=1 AND system_prompt=''",
                (DEFAULT_INTERNAL_LLM_PROMPT,),
            )
        self._ensure_bootstrap_token()

    def _ensure_bootstrap_token(self) -> None:
        if not self.bootstrap_required():
            if self.bootstrap_path.exists():
                self.bootstrap_path.unlink(missing_ok=True)
            return
        # v15.32: first-run setup uses username/password directly.
        # Keep the method for older callers, but create no bootstrap token.

    def bootstrap_required(self) -> bool:
        with self.connect() as connection:
            row = connection.execute("SELECT COUNT(*) AS count FROM users").fetchone()
        return int(row["count"]) == 0

    def bootstrap_hint(self) -> Dict[str, Any]:
        return {
            "required": self.bootstrap_required(),
            "token_source": None,
        }

    def _bootstrap_token(self) -> str:
        environment_token = os.environ.get("TANK_BOOTSTRAP_TOKEN", "").strip()
        if environment_token:
            return environment_token
        if self.bootstrap_path.exists():
            return self.bootstrap_path.read_text(encoding="ascii").strip()
        return ""

    def bootstrap_admin(
        self,
        bootstrap_token: str,
        username: str,
        password: str,
        display_name: str = "Administrator",
    ) -> Dict[str, Any]:
        if not self.bootstrap_required():
            raise ValueError("Initial administrator has already been created.")
        result = self.create_user(
            actor_user_id=None,
            username=username,
            password=password,
            role="admin",
            display_name=display_name,
            allow_first=True,
        )
        self.bootstrap_path.unlink(missing_ok=True)
        return result

    def create_user(
        self,
        actor_user_id: Optional[int],
        username: str,
        password: str,
        role: str,
        display_name: str = "",
        allow_first: bool = False,
    ) -> Dict[str, Any]:
        username = str(username or "").strip()
        if not re.fullmatch(r"[A-Za-z0-9_.@-]{3,80}", username):
            raise ValueError("Username must be 3-80 characters and use letters, numbers, dot, dash, underscore, or @.")
        role = str(role or "").strip().lower()
        if role not in ROLE_NAMES:
            raise ValueError("Role must be admin, user, or viewer.")
        now = time.time()
        router_key, key_prefix, key_suffix = generate_router_key()
        with self.connect() as connection:
            if allow_first:
                connection.execute("BEGIN IMMEDIATE")
                if connection.execute("SELECT COUNT(*) FROM users").fetchone()[0]:
                    raise ValueError("Initial administrator has already been created.")
            if not allow_first and actor_user_id is None:
                raise PermissionError("Only an administrator can create users.")
            cursor = connection.execute(
                """
                INSERT INTO users
                    (username, display_name, role, password_hash, active, created_at, updated_at)
                VALUES (?, ?, ?, ?, 1, ?, ?)
                """,
                (username, str(display_name or "").strip(), role, hash_password(password), now, now),
            )
            user_id = int(cursor.lastrowid)
            connection.execute(
                """
                INSERT INTO router_keys
                    (user_id, name, key_hash, key_encrypted, key_prefix, key_suffix,
                     active, created_at, expires_at)
                VALUES (?, 'default', ?, ?, ?, ?, 1, ?, ?)
                """,
                (
                    user_id,
                    token_digest(router_key),
                    self.secret_box.encrypt(router_key),
                    key_prefix,
                    key_suffix,
                    now,
                    None if role=="admin" else now+60*86400,
                ),
            )
            self._audit_in_connection(
                connection, actor_user_id or user_id, "user.create", "user", str(user_id),
                {"username": username, "role": role}, "",
            )
        return {
            "user": self.get_user(user_id),
            "router_key": router_key,
            "router_key_suffix": key_suffix,
        }

    def get_user(self, user_id: int) -> Dict[str, Any]:
        with self.connect() as connection:
            row = connection.execute(
                "SELECT id, username, display_name, role, active, created_at, updated_at, last_login_at FROM users WHERE id=?",
                (int(user_id),),
            ).fetchone()
        if not row:
            raise KeyError("User not found.")
        return dict(row)

    def list_users(self) -> List[Dict[str, Any]]:
        self.deactivate_stale_router_keys()
        with self.connect() as connection:
            rows = connection.execute(
                """
                SELECT u.id, u.username, u.display_name, u.role, u.active,
                       u.created_at, u.updated_at, u.last_login_at,
                       COUNT(k.id) AS key_count, MAX(k.last_used_at) AS last_key_used_at
                FROM users u
                LEFT JOIN router_keys k ON k.user_id=u.id AND k.active=1
                GROUP BY u.id
                ORDER BY u.username COLLATE NOCASE
                """
            ).fetchall()
        now = time.time()
        result = []
        for row in rows:
            item = dict(row)
            activity_values = [
                float(value or 0)
                for value in (item.get("last_login_at"), item.get("last_key_used_at"), item.get("updated_at"), item.get("created_at"))
            ]
            item["last_activity_at"] = max(activity_values or [0])
            item["stale_90d"] = bool(
                item["last_activity_at"]
                and now - item["last_activity_at"] >= STALE_ACCOUNT_DAYS * 86400
            )
            item["stale_account_days"] = STALE_ACCOUNT_DAYS
            item.pop("last_key_used_at", None)
            result.append(item)
        return result

    def update_user(self, actor_user_id: int, user_id: int, payload: Dict[str, Any]) -> Dict[str, Any]:
        current = self.get_user(user_id)
        role = str(payload.get("role", current["role"])).lower()
        if role not in ROLE_NAMES:
            raise ValueError("Invalid role.")
        active = 1 if bool(payload.get("active", current["active"])) else 0
        display_name = str(payload.get("display_name", current["display_name"])).strip()
        with self.connect() as connection:
            connection.execute(
                "UPDATE users SET display_name=?, role=?, active=?, updated_at=? WHERE id=?",
                (display_name, role, active, time.time(), int(user_id)),
            )
            if not active:
                connection.execute("DELETE FROM sessions WHERE user_id=?", (int(user_id),))
            self._audit_in_connection(
                connection, actor_user_id, "user.update", "user", str(user_id),
                {"role": role, "active": bool(active)}, "",
            )
        return self.get_user(user_id)

    def reset_password(self, actor_user_id: int, user_id: int, password: str) -> None:
        with self.connect() as connection:
            connection.execute(
                "UPDATE users SET password_hash=?, updated_at=? WHERE id=?",
                (hash_password(password), time.time(), int(user_id)),
            )
            connection.execute("DELETE FROM sessions WHERE user_id=?", (int(user_id),))
            self._audit_in_connection(
                connection, actor_user_id, "user.password_reset", "user", str(user_id), {}, "",
            )

    def authenticate_password(self, username: str, password: str) -> Optional[Dict[str, Any]]:
        with self.connect() as connection:
            row = connection.execute(
                "SELECT * FROM users WHERE username=? COLLATE NOCASE AND active=1",
                (str(username or "").strip(),),
            ).fetchone()
            if not row or not verify_password(password, row["password_hash"]):
                return None
            connection.execute("UPDATE users SET last_login_at=? WHERE id=?", (time.time(), row["id"]))
        return self.get_user(int(row["id"]))

    def verify_user_password(self, user_id: int, password: str) -> bool:
        with self.connect() as connection:
            row = connection.execute(
                "SELECT password_hash FROM users WHERE id=? AND active=1",
                (int(user_id),),
            ).fetchone()
        return bool(row and verify_password(password, row["password_hash"]))

    def create_session(
        self,
        user_id: int,
        hours: int,
        user_agent: str = "",
        client_ip: str = "",
    ) -> Dict[str, Any]:
        token = generate_session_token()
        csrf = generate_csrf_token()
        now = time.time()
        expires_at = now + max(1, int(hours)) * 3600
        with self.connect() as connection:
            connection.execute(
                """
                INSERT INTO sessions
                    (user_id, token_hash, csrf_token, created_at, expires_at,
                     last_seen_at, user_agent, client_ip)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    int(user_id), token_digest(token), csrf, now, expires_at, now,
                    str(user_agent or "")[:500], str(client_ip or "")[:200],
                ),
            )
        return {"token": token, "csrf_token": csrf, "expires_at": expires_at}

    def session_user(self, token: str, touch: bool = True) -> Optional[Dict[str, Any]]:
        if not token:
            return None
        now = time.time()
        with self.connect() as connection:
            row = connection.execute(
                """
                SELECT s.id AS session_id, s.csrf_token, s.expires_at,
                       u.id, u.username, u.display_name, u.role, u.active,
                       u.created_at, u.updated_at, u.last_login_at
                FROM sessions s
                JOIN users u ON u.id=s.user_id
                WHERE s.token_hash=? AND s.expires_at>? AND u.active=1
                """,
                (token_digest(token), now),
            ).fetchone()
            if not row:
                return None
            if touch:
                connection.execute("UPDATE sessions SET last_seen_at=? WHERE id=?", (now, row["session_id"]))
        result = dict(row)
        result.pop("active", None)
        return result

    def delete_session(self, token: str) -> None:
        if not token:
            return
        with self.connect() as connection:
            connection.execute("DELETE FROM sessions WHERE token_hash=?", (token_digest(token),))

    def purge_expired_sessions(self) -> None:
        with self.connect() as connection:
            connection.execute("DELETE FROM sessions WHERE expires_at<=?", (time.time(),))

    def authenticate_router_key(self, token: str) -> Optional[Dict[str, Any]]:
        if not str(token or "").startswith("tank_sk_"):
            return None
        self.deactivate_stale_router_keys()
        with self.connect() as connection:
            row = connection.execute(
                """
                SELECT k.id AS router_key_id, k.key_suffix, k.key_prefix,
                       k.access_scope, k.expires_at,
                       u.id, u.username, u.display_name, u.role
                FROM router_keys k
                JOIN users u ON u.id=k.user_id
                WHERE k.key_hash=? AND k.active=1 AND (k.expires_at IS NULL OR k.expires_at>?) AND u.active=1
                """,
                (token_digest(token), time.time()),
            ).fetchone()
            if not row:
                return None
            connection.execute("UPDATE router_keys SET last_used_at=? WHERE id=?", (time.time(), row["router_key_id"]))
        return dict(row)

    def catalog_hidden(self):
        with self.connect() as conn:
            return {row[0] for row in conn.execute("SELECT item_id FROM hidden_catalog_items")}

    def set_catalog_visibility(self, changes):
        if not isinstance(changes, dict) or any(
            not isinstance(key, str) or not 1 <= len(key) <= 512 or type(value) is not bool
            for key, value in changes.items()
        ):
            raise ValueError("Expected model or voice IDs and a visibility choice for each.")
        with self.connect() as conn:
            for key, visible in changes.items():
                if visible:
                    conn.execute("DELETE FROM hidden_catalog_items WHERE item_id=?", (key,))
                else:
                    conn.execute("INSERT OR IGNORE INTO hidden_catalog_items VALUES (?)", (key,))

    def list_router_keys(self, user_id: int) -> List[Dict[str, Any]]:
        self.deactivate_stale_router_keys()
        with self.connect() as connection:
            rows = connection.execute(
                """
                SELECT id, name, key_prefix, key_suffix, access_scope, expires_at, active, created_at, last_used_at,
                       CASE WHEN key_encrypted<>'' THEN 1 ELSE 0 END AS recoverable
                FROM router_keys WHERE user_id=? AND id NOT IN (SELECT key_id FROM removed_router_keys) ORDER BY created_at DESC
                """,
                (int(user_id),),
            ).fetchall()
        return [dict(row) for row in rows]

    def deactivate_stale_router_keys(self, now: Optional[float] = None) -> int:
        current = float(now or time.time())
        cutoff = current - ROUTER_KEY_IDLE_DAYS * 86400
        with self.connect() as connection:
            cursor = connection.execute(
                """
                UPDATE router_keys SET active=0
                WHERE active=1 AND expires_at IS NOT NULL AND expires_at<=?
                """,
                (current,),
            )
        return int(cursor.rowcount or 0)

    def reveal_router_key(self, user_id: int, key_id: Optional[int] = None) -> Dict[str, Any]:
        with self.connect() as connection:
            row = connection.execute(
                """
                SELECT id, key_encrypted, key_suffix
                FROM router_keys
                WHERE user_id=? AND active=1 AND (expires_at IS NULL OR expires_at>?)
                  AND (? IS NULL OR id=?)
                ORDER BY created_at DESC, id DESC
                LIMIT 1
                """,
                (int(user_id), time.time(), key_id, key_id),
            ).fetchone()
        if not row:
            raise KeyError("Active router key not found.")
        if not row["key_encrypted"]:
            raise ValueError(
                "This legacy API key cannot be revealed because only its hash was stored. "
                "Replace it once to enable password-confirmed access."
            )
        return {
            "key_id": row["id"],
            "router_key": self.secret_box.decrypt(row["key_encrypted"]),
            "router_key_suffix": str(row["key_suffix"]),
        }

    def create_router_key(self, actor_user_id: int, user_id: int, name: str = "key", access_scope: str = "full", expires_days: Optional[int] = None, *, group_ids=None) -> Dict[str, Any]:
        access_scope = str(access_scope or "full").strip().lower()
        if access_scope not in {"read", "full"}:
            raise ValueError("Key access must be read or full.")
        name = str(name or "key").strip()[:80]
        if not name:
            raise ValueError("Key name is required.")
        if expires_days is None or expires_days == "":
            expires_days = -1 if self.get_user(int(user_id))["role"]=="admin" else 60
        if isinstance(expires_days,str) and re.fullmatch(r"-1|[0-9]{1,4}",expires_days):
            expires_days=int(expires_days)
        if type(expires_days) is not int or (expires_days != -1 and not 1 <= expires_days <= 3650):
            raise ValueError("Choose Never (-1) or a whole number of days from 1 to 3650.")
        expires_at = None if expires_days==-1 else time.time()+expires_days*86400
        token, prefix, suffix = generate_router_key()
        now = time.time()
        with self.connect() as connection:
            cursor = connection.execute(
                """
                INSERT INTO router_keys
                    (user_id, name, key_hash, key_encrypted, key_prefix, key_suffix,
                     access_scope, expires_at, active, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, 1, ?)
                """,
                (
                    int(user_id),
                    name,
                    token_digest(token),
                    self.secret_box.encrypt(token),
                    prefix,
                    suffix,
                    access_scope,
                    expires_at,
                    now,
                ),
            )
            if group_ids is not None:
                from .model_access import ModelAccess
                ModelAccess.assign(connection,int(user_id),int(cursor.lastrowid),group_ids)
                connection.execute("INSERT INTO key_model_access VALUES(?,?,?)",
                                   (cursor.lastrowid,"[]",1))
            self._audit_in_connection(
                connection, actor_user_id, "router_key.create", "router_key",
                str(cursor.lastrowid), {"user_id": int(user_id), "suffix": suffix, "scope": access_scope, "expires_at": expires_at,"group_ids":group_ids or []}, "",
            )
        return {"router_key": token, "router_key_suffix": suffix, "id": int(cursor.lastrowid), "name": name, "access_scope": access_scope, "expires_at": expires_at}

    def revoke_router_key(self, actor_user_id: int, user_id: int, key_id: int) -> None:
        with self.connect() as connection:
            cursor = connection.execute("UPDATE router_keys SET active=0 WHERE id=? AND user_id=? AND active=1", (int(key_id), int(user_id)))
            if not cursor.rowcount:
                raise KeyError("Active key not found for that user.")
            self._audit_in_connection(connection, actor_user_id, "router_key.revoke", "router_key", str(key_id), {"user_id": int(user_id)}, "")

    def remove_inactive_router_key(self, actor_user_id: int, user_id: int, key_id: int) -> None:
        self.deactivate_stale_router_keys()
        with self.connect() as conn:
            row = conn.execute("SELECT active FROM router_keys WHERE id=? AND user_id=?",(key_id,user_id)).fetchone()
            if not row:
                raise KeyError("Key not found for this account.")
            if row["active"]:
                raise ValueError("Revoke the key before removing it from the list.")
            conn.execute("INSERT OR IGNORE INTO removed_router_keys VALUES (?,?)",(key_id,time.time()))
            self._audit_in_connection(conn,actor_user_id,"router_key.remove","router_key",str(key_id),{}, "")

    def rotate_router_key(self, actor_user_id: int, user_id: int) -> Dict[str, Any]:
        with self.connect() as connection:
            connection.execute("UPDATE router_keys SET active=0 WHERE user_id=? AND name='default'", (int(user_id),))
        return self.create_router_key(actor_user_id, user_id, "default", "full", None)

    def user_key_suffixes(self, user_id: int) -> List[str]:
        with self.connect() as connection:
            rows = connection.execute(
                "SELECT DISTINCT key_suffix FROM router_keys WHERE user_id=?",
                (int(user_id),),
            ).fetchall()
        return [str(row["key_suffix"]) for row in rows if row["key_suffix"]]

    def image_artifact_preferences(self, user_id: int) -> Dict[str, Any]:
        with self.connect() as connection:
            row = connection.execute(
                "SELECT retain_image_artifacts, updated_at FROM user_preferences WHERE user_id=?",
                (int(user_id),),
            ).fetchone()
        return {
            "retain_image_artifacts": bool(row and row["retain_image_artifacts"]),
            "updated_at": float(row["updated_at"]) if row else None,
            "retention_days": 30,
        }

    def set_image_artifact_preferences(
        self, actor_user_id: int, owner_user_id: int, retain_image_artifacts: bool
    ) -> Dict[str, Any]:
        now = time.time()
        with self.connect() as connection:
            connection.execute(
                """
                INSERT INTO user_preferences (user_id, retain_image_artifacts, updated_at)
                VALUES (?, ?, ?)
                ON CONFLICT(user_id) DO UPDATE SET
                    retain_image_artifacts=excluded.retain_image_artifacts,
                    updated_at=excluded.updated_at
                """,
                (int(owner_user_id), 1 if retain_image_artifacts else 0, now),
            )
            self._audit_in_connection(
                connection,
                actor_user_id,
                "image_artifacts.preferences",
                "user",
                str(owner_user_id),
                {"retain_image_artifacts": bool(retain_image_artifacts)},
                "",
            )
        return self.image_artifact_preferences(owner_user_id)

    def save_request_artifact(self, owner_user_id: int, payload: Dict[str, Any]) -> None:
        request_id = str(payload.get("request_id") or "").strip()
        if not request_id:
            raise ValueError("Request artifact needs a request ID.")
        created_at = float(payload.get("created_at") or time.time())
        expires_at = 253402300799.0 if self.get_user(owner_user_id)["role"]=="admin" else float(payload.get("expires_at") or (created_at + 30 * 86400))
        with self.connect() as connection:
            connection.execute(
                """
                INSERT INTO request_artifacts
                    (request_id, user_id, provider, model, endpoint, status, created_at, expires_at,
                     provider_request_json, provider_response_json, client_response_json, files_json)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(request_id) DO UPDATE SET
                    user_id=excluded.user_id, provider=excluded.provider, model=excluded.model,
                    endpoint=excluded.endpoint, status=excluded.status, created_at=excluded.created_at,
                    expires_at=excluded.expires_at, provider_request_json=excluded.provider_request_json,
                    provider_response_json=excluded.provider_response_json,
                    client_response_json=excluded.client_response_json, files_json=excluded.files_json
                """,
                (
                    request_id, int(owner_user_id), str(payload.get("provider") or ""),
                    str(payload.get("model") or ""), str(payload.get("endpoint") or ""),
                    str(payload.get("status") or "complete"), created_at, expires_at,
                    _json(payload.get("provider_request") or {}),
                    _json(payload.get("provider_response") or {}),
                    _json(payload.get("client_response") or {}),
                    _json(payload.get("files") or []),
                ),
            )

    def request_artifacts(
        self, owner_user_id: int, status: str = "", limit: int = 200
    ) -> List[Dict[str, Any]]:
        clauses = ["user_id=?"]
        values: List[Any] = [int(owner_user_id)]
        if status:
            clauses.append("status=?")
            values.append(str(status))
        values.append(max(1, min(500, int(limit))))
        with self.connect() as connection:
            rows = connection.execute(
                f"""
                SELECT request_id, user_id, provider, model, endpoint, status, created_at, expires_at, files_json, client_response_json
                FROM request_artifacts WHERE {' AND '.join(clauses)}
                ORDER BY created_at DESC LIMIT ?
                """,
                values,
            ).fetchall()
        result = []
        for row in rows:
            item = dict(row)
            item["files"] = _object(item.pop("files_json"), [])
            item["client_response"] = _object(item.pop("client_response_json"), {})
            result.append(item)
        return result

    def request_artifact_media(self, owner_user_id: int, request_id: str):
        with self.connect() as connection:
            row = connection.execute("""
                SELECT files_json FROM request_artifacts WHERE user_id=? AND request_id=?
            """, (owner_user_id, request_id)).fetchone()
        return _object(row[0], []) if row else []

    def request_artifact(self, owner_user_id: int, request_id: str) -> Dict[str, Any]:
        with self.connect() as connection:
            row = connection.execute(
                "SELECT * FROM request_artifacts WHERE user_id=? AND request_id=?",
                (int(owner_user_id), str(request_id)),
            ).fetchone()
        if not row:
            raise KeyError("Retained request details not found.")
        item = dict(row)
        for key in ("provider_request_json", "provider_response_json", "client_response_json", "files_json"):
            item[key[:-5]] = _object(item.pop(key), {} if key != "files_json" else [])
        return item

    def expired_request_artifacts(self, now: Optional[float] = None) -> List[Dict[str, Any]]:
        with self.connect() as connection:
            rows = connection.execute(
                "SELECT request_id, user_id, files_json FROM request_artifacts WHERE expires_at<=?",
                (float(now or time.time()),),
            ).fetchall()
        return [
            {**dict(row), "files": _object(row["files_json"], [])}
            for row in rows
        ]

    def delete_request_artifact(self, request_id: str) -> None:
        with self.connect() as connection:
            connection.execute("DELETE FROM request_artifacts WHERE request_id=?", (str(request_id),))

    @staticmethod
    def _audit_in_connection(
        connection: sqlite3.Connection,
        user_id: Optional[int],
        action: str,
        object_type: str,
        object_id: str,
        detail: Dict[str, Any],
        client_ip: str,
    ) -> None:
        connection.execute(
            """
            INSERT INTO audit_events
                (created_at, user_id, action, object_type, object_id, detail_json, client_ip)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (time.time(), user_id, action, object_type, object_id, _json(detail), client_ip),
        )

    def audit(
        self,
        user_id: Optional[int],
        action: str,
        object_type: str = "",
        object_id: str = "",
        detail: Optional[Dict[str, Any]] = None,
        client_ip: str = "",
    ) -> None:
        with self.connect() as connection:
            self._audit_in_connection(
                connection, user_id, action, object_type, object_id, detail or {}, client_ip,
            )

    def list_audit(self, limit: int = 250, kind: str = "all", outcome: str = "") -> List[Dict[str, Any]]:
        normalized_kind = str(kind or "all").strip().lower()
        normalized_outcome = str(outcome or "").strip().lower()
        clauses = []
        values: List[Any] = []
        if normalized_kind == "login":
            clauses.append("a.action LIKE 'auth.%'")
        elif normalized_kind == "events":
            clauses.append("a.action NOT LIKE 'auth.%'")
        if normalized_outcome == "failed":
            clauses.append("a.action LIKE '%failed%'")
        elif normalized_outcome == "success":
            clauses.append("a.action NOT LIKE '%failed%'")
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        with self.connect() as connection:
            rows = connection.execute(
                f"""
                SELECT a.id, a.created_at, a.user_id, u.username, a.action,
                       a.object_type, a.object_id, a.detail_json, a.client_ip
                FROM audit_events a
                LEFT JOIN users u ON u.id=a.user_id
                {where}
                ORDER BY a.id DESC LIMIT ?
                """,
                (*values, max(1, min(2000, int(limit)))),
            ).fetchall()
        result = []
        for row in rows:
            item = dict(row)
            item["detail"] = _object(item.pop("detail_json"), {})
            result.append(item)
        return result

    def record_api_request(
        self,
        *,
        user_id: Optional[int],
        key_suffix: str = "",
        method: str,
        path: str,
        query_keys: str = "",
        status_code: int,
        outcome: str,
        elapsed_ms: float,
        client_ip: str = "",
        user_agent: str = "",
        model: str = "",
        provider: str = "",
        request_id: str = "",
        detail: Optional[Dict[str, Any]] = None,
    ) -> None:
        now = time.time()
        with self.connect() as connection:
            level=connection.execute("SELECT level FROM event_options WHERE id=1").fetchone()
            reduced=level and level[0]!="all"
            if reduced and status_code!=200 and outcome=="success" and status_code<400:
                return
            connection.execute(
                """
                INSERT INTO api_request_events
                    (created_at, completed_at, user_id, key_suffix, method, path, query_keys,
                     status_code, outcome, elapsed_ms, client_ip, user_agent, model, provider,
                     request_id, detail_json)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    now, now, int(user_id) if user_id is not None else None,
                    str(key_suffix or "")[-12:], str(method or "")[:16], str(path or "")[:500],
                    str(query_keys or "")[:1000], int(status_code or 500),
                    "success" if str(outcome or "").lower() == "success" else "failed",
                    round(max(0.0, float(elapsed_ms or 0)), 2), str(client_ip or "")[:200],
                    str(user_agent or "")[:500], str(model or "")[:300], str(provider or "")[:100],
                    str(request_id or "")[:120], _json(detail or {}),
                ),
            )
            if reduced and status_code==200 and outcome=="success":
                # Use the existing user/time index, without rebuilding the full
                # event store on first startup after an upgrade.
                connection.execute("""DELETE FROM api_request_events WHERE id IN (
                  SELECT id FROM api_request_events INDEXED BY api_request_user_idx
                  WHERE user_id IS ? AND path=? AND status_code=200 AND outcome='success'
                  ORDER BY created_at DESC,id DESC LIMIT 100 OFFSET 10)""",(user_id,path))
            connection.execute(
                "DELETE FROM api_request_events WHERE created_at < ?",
                (now - API_REQUEST_RETENTION_DAYS * 86400,),
            )

    def purge_old_api_requests(self, days: int = API_REQUEST_RETENTION_DAYS) -> int:
        cutoff = time.time() - max(1, int(days)) * 86400
        with self.connect() as connection:
            cursor = connection.execute(
                "DELETE FROM api_request_events WHERE created_at < ?",
                (cutoff,),
            )
        return int(cursor.rowcount or 0)

    def list_api_requests(
        self, outcome: str = "", days: int = API_REQUEST_RETENTION_DAYS, limit: int = 500
    ) -> List[Dict[str, Any]]:
        normalized_outcome = str(outcome or "").strip().lower()
        clauses = ["a.created_at >= ?"]
        values: List[Any] = [time.time() - max(1, min(90, int(days))) * 86400]
        if normalized_outcome in ("success", "failed"):
            clauses.append("a.outcome=?")
            values.append(normalized_outcome)
        values.append(max(1, min(2000, int(limit))))
        with self.connect() as connection:
            rows = connection.execute(
                f"""
                SELECT a.id, a.created_at, a.completed_at, a.user_id, u.username,
                       a.key_suffix, a.method, a.path, a.query_keys, a.status_code,
                       a.outcome, a.elapsed_ms, a.client_ip, a.user_agent, a.model,
                       a.provider, a.request_id, a.detail_json
                FROM api_request_events a
                LEFT JOIN users u ON u.id=a.user_id
                WHERE {' AND '.join(clauses)}
                ORDER BY a.id DESC LIMIT ?
                """,
                values,
            ).fetchall()
        result = []
        for row in rows:
            item = dict(row)
            item["detail"] = _object(item.pop("detail_json"), {})
            result.append(item)
        return result

    def provider_definitions(self, include_disabled: bool = False) -> List[Dict[str, Any]]:
        where = "" if include_disabled else "WHERE enabled=1"
        with self.connect() as connection:
            rows = connection.execute(
                f"SELECT * FROM provider_definitions {where} ORDER BY display_name COLLATE NOCASE"
            ).fetchall()
        result = []
        for row in rows:
            item = dict(row)
            item["capabilities"] = _object(item.pop("capabilities_json"), [])
            item["config_schema"] = _object(item.pop("config_schema_json"), {})
            item["enabled"] = bool(item["enabled"])
            item["builtin"] = bool(item["builtin"])
            result.append(item)
        return result

    def get_provider_definition(self, provider_id_or_slug: Any) -> Dict[str, Any]:
        field = "id" if str(provider_id_or_slug).isdigit() else "slug"
        with self.connect() as connection:
            row = connection.execute(
                f"SELECT * FROM provider_definitions WHERE {field}=?",
                (int(provider_id_or_slug) if field == "id" else str(provider_id_or_slug).lower(),),
            ).fetchone()
        if not row:
            raise KeyError("Provider definition not found.")
        item = dict(row)
        item["capabilities"] = _object(item.pop("capabilities_json"), [])
        item["config_schema"] = _object(item.pop("config_schema_json"), {})
        item["enabled"] = bool(item["enabled"])
        item["builtin"] = bool(item["builtin"])
        return item

    def save_provider_definition(self, actor_user_id: int, payload: Dict[str, Any]) -> Dict[str, Any]:
        provider_id = payload.get("id")
        slug = _clean_slug(payload.get("slug"))
        display_name = str(payload.get("display_name") or slug).strip()
        driver = str(payload.get("driver") or "openai_compatible").strip().lower()
        if driver not in ("openai_compatible", "wavespeed", "replicate", "venice", "huggingface", "custom"):
            raise ValueError("Unsupported provider driver.")
        base_url = str(payload.get("base_url") or "").strip().rstrip("/")
        capabilities = payload.get("capabilities") or []
        if not isinstance(capabilities, list):
            raise ValueError("Capabilities must be a list.")
        config_schema = payload.get("config_schema") or {}
        if not isinstance(config_schema, dict):
            raise ValueError("Config schema must be an object.")
        module_path = str(payload.get("module_path") or "").strip()
        enabled = 1 if bool(payload.get("enabled", True)) else 0
        now = time.time()
        with self.connect() as connection:
            if provider_id:
                connection.execute(
                    """
                    UPDATE provider_definitions SET
                        slug=?, display_name=?, driver=?, base_url=?,
                        capabilities_json=?, config_schema_json=?, module_path=?,
                        enabled=?, updated_at=?
                    WHERE id=?
                    """,
                    (
                        slug, display_name, driver, base_url, _json(capabilities),
                        _json(config_schema), module_path, enabled, now, int(provider_id),
                    ),
                )
                saved_id = int(provider_id)
                action = "provider.update"
            else:
                cursor = connection.execute(
                    """
                    INSERT INTO provider_definitions
                        (slug, display_name, driver, base_url, capabilities_json,
                         config_schema_json, module_path, enabled, builtin,
                         created_by, created_at, updated_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, 0, ?, ?, ?)
                    """,
                    (
                        slug, display_name, driver, base_url, _json(capabilities),
                        _json(config_schema), module_path, enabled, actor_user_id, now, now,
                    ),
                )
                saved_id = int(cursor.lastrowid)
                action = "provider.create"
            self._audit_in_connection(
                connection, actor_user_id, action, "provider", str(saved_id),
                {"slug": slug, "driver": driver}, "",
            )
        return self.get_provider_definition(saved_id)

    def list_provider_accounts(self, user_id: int, include_disabled: bool = True) -> List[Dict[str, Any]]:
        enabled_clause = "" if include_disabled else "AND a.enabled=1"
        with self.connect() as connection:
            rows = connection.execute(
                f"""
                SELECT a.id, a.user_id, a.provider_id, a.label, a.config_json,
                       a.enabled, a.created_at, a.updated_at,
                       CASE WHEN a.secret_encrypted='' THEN 0 ELSE 1 END AS has_secret,
                       p.slug AS provider_slug, p.display_name AS provider_name,
                       p.driver, p.base_url, p.capabilities_json
                FROM provider_accounts a
                JOIN provider_definitions p ON p.id=a.provider_id
                WHERE a.user_id=? {enabled_clause}
                ORDER BY p.display_name COLLATE NOCASE, a.label COLLATE NOCASE
                """,
                (int(user_id),),
            ).fetchall()
        result = []
        for row in rows:
            item = dict(row)
            item["config"] = _object(item.pop("config_json"), {})
            item["capabilities"] = _object(item.pop("capabilities_json"), [])
            item["enabled"] = bool(item["enabled"])
            item["has_secret"] = bool(item["has_secret"])
            result.append(item)
        return result

    def save_provider_account(self, actor_user_id: int, owner_user_id: int, payload: Dict[str, Any]) -> Dict[str, Any]:
        account_id = payload.get("id")
        provider = self.get_provider_definition(payload.get("provider_id") or payload.get("provider_slug"))
        label = str(payload.get("label") or "default").strip()[:100]
        if not label:
            raise ValueError("Account label is required.")
        config = payload.get("config") or {}
        if not isinstance(config, dict):
            raise ValueError("Provider configuration must be an object.")
        endpoint_override = str(config.get("base_url") or "").strip()
        if endpoint_override:
            from urllib.parse import urlsplit
            parts = urlsplit(endpoint_override)
            if parts.scheme not in {"http", "https"} or not parts.hostname or parts.username or parts.password or parts.query or parts.fragment:
                raise ValueError("Cloud endpoint override must be an http(s) URL without credentials, query, or fragment.")
            config["base_url"] = endpoint_override.rstrip("/")
        enabled = 1 if bool(payload.get("enabled", True)) else 0
        secret_supplied = "secret" in payload and payload.get("secret") is not None
        encrypted_secret = self.secret_box.encrypt(str(payload.get("secret") or "")) if secret_supplied else None
        now = time.time()
        with self.connect() as connection:
            if account_id:
                existing = connection.execute(
                    "SELECT user_id, secret_encrypted FROM provider_accounts WHERE id=?",
                    (int(account_id),),
                ).fetchone()
                if not existing or int(existing["user_id"]) != int(owner_user_id):
                    raise PermissionError("Provider account is not owned by this user.")
                final_secret = encrypted_secret if secret_supplied else existing["secret_encrypted"]
                connection.execute(
                    """
                    UPDATE provider_accounts SET provider_id=?, label=?, secret_encrypted=?,
                        config_json=?, enabled=?, updated_at=? WHERE id=?
                    """,
                    (
                        provider["id"], label, final_secret, _json(config), enabled,
                        now, int(account_id),
                    ),
                )
                saved_id = int(account_id)
                action = "provider_account.update"
            else:
                cursor = connection.execute(
                    """
                    INSERT INTO provider_accounts
                        (user_id, provider_id, label, secret_encrypted, config_json,
                         enabled, created_at, updated_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        int(owner_user_id), provider["id"], label, encrypted_secret or "",
                        _json(config), enabled, now, now,
                    ),
                )
                saved_id = int(cursor.lastrowid)
                action = "provider_account.create"
            self._audit_in_connection(
                connection, actor_user_id, action, "provider_account", str(saved_id),
                {"owner_user_id": int(owner_user_id), "provider": provider["slug"], "label": label}, "",
            )
        return next(item for item in self.list_provider_accounts(owner_user_id) if item["id"] == saved_id)

    def delete_provider_account(self, actor_user_id: int, owner_user_id: int, account_id: int) -> None:
        with self.connect() as connection:
            row = connection.execute(
                "SELECT user_id FROM provider_accounts WHERE id=?", (int(account_id),)
            ).fetchone()
            if not row or int(row["user_id"]) != int(owner_user_id):
                raise PermissionError("Provider account is not owned by this user.")
            connection.execute("DELETE FROM provider_accounts WHERE id=?", (int(account_id),))
            self._audit_in_connection(
                connection, actor_user_id, "provider_account.delete", "provider_account",
                str(account_id), {"owner_user_id": int(owner_user_id)}, "",
            )

    def provider_account_secret(self, account_id: int, owner_user_id: int) -> Tuple[Dict[str, Any], str]:
        with self.connect() as connection:
            row = connection.execute(
                """
                SELECT a.*, p.slug AS provider_slug, p.driver, p.base_url,
                       p.capabilities_json
                FROM provider_accounts a
                JOIN provider_definitions p ON p.id=a.provider_id
                WHERE a.id=? AND a.user_id=? AND a.enabled=1 AND p.enabled=1
                """,
                (int(account_id), int(owner_user_id)),
            ).fetchone()
        if not row:
            raise KeyError("Enabled provider account not found.")
        item = dict(row)
        secret = self.secret_box.decrypt(item.pop("secret_encrypted"))
        item["config"] = _object(item.pop("config_json"), {})
        item["capabilities"] = _object(item.pop("capabilities_json"), [])
        return item, secret

    def list_model_profiles(self, user_id: int, include_disabled: bool = True) -> List[Dict[str, Any]]:
        enabled_clause = "" if include_disabled else "AND m.enabled=1 AND a.enabled=1 AND p.enabled=1"
        with self.connect() as connection:
            rows = connection.execute(
                f"""
                SELECT m.*, a.label AS account_label, a.provider_id,
                       p.slug AS provider_slug, p.display_name AS provider_name,
                       p.driver, p.base_url
                FROM model_profiles m
                JOIN provider_accounts a ON a.id=m.provider_account_id
                JOIN provider_definitions p ON p.id=a.provider_id
                WHERE m.user_id=? {enabled_clause}
                ORDER BY m.public_id COLLATE NOCASE, m.capability
                """,
                (int(user_id),),
            ).fetchall()
        result = []
        for row in rows:
            item = dict(row)
            item["query_controls"] = _object(item.pop("query_controls_json"), {})
            item["provider_params"] = _object(item.pop("provider_params_json"), {})
            item["enabled"] = bool(item["enabled"])
            result.append(item)
        return result

    def save_model_profile(self, actor_user_id: int, owner_user_id: int, payload: Dict[str, Any], *, connection=None) -> Dict[str, Any]:
        profile_id = payload.get("id")
        account_id = int(payload.get("provider_account_id") or 0)
        account, _ = self.provider_account_secret(account_id, owner_user_id)
        public_id = str(payload.get("public_id") or "").strip()
        if not re.fullmatch(r"[A-Za-z0-9_.:/@-]{2,240}", public_id):
            raise ValueError("Public model ID contains unsupported characters.")
        provider_model = str(payload.get("provider_model") or "").strip()
        if not provider_model:
            raise ValueError("Provider model is required.")
        capability = str(payload.get("capability") or "").strip().lower()
        if capability not in (
            "images.generate", "images.edit", "audio.speech", "audio.transcribe",
            "audio.translate", "video.generate", "video.edit", "chat", "responses", "completions", "embeddings", "decisions",
        ):
            raise ValueError("Unsupported capability.")
        query_controls = payload.get("query_controls") or {}
        provider_params = payload.get("provider_params") or {}
        if not isinstance(query_controls, dict) or not isinstance(provider_params, dict):
            raise ValueError("Query controls and provider parameters must be objects.")
        from text_routes import TEXT_ENDPOINTS
        if "native_text_apis" in query_controls:
            declared = query_controls["native_text_apis"]
            if capability not in TEXT_ENDPOINTS or not isinstance(declared,list) or any(
                    not isinstance(api,str) or api not in TEXT_ENDPOINTS for api in declared):
                raise ValueError("Choose valid text APIs for this model.")
            query_controls["native_text_apis"] = list(dict.fromkeys([capability,*declared]))
        endpoint_path = str(payload.get("endpoint_path") or "").strip()
        image_key = str(payload.get("image_key") or "").strip()
        display_name = str(payload.get("display_name") or public_id).strip()
        enabled = 1 if bool(payload.get("enabled", True)) else 0
        intercept = str(payload.get("ai_intercept_mode") or "none").strip().lower()
        if intercept not in {"none", "request", "response", "both"}:
            raise ValueError("AI interception must be none, request, response, or both.")
        stream_policy = str(payload.get("stream_policy") or "client").strip().lower()
        if stream_policy not in {"client", "force_stream", "force_sync"}:
            raise ValueError("Stream delivery must be client, force_stream, or force_sync.")
        rate_count = max(0, min(10000, int(payload.get("rate_limit_count") or 0)))
        rate_window = max(1, min(86400, int(payload.get("rate_limit_window_seconds") or 300)))
        cloud_exposed = 1 if bool(payload.get("cloud_exposed", False)) else 0
        imb_enabled = 1 if bool(payload.get("imb_enabled", True)) else 0
        skills_json = _json(payload.get("skills") or [])
        now = time.time()
        with (self.connect() if connection is None else nullcontext(connection)) as con:
            if profile_id:
                existing = con.execute(
                    "SELECT user_id FROM model_profiles WHERE id=?", (int(profile_id),)
                ).fetchone()
                if not existing or int(existing["user_id"]) != int(owner_user_id):
                    raise PermissionError("Model profile is not owned by this user.")
                con.execute(
                    """
                    UPDATE model_profiles SET provider_account_id=?, public_id=?, display_name=?,
                        provider_model=?, capability=?, endpoint_path=?, image_key=?,
                        query_controls_json=?, provider_params_json=?, stream_policy=?, rate_limit_count=?,
                        rate_limit_window_seconds=?, ai_intercept_mode=?, cloud_exposed=?, imb_enabled=?,
                        skills_json=?, enabled=?, updated_at=?
                    WHERE id=?
                    """,
                    (
                        account_id, public_id, display_name, provider_model, capability,
                        endpoint_path, image_key, _json(query_controls), _json(provider_params),
                        stream_policy, rate_count, rate_window, intercept, cloud_exposed,
                        imb_enabled, skills_json, enabled, now, int(profile_id),
                    ),
                )
                saved_id = int(profile_id)
                action = "model_profile.update"
            else:
                cursor = con.execute(
                    """
                    INSERT INTO model_profiles
                        (user_id, provider_account_id, public_id, display_name,
                         provider_model, capability, endpoint_path, image_key,
                         query_controls_json, provider_params_json, stream_policy, rate_limit_count,
                         rate_limit_window_seconds, ai_intercept_mode, cloud_exposed, imb_enabled,
                         skills_json, enabled, created_at, updated_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        int(owner_user_id), account_id, public_id, display_name,
                        provider_model, capability, endpoint_path, image_key,
                        _json(query_controls), _json(provider_params), stream_policy, rate_count,
                        rate_window, intercept, cloud_exposed, imb_enabled, skills_json, enabled, now, now,
                    ),
                )
                saved_id = int(cursor.lastrowid)
                action = "model_profile.create"
            if "media_guard_enabled" in payload:
                con.execute("UPDATE model_profiles SET media_guard_enabled=? WHERE id=?", (int(bool(payload["media_guard_enabled"])),saved_id))
            self._audit_in_connection(
                con, actor_user_id, action, "model_profile", str(saved_id),
                {
                    "owner_user_id": int(owner_user_id), "public_id": public_id,
                    "provider": account["provider_slug"], "capability": capability,
                }, "",
            )
        if connection is not None:
            return {"id": saved_id}
        return next(item for item in self.list_model_profiles(owner_user_id) if item["id"] == saved_id)

    def import_model_capabilities(self, actor_id, owner_id, account_id, routes):
        """Add all selected capabilities together, preserving existing route settings."""
        if not isinstance(routes, list) or not 1 <= len(routes) <= 150:
            raise ValueError("Select between 1 and 150 capabilities.")
        self.provider_account_secret(account_id, owner_id)
        from text_routes import group_import
        routes = group_import(routes)
        added, retained = [], []
        with self.connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            for route in routes:
                if not isinstance(route, dict):
                    raise ValueError("Each capability must be an object.")
                alias = str(route.get("public_id") or "").strip()
                model = str(route.get("provider_model") or "").strip()
                cap = str(route.get("capability") or "").strip().lower()
                image_key = str(route.get("image_key") or "").strip()
                text_apis = route.get("native_text_apis") or []
                if image_key and (not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_.-]{0,127}", image_key)
                                  or cap not in {"images.edit", "video.edit"}):
                    raise ValueError("Enter a valid provider image field for the edit route.")
                if connection.execute(
                    "SELECT 1 FROM model_routers WHERE user_id=? AND public_id=? COLLATE NOCASE",
                    (owner_id, alias),
                ).fetchone():
                    raise ValueError(f"'{alias}' is a named router. Edit its routes or use a different client name.")
                old = connection.execute(
                    """SELECT id, provider_account_id, provider_model, image_key, enabled,query_controls_json FROM model_profiles
                       WHERE user_id=? AND public_id=? COLLATE NOCASE AND capability=?""",
                    (owner_id, alias, cap),
                ).fetchone()
                if not old and text_apis:
                    old = connection.execute("""SELECT id,provider_account_id,provider_model,image_key,enabled,query_controls_json
                        FROM model_profiles WHERE user_id=? AND public_id=? COLLATE NOCASE AND provider_account_id=?
                        AND provider_model=? AND capability IN ('chat','responses','completions')
                        ORDER BY id LIMIT 1""",(owner_id,alias,account_id,model)).fetchone()
                if old:
                    if old["provider_account_id"] != account_id or old["provider_model"] != model:
                        raise ValueError(f"'{alias}' already uses a different upstream for {cap}. Open that profile to change it.")
                    if not old["enabled"]:
                        raise ValueError(f"'{alias}' is disabled for {cap}. Enable its saved profile first.")
                    if image_key and image_key != old["image_key"]:
                        connection.execute("UPDATE model_profiles SET image_key=?,updated_at=? WHERE id=?",
                                           (image_key,time.time(),old["id"]))
                        self._audit_in_connection(connection,actor_id,"model_profile.image_key","model_profile",
                                                  str(old["id"]),{"image_key":image_key},"")
                    if text_apis:
                        saved = _object(old["query_controls_json"],{})
                        saved["native_text_apis"] = list(dict.fromkeys([*saved.get("native_text_apis",[]),*text_apis]))
                        if route.get("vision") is not None:
                            saved["vision_input"] = route["vision"] is True
                        connection.execute("UPDATE model_profiles SET query_controls_json=?,updated_at=? WHERE id=?",
                                           (_json(saved),time.time(),old["id"]))
                        self._audit_in_connection(connection,actor_id,"model_profile.text_apis","model_profile",
                                                  str(old["id"]),{"apis":saved["native_text_apis"]},"")
                    retained.append(old["id"])
                    continue
                saved = self.save_model_profile(actor_id, owner_id, {
                    "provider_account_id": account_id, "public_id": alias, "provider_model": model,
                    "capability":cap,"image_key":image_key,"cloud_exposed":True,"enabled":True,
                    "query_controls":{**({"native_text_apis":text_apis} if text_apis else {}),
                                      **({"vision_input":route["vision"] is True} if route.get("vision") is not None else {})},
                }, connection=connection)
                added.append(saved["id"])
        return {"added": added, "existing": retained}

    def delete_model_profile(self, actor_user_id: int, owner_user_id: int, profile_id: int) -> None:
        with self.connect() as connection:
            row = connection.execute(
                "SELECT user_id FROM model_profiles WHERE id=?", (int(profile_id),)
            ).fetchone()
            if not row or int(row["user_id"]) != int(owner_user_id):
                raise PermissionError("Model profile is not owned by this user.")
            connection.execute("DELETE FROM model_profiles WHERE id=?", (int(profile_id),))
            self._audit_in_connection(
                connection, actor_user_id, "model_profile.delete", "model_profile",
                str(profile_id), {"owner_user_id": int(owner_user_id)}, "",
            )

    def resolve_model_profile(self, user_id: int, public_id: str, capability: str = "") -> Optional[Dict[str, Any]]:
        query = """
            SELECT m.*, a.secret_encrypted, a.config_json AS account_config_json,
                   a.label AS account_label, p.slug AS provider_slug, p.driver,
                   p.base_url, p.capabilities_json
            FROM model_profiles m
            JOIN provider_accounts a ON a.id=m.provider_account_id
            JOIN provider_definitions p ON p.id=a.provider_id
            WHERE m.user_id=? AND m.public_id=? COLLATE NOCASE
              AND m.enabled=1 AND a.enabled=1 AND p.enabled=1
        """
        params: List[Any] = [int(user_id), str(public_id)]
        if capability:
            query += " AND m.capability=?"
            params.append(str(capability))
        query += " ORDER BY m.updated_at DESC LIMIT 1"
        with self.connect() as connection:
            row = connection.execute(query, params).fetchone()
        if not row:
            return None
        item = dict(row)
        item["provider_secret"] = self.secret_box.decrypt(item.pop("secret_encrypted"))
        item["account_config"] = _object(item.pop("account_config_json"), {})
        item["query_controls"] = _object(item.pop("query_controls_json"), {})
        item["provider_params"] = _object(item.pop("provider_params_json"), {})
        item["capabilities"] = _object(item.pop("capabilities_json"), [])
        return item

    def model_catalog(self, user_id: int) -> List[Dict[str, Any]]:
        profiles = self.list_model_profiles(user_id, include_disabled=False)
        from text_routes import native_text_apis
        grouped: Dict[str, Dict[str, Any]] = {}
        for profile in profiles:
            if (profile.get("query_controls") or {}).get("router_component"):
                continue
            item = grouped.setdefault(
                profile["public_id"].casefold(),
                {
                    "id": profile["public_id"],
                    "object": "model",
                    "created": int(profile["created_at"]),
                    "owned_by": profile["provider_slug"],
                    "provider": profile["provider_slug"],
                    "provider_model": profile["provider_model"],
                    "display_name": profile["display_name"],
                    "capabilities": [],
                    "profiles": [],
                },
            )
            flags = native_text_apis(profile) or [profile["capability"]]
            if (profile.get("query_controls") or {}).get("vision_input") is True:
                flags.append("vision")
            item["capabilities"] = list(dict.fromkeys(item["capabilities"]+flags))
            item["profiles"].append(
                {
                    "profile_id": profile["id"],
                    "capability": profile["capability"],
                    "endpoint_path": profile["endpoint_path"],
                    "image_key": profile["image_key"],
                    "query_controls": profile["query_controls"],
                    "provider_params": profile["provider_params"],
                }
            )
        return list(grouped.values())

    def list_model_routers(self, user_id: int) -> List[Dict[str, Any]]:
        with self.connect() as connection:
            rows = connection.execute(
                """SELECT r.*,(SELECT json_group_object(capability,slug) FROM model_links WHERE router_id=r.id) AS links
                    FROM model_routers r WHERE user_id=? ORDER BY public_id COLLATE NOCASE""",
                (int(user_id),),
            ).fetchall()
        result = []
        for row in rows:
            item = dict(row)
            item["links"] = _object(item["links"], {})
            item["bindings"] = _object(item.pop("bindings_json"), {})
            item["policy"] = _object(item.pop("policy_json"), {})
            item["ai_routing_enabled"] = bool(item["ai_routing_enabled"])
            item["enabled"] = bool(item["enabled"])
            result.append(item)
        return result

    def model_router(self, user_id: int, public_id: str) -> Optional[Dict[str, Any]]:
        with self.connect() as connection:
            row = connection.execute(
                "SELECT * FROM model_routers WHERE user_id=? AND public_id=? COLLATE NOCASE AND enabled=1",
                (int(user_id), str(public_id)),
            ).fetchone()
        if not row:
            return None
        item = dict(row)
        item["bindings"] = _object(item.pop("bindings_json"), {})
        item["policy"] = _object(item.pop("policy_json"), {})
        item["ai_routing_enabled"] = bool(item["ai_routing_enabled"])
        item["enabled"] = bool(item["enabled"])
        return item

    def resolve_model_profile_by_id(self, user_id: int, profile_id: int) -> Optional[Dict[str, Any]]:
        with self.connect() as connection:
            row = connection.execute(
                """
                SELECT m.*, a.secret_encrypted, a.config_json AS account_config_json,
                       a.label AS account_label, p.slug AS provider_slug, p.driver,
                       p.base_url, p.capabilities_json
                FROM model_profiles m
                JOIN provider_accounts a ON a.id=m.provider_account_id
                JOIN provider_definitions p ON p.id=a.provider_id
                WHERE m.id=? AND m.user_id=? AND m.enabled=1 AND a.enabled=1 AND p.enabled=1
                """,
                (int(profile_id), int(user_id)),
            ).fetchone()
        if not row:
            return None
        item = dict(row)
        item["provider_secret"] = self.secret_box.decrypt(item.pop("secret_encrypted"))
        item["account_config"] = _object(item.pop("account_config_json"), {})
        item["query_controls"] = _object(item.pop("query_controls_json"), {})
        item["provider_params"] = _object(item.pop("provider_params_json"), {})
        item["capabilities"] = _object(item.pop("capabilities_json"), [])
        return item

    def save_model_router(self, actor_user_id: int, owner_user_id: int, payload: Dict[str, Any], *, connection=None) -> Dict[str, Any]:
        router_id = payload.get("id")
        public_id = str(payload.get("public_id") or "").strip()
        if not re.fullmatch(r"[A-Za-z0-9_.:@/-]{2,160}", public_id):
            raise ValueError("Router model name must use letters, numbers, dot, dash, underscore, colon, slash, or @.")
        display_name = str(payload.get("display_name") or public_id).strip()[:160]
        bindings = payload.get("bindings") or {}
        if not isinstance(bindings, dict):
            raise ValueError("Router capability bindings must be an object.")
        intercept = str(payload.get("ai_intercept_mode") or "none").strip().lower()
        if intercept not in {"none", "request", "response", "both"}:
            raise ValueError("AI interception must be none, request, response, or both.")
        rate_count = max(0, min(10000, int(payload.get("rate_limit_count") or 0)))
        rate_window = max(1, min(86400, int(payload.get("rate_limit_window_seconds") or 300)))
        cloud_exposed = 1 if bool(payload.get("cloud_exposed", False)) else 0
        imb_enabled = 1 if bool(payload.get("imb_enabled", True)) else 0
        skills_json = _json(payload.get("skills") or [])
        allowed_caps = {
            "chat", "responses", "completions", "vision", "embeddings",
            "images.generate", "images.edit", "audio.speech", "audio.transcribe",
            "audio.translate", "video.generate", "video.edit", "decisions",
        }
        cleaned = {}
        from contextlib import nullcontext
        managed = connection is None
        with (self.connect() if managed else nullcontext(connection)) as connection:
            if connection.execute(
                "SELECT 1 FROM model_profiles WHERE user_id=? AND public_id=? COLLATE NOCASE",
                (int(owner_user_id), public_id),
            ).fetchone():
                raise ValueError("That model name is already used by a direct profile. Choose a distinct router name.")
            for capability, raw_ids in bindings.items():
                capability = str(capability).strip().lower()
                if capability not in allowed_caps:
                    raise ValueError("Unsupported router capability: " + capability)
                if not isinstance(raw_ids, list):
                    raw_ids = [raw_ids]
                ids = []
                local_caps = {
                    "local:audio:moonshine-en": "audio.transcribe",
                    "local:audio:faster-whisper": "audio.transcribe",
                    "local:audio:moonshine-tts": "audio.speech",
                    "local:audio:pocket-tts": "audio.speech",
                    "local:audio:edge-tts": "audio.speech",
                    "local:embeddings:minilm": "embeddings",
                    "local:decisions:rules": "decisions",
                }
                for raw_id in raw_ids:
                    raw_id = str(raw_id).strip()
                    if re.fullmatch(r"local:whisper:[A-Za-z0-9_.-]{1,128}", raw_id):
                        source_cap = "audio.transcribe"
                        route_id = raw_id
                    elif raw_id in local_caps:
                        source_cap = local_caps[raw_id]
                        route_id = raw_id
                    else:
                        try:
                            profile_id = int(raw_id)
                        except (TypeError, ValueError) as exc:
                            raise ValueError("Choose a saved profile or a registered local model.") from exc
                        row = connection.execute(
                            """
                            SELECT m.capability FROM model_profiles m
                            JOIN provider_accounts a ON a.id=m.provider_account_id
                            JOIN provider_definitions p ON p.id=a.provider_id
                            WHERE m.id=? AND m.user_id=? AND m.enabled=1 AND a.enabled=1 AND p.enabled=1
                            """,
                            (profile_id, int(owner_user_id)),
                        ).fetchone()
                        if not row:
                            raise ValueError("A selected route is missing, disabled, or belongs to another user.")
                        source_cap = str(row["capability"])
                        route_id = profile_id
                    from local_decisions import supports_route
                    if not supports_route(capability, source_cap):
                        raise ValueError(f"Selected route does not support {capability}.")
                    if route_id not in ids:
                        ids.append(route_id)
                if ids:
                    cleaned[capability] = ids[:12]
            if not cleaned:
                raise ValueError("Select at least one saved route for the router model.")
            instruction = str(payload.get("route_instruction") or "").strip()
            if len(instruction) > 4000:
                raise ValueError("Routing instruction must be 4000 characters or fewer.")
            enabled = 1 if bool(payload.get("enabled", True)) else 0
            ai_routing = 1 if bool(payload.get("ai_routing_enabled", False)) else 0
            now = time.time()
            if router_id:
                existing = connection.execute(
                    "SELECT user_id,policy_json FROM model_routers WHERE id=?", (int(router_id),)
                ).fetchone()
                if not existing or int(existing["user_id"]) != int(owner_user_id):
                    raise PermissionError("Router model is not owned by this user.")
                from routing_rules import validate_policy
                from combined_models import snapshot_routes
                snapshot_routes(connection,router_id,actor_user_id)
                existing_policy = _object(existing["policy_json"], {})
                if "policy" not in payload:
                    existing_policy["routing_rules"] = [
                        row for row in existing_policy.get("routing_rules", [])
                        if row["profile_id"] in {str(item) for item in cleaned.get(row["capability"],[])}
                    ]
                provided_policy = payload.get("policy", {})
                if not isinstance(provided_policy, dict):
                    raise ValueError("Choose model options and routing rules.")
                policy = validate_policy({**existing_policy, **provided_policy}, cleaned)
                connection.execute(
                    """UPDATE model_routers SET public_id=?,display_name=?,bindings_json=?,
                       ai_routing_enabled=?,route_instruction=?,rate_limit_count=?,rate_limit_window_seconds=?,
                       ai_intercept_mode=?,cloud_exposed=?,imb_enabled=?,skills_json=?,policy_json=?,enabled=?,updated_at=? WHERE id=?""",
                    (public_id, display_name, _json(cleaned), ai_routing, instruction, rate_count, rate_window,
                     intercept, cloud_exposed, imb_enabled, skills_json, _json(policy), enabled, now, int(router_id)),
                )
                saved_id = int(router_id)
                action = "model_router.update"
            else:
                from routing_rules import validate_policy
                policy = validate_policy(payload.get("policy",{}),cleaned)
                cursor = connection.execute(
                    """INSERT INTO model_routers
                       (user_id,public_id,display_name,bindings_json,ai_routing_enabled,
                        route_instruction,rate_limit_count,rate_limit_window_seconds,ai_intercept_mode,
                        cloud_exposed,imb_enabled,skills_json,policy_json,enabled,created_at,updated_at)
                       VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                    (int(owner_user_id), public_id, display_name, _json(cleaned), ai_routing,
                     instruction, rate_count, rate_window, intercept, cloud_exposed, imb_enabled,
                     skills_json, _json(policy), enabled, now, now),
                )
                saved_id = int(cursor.lastrowid)
                action = "model_router.create"
            self._audit_in_connection(
                connection, actor_user_id, action, "model_router", str(saved_id),
                {"owner_user_id": int(owner_user_id), "public_id": public_id,
                 "capabilities": sorted(cleaned), "ai_routing_enabled": bool(ai_routing)}, "",
            )
        if not managed:
            return {"id":saved_id}
        return next(item for item in self.list_model_routers(owner_user_id) if item["id"] == saved_id)

    def delete_model_router(self, actor_user_id: int, owner_user_id: int, router_id: int) -> None:
        with self.connect() as connection:
            cursor = connection.execute(
                "DELETE FROM model_routers WHERE id=? AND user_id=?",
                (int(router_id), int(owner_user_id)),
            )
            if not cursor.rowcount:
                raise KeyError("Router model not found for that user.")
            self._audit_in_connection(
                connection, actor_user_id, "model_router.delete", "model_router",
                str(router_id), {"owner_user_id": int(owner_user_id)}, "",
            )

    def local_services(self) -> List[Dict[str, Any]]:
        with self.connect() as connection:
            rows = connection.execute("SELECT * FROM local_services ORDER BY display_name").fetchall()
        result = []
        for row in rows:
            item = dict(row)
            item["config"] = _object(item.pop("config_json"), {})
            item["installed"] = bool(item["installed"])
            result.append(item)
        return result

    def local_service(self, slug: str) -> Dict[str, Any]:
        return next((item for item in self.local_services() if item["slug"] == slug), None) or (_ for _ in ()).throw(KeyError("Local service not found."))

    def update_local_service(self, slug: str, **fields: Any) -> Dict[str, Any]:
        allowed = {
            "base_url", "config_json", "installed", "desired_state", "pid",
            "last_status", "last_error",
        }
        updates = {key: value for key, value in fields.items() if key in allowed}
        if not updates:
            return self.local_service(slug)
        updates["updated_at"] = time.time()
        columns = ", ".join(f"{key}=?" for key in updates)
        values = list(updates.values()) + [str(slug)]
        with self.connect() as connection:
            connection.execute(f"UPDATE local_services SET {columns} WHERE slug=?", values)
        return self.local_service(slug)

    def internal_llm(self, include_secret: bool = False, resolve_profile: bool = True) -> Dict[str, Any]:
        with self.connect() as connection:
            row = connection.execute("SELECT * FROM internal_llm WHERE id=1").fetchone()
            selection = connection.execute("SELECT user_id,profile_id FROM internal_llm_profile WHERE id=1").fetchone()
        item = dict(row)
        encrypted = item.pop("secret_encrypted")
        item["has_secret"] = bool(encrypted)
        item["enabled"] = bool(item["enabled"])
        item["profile_id"] = selection["profile_id"] if selection else None
        if selection and resolve_profile:
            profile = self.resolve_model_profile_by_id(selection["user_id"], selection["profile_id"])
            if not profile:
                return dict(item, enabled=False, has_secret=False, secret="" if include_secret else None)
            item.update(base_url=(profile["account_config"].get("base_url") or profile["base_url"]),
                        model=profile["provider_model"], has_secret=bool(profile["provider_secret"]),
                        endpoint_kind="responses" if profile["capability"] == "responses" else "chat/completions")
            if include_secret:
                item["secret"] = profile["provider_secret"]
            return item
        if include_secret:
            item["secret"] = self.secret_box.decrypt(encrypted)
        return item

    def save_internal_llm(self, actor_user_id: int, payload: Dict[str, Any]) -> Dict[str, Any]:
        current = self.internal_llm(include_secret=True, resolve_profile=False)
        selected = payload.get("profile_id", current.get("profile_id"))
        if selected:
            profile = self.resolve_model_profile_by_id(actor_user_id, int(selected))
            if not profile or profile["capability"] not in {"chat", "responses"}:
                raise ValueError("Select an enabled Chat or Responses profile owned by your account.")
        base_url = str(payload.get("base_url", current["base_url"])).strip().rstrip("/")
        secret = str(payload.get("secret") or "") if "secret" in payload else (
            current["secret"] if base_url == current["base_url"] else ""
        )
        with self.connect() as connection:
            if selected:
                connection.execute("INSERT OR REPLACE INTO internal_llm_profile VALUES (1,?,?)",
                                   (int(actor_user_id),int(selected)))
            else:
                connection.execute("DELETE FROM internal_llm_profile WHERE id=1")
            connection.execute(
                """
                UPDATE internal_llm SET enabled=?, base_url=?, model=?, endpoint_kind=?,
                    secret_encrypted=?, system_prompt=?, updated_at=? WHERE id=1
                """,
                (
                    1 if bool(payload.get("enabled", current["enabled"])) else 0,
                    base_url,
                    str(payload.get("model", current["model"])).strip(),
                    str(payload.get("endpoint_kind", current["endpoint_kind"])).strip(),
                    self.secret_box.encrypt(current["secret"] if selected else secret),
                    str(payload.get("system_prompt", current["system_prompt"])),
                    time.time(),
                ),
            )
            self._audit_in_connection(
                connection, actor_user_id, "internal_llm.update", "internal_llm", "1",
                {"enabled": bool(payload.get("enabled", current["enabled"]))}, "",
            )
        return self.internal_llm(include_secret=False)
