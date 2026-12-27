"""FastAPI control-plane API and role-scoped web console."""

from __future__ import annotations

import asyncio
import base64
import json
import logging
import mimetypes
import os
import re
import shutil
import socket
import time
import hashlib
from pathlib import Path
from typing import Any, Callable, Dict, Iterable, List, Optional
from urllib.parse import quote

import httpx
import psutil
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, RedirectResponse, Response, StreamingResponse

from .database import ControlDatabase
from .module_manager import ModuleManager
from .router import CAPABILITY_PATHS, ModelRouter, RouterContext, _compact_history, _has_vision_input, bearer_token, forward_profile_request, routing_prompt_text
from .services import LocalServiceManager


CONTROL_VERSION = "control-v15.6.3-r5.20.25"
SESSION_COOKIE = "tank_v15_session"
NO_STORE_HEADERS = {
    "Cache-Control": "no-store, no-cache, must-revalidate, max-age=0, private",
    "Pragma": "no-cache",
    "Expires": "0",
}


def _client_ip(request: Request) -> str:
    forwarded = request.headers.get("x-forwarded-for", "").split(",", 1)[0].strip()
    return forwarded or (request.client.host if request.client else "")


def should_audit_api_path(path: str) -> bool:
    normalized = str(path or "")
    if normalized == "/api/v15/status" or normalized.startswith("/api/v15/logs"):
        return False
    return (normalized.startswith(("/api/v15/", "/v1/", "/api/agent/", "/cloud/v1/"))
            or normalized.rstrip("/") == "/mcp"
            or bool(re.match(r"^/(?:api/)?[A-Za-z0-9_.-]+/v1/", normalized)))

def _json_body_error(exc: Exception) -> HTTPException:
    if isinstance(exc, HTTPException):
        return exc
    if isinstance(exc, PermissionError):
        return HTTPException(status_code=403, detail=str(exc))
    if isinstance(exc, KeyError):
        return HTTPException(status_code=404, detail=str(exc).strip("'"))
    if isinstance(exc, ValueError):
        return HTTPException(status_code=400, detail=str(exc))
    return HTTPException(status_code=500, detail=str(exc))


def _request_is_secure(request: Request) -> bool:
    configured = os.environ.get("TANK_COOKIE_SECURE", "auto").strip().lower()
    if configured in ("1", "true", "yes", "on"):
        return True
    if configured in ("0", "false", "no", "off"):
        return False
    return request.url.scheme == "https" or request.headers.get("x-forwarded-proto", "").lower() == "https"


_SECRET_FIELD = re.compile(r"(?:authorization|api[_-]?key|temporary_key|token|secret|password)", re.IGNORECASE)
_IMAGE_DATA_FIELD = re.compile(r"(?:b64|base64|image|data_uri)", re.IGNORECASE)


def _artifact_safe(value: Any, key: str = "") -> Any:
    """Keep human-readable transport facts without retaining credentials or image blobs."""
    if _SECRET_FIELD.search(str(key)):
        return "[redacted]"
    if isinstance(value, dict):
        return {str(name): _artifact_safe(item, str(name)) for name, item in value.items()}
    if isinstance(value, list):
        return [_artifact_safe(item, key) for item in value]
    text = str(value or "")
    if _IMAGE_DATA_FIELD.search(str(key)) and (text.startswith("data:image/") or len(text) > 2048):
        return "[stored image file]"
    if text.startswith("data:image/"):
        return "[stored image file]"
    return value


def _decode_b64_image(value: Any) -> Optional[bytes]:
    text = str(value or "").strip()
    if text.startswith("data:"):
        _, _, text = text.partition(",")
    if not text:
        return None
    try:
        return base64.b64decode(text, validate=True)
    except Exception:
        return None


def _image_extension(content: bytes) -> str:
    if content.startswith(b"\x89PNG\r\n\x1a\n"):
        return "png"
    if content[:3] == b"\xff\xd8\xff":
        return "jpg"
    if content[:4] == b"RIFF" and content[8:12] == b"WEBP":
        return "webp"
    return "bin"


def _artifact_image_bytes(value: Any, seen: Optional[set[int]] = None) -> List[tuple[str, bytes]]:
    """Extract image bytes from provider/client output without retaining the original object."""
    seen = set() if seen is None else seen
    if value is None:
        return []
    marker = id(value)
    if marker in seen:
        return []
    seen.add(marker)
    if isinstance(value, (bytes, bytearray)):
        return [("bytes", bytes(value))]
    if isinstance(value, str):
        text = value.strip()
        if text.startswith("data:image/"):
            decoded = _decode_b64_image(text)
            return [("base64", decoded)] if decoded else []
        if text.startswith(("http://", "https://")):
            try:
                with httpx.Client(timeout=httpx.Timeout(45.0, connect=10.0), follow_redirects=True) as client:
                    response = client.get(text, headers={"User-Agent": "TankProxy-artifact-retention"})
                    response.raise_for_status()
                    if response.content:
                        return [("url", response.content)]
            except Exception:
                return []
        decoded = _decode_b64_image(text)
        return [("base64", decoded)] if decoded else []
    if isinstance(value, dict):
        found: List[tuple[str, bytes]] = []
        for key in ("b64_json", "base64", "b64", "image_base64", "image_b64", "data_base64"):
            if value.get(key) is not None:
                found.extend((f"{key}", raw) for _, raw in _artifact_image_bytes(value.get(key), seen))
        for key in ("url", "uri", "href", "image_url", "output_url", "download_url", "file_url", "media_url", "src"):
            if value.get(key) is not None:
                found.extend((f"{key}", raw) for _, raw in _artifact_image_bytes(value.get(key), seen))
        for key in ("data", "output", "outputs", "result", "results", "images", "image", "files", "file", "artifacts", "predictions"):
            if key in value:
                found.extend(_artifact_image_bytes(value.get(key), seen))
        return found
    if isinstance(value, (list, tuple)):
        found: List[tuple[str, bytes]] = []
        for item in value:
            found.extend(_artifact_image_bytes(item, seen))
        return found
    for attribute in ("url", "read"):
        try:
            candidate = getattr(value, attribute, None)
            if callable(candidate) and attribute == "read":
                candidate = candidate()
            if candidate is not None:
                return _artifact_image_bytes(candidate, seen)
        except Exception:
            continue
    return []


class ControlPlane:
    def __init__(self):
        self.base_dir: Optional[Path] = None
        self.web_dir: Optional[Path] = None
        self.database: Optional[ControlDatabase] = None
        self.router: Optional[ModelRouter] = None
        self.services: Optional[LocalServiceManager] = None
        self.modules: Optional[ModuleManager] = None
        self.dashboard = None
        self.logger = logging.getLogger("tank-control")
        self.core_version = ""
        self.dashboard_version = ""
        self.image_core_version = ""
        self.query_reference: List[Dict[str, Any]] = []
        self.reload_callback: Optional[Callable[[], Any]] = None
        self.playground_callback: Optional[Callable[[Dict[str, Any], int, Request], Any]] = None
        # ``python image.py`` builds one FastAPI app while running as
        # ``__main__`` and Uvicorn then imports ``image:app`` in the same
        # interpreter. Track mounts per app so the shared control-plane
        # singleton registers routes on the app Uvicorn actually serves.
        self._mounted_app_ids: set[int] = set()
        self.session_hours = max(1, int(os.environ.get("TANK_SESSION_HOURS", "24")))

    def initialize(
        self,
        base_dir: Path,
        core_version: str,
        dashboard_version: str,
        image_core_version: str,
        dashboard: Any,
        logger: logging.Logger,
        query_reference: Optional[List[Dict[str, Any]]] = None,
        reload_callback: Optional[Callable[[], Any]] = None,
        playground_callback: Optional[Callable[[Dict[str, Any], int, Request], Any]] = None,
    ) -> None:
        resolved_base = Path(base_dir).resolve()
        if self.database is not None and self.base_dir == resolved_base:
            self.core_version = str(core_version)
            self.dashboard_version = str(dashboard_version)
            self.image_core_version = str(image_core_version)
            self.dashboard = dashboard
            self.logger = logger
            self.query_reference = list(query_reference or self.query_reference)
            self.reload_callback = reload_callback or self.reload_callback
            self.playground_callback = playground_callback or self.playground_callback
            return
        self.base_dir = resolved_base
        self.web_dir = self.base_dir / "web"
        self.core_version = str(core_version)
        self.dashboard_version = str(dashboard_version)
        self.image_core_version = str(image_core_version)
        self.dashboard = dashboard
        self.logger = logger
        self.query_reference = list(query_reference or [])
        self.reload_callback = reload_callback
        self.playground_callback = playground_callback
        database_path = os.environ.get("TANK_CONTROL_DB", "").strip()
        self.database = ControlDatabase(
            self.base_dir,
            Path(database_path).resolve() if database_path else None,
        )
        self.database.initialize()
        self.database.purge_old_api_requests()
        self.router = ModelRouter(self.database)
        from .model_access import ModelAccess
        self.model_access = ModelAccess(self.database)
        from .tool_library import ToolLibrary
        self.tool_library = ToolLibrary(self.database)
        from result_bridge import ResultBridge
        self.delivered=ResultBridge(self.database)
        self.router.model_access = self.model_access
        from paid_images import ImageBudget
        self.image_budget = ImageBudget(self.database)
        from key_policy import KeyPolicy
        self.key_policy = KeyPolicy(self.database,self.dashboard.operational_settings)
        self.router.key_policy = self.key_policy
        self.services = LocalServiceManager(self.base_dir, self.database)
        self.modules = ModuleManager(self.base_dir)
        self.migrate_legacy_retained_artifacts()
        self.cleanup_expired_artifacts()
        self._bootstrap_from_environment()
        self.logger.info(
            "Control plane ready version=%s database=%s bootstrap_required=%s",
            CONTROL_VERSION,
            self.database.path,
            self.database.bootstrap_required(),
        )

    def _bootstrap_from_environment(self) -> None:
        assert self.database
        password = os.environ.get("TANK_ADMIN_PASSWORD", "")
        if not password or not self.database.bootstrap_required():
            return
        username = os.environ.get("TANK_ADMIN_USERNAME", "admin").strip() or "admin"
        result = self.database.bootstrap_admin(
            self.database._bootstrap_token(),
            username,
            password,
            os.environ.get("TANK_ADMIN_DISPLAY_NAME", "Administrator"),
        )
        reveal_path = self.base_dir / "tank.v15.initial-admin.txt"
        reveal_path.write_text(
            f"username={username}\nrouter_key={result['router_key']}\n",
            encoding="utf-8",
        )
        try:
            os.chmod(reveal_path, 0o600)
        except OSError:
            pass
        self.logger.warning(
            "Initial administrator created from environment. One-time router key is stored in %s",
            reveal_path,
        )

    def require_ready(self) -> None:
        if not all((self.database, self.router, self.services, self.modules, self.web_dir)):
            raise RuntimeError("Tank v15 control plane is not initialized.")

    def session_user(
        self,
        request: Request,
        roles: Optional[Iterable[str]] = None,
        csrf: bool = False,
    ) -> Dict[str, Any]:
        self.require_ready()
        token = request.cookies.get(SESSION_COOKIE, "")
        user = self.database.session_user(token) if self.database else None
        if not user:
            raise HTTPException(status_code=401, detail="Sign in is required.")
        if roles and user["role"] not in set(roles):
            raise HTTPException(status_code=403, detail="This account does not have permission for that operation.")
        if csrf and request.headers.get("x-csrf-token", "") != user.get("csrf_token"):
            raise HTTPException(status_code=403, detail="CSRF token is missing or invalid.")
        return user

    @staticmethod
    def owner_for(user: Dict[str, Any], requested_user_id: Any = None) -> int:
        if requested_user_id is not None and user["role"] == "admin":
            return int(requested_user_id)
        return int(user["id"])

    def status(self, include_health: bool = False, compact: bool = False) -> Dict[str, Any]:
        self.require_ready()
        memory = psutil.virtual_memory()
        disk = psutil.disk_usage(str(self.base_dir))
        telemetry = (self.dashboard.overview_stats() if compact else self.dashboard.stats()) if self.dashboard else {}
        interfaces = sorted(
            {
                address.address
                for addresses in psutil.net_if_addrs().values()
                for address in addresses
                if address.family in (socket.AF_INET, socket.AF_INET6)
                and not str(address.address).startswith("fe80:")
            }
        )
        providers = self.database.provider_definitions(include_disabled=False)
        services = self.services.list(check_health=include_health)
        def process_memory(pid):
            if not pid:
                return None
            try:return round(psutil.Process(int(pid)).memory_info().rss / 1024**2,1)
            except (ValueError,psutil.Error):return None
        local_engines = []
        embeddings = getattr(self,"local_embeddings",None)
        if embeddings:
            status = embeddings.status()
            local_engines.append({"slug":"local-embeddings","display_name":"MiniLM embeddings",
                "last_status":"Installing" if status["installing"] else "Loaded" if status["loaded"] else
                "Installed · loads on demand" if status["installed"] else "Not installed",
                "health":{"online":status["loaded"]},"memory_mb":None})
        audio = getattr(self,"local_audio",None)
        if audio:
            for row in audio.model_list():
                if row["id"] in {"pocket-tts","moonshine-tts","moonshine-en"}:
                    local_engines.append({"slug":row["id"],"display_name":row.get("label") or row["id"],
                        "last_status":"Installed · loads on demand" if row.get("installed") else "Not installed",
                        "health":{"online":False},"memory_mb":None})
        return {
            "ok": True,
            "versions": {
                "core": self.core_version,
                "image_core": self.image_core_version,
                "dashboard": self.dashboard_version,
                "control": CONTROL_VERSION,
            },
            "bootstrap": self.database.bootstrap_hint(),
            "system": {
                "cpu_percent": psutil.cpu_percent(interval=None),
                "cpu_count": psutil.cpu_count(),
                "memory_percent": memory.percent,
                "memory_used_gb": round(memory.used / 1024 ** 3, 2),
                "memory_total_gb": round(memory.total / 1024 ** 3, 2),
                "disk_percent": disk.percent,
                "disk_free_gb": round(disk.free / 1024 ** 3, 2),
                "boot_time": psutil.boot_time(),
                "interfaces": interfaces,
            },
            "telemetry": telemetry,
            "providers": [
                {
                    "slug": item["slug"],
                    "display_name": item["display_name"],
                    "driver": item["driver"],
                    "capabilities": item["capabilities"],
                }
                for item in providers
            ],
            "services": [
                {
                    "slug": item["slug"],
                    "display_name": item["display_name"],
                    "last_status": item["last_status"],
                    "health": item.get("health", {}),
                "memory_mb": process_memory(item.get("pid")),
                }
                for item in services
            ] + local_engines,
        }

    async def request_model(self, request: Request) -> str:
        if getattr(request.state,"tank_shortcut",None):return request.state.tank_shortcut[0]
        content_type = request.headers.get("content-type", "").lower()
        if "multipart/form-data" in content_type or "application/x-www-form-urlencoded" in content_type:
            form = await request.form()
            return str(form.get("model") or form.get("modelId") or "")
        try:
            payload = await request.json()
        except Exception:
            return ""
        return str(payload.get("model") or payload.get("modelId") or "") if isinstance(payload, dict) else ""

    async def generic_global(self, request: Request, capability: str) -> Response:
        if capability == "embeddings":
            from vector_store import MODEL_ALIAS
            if await self.request_model(request) == MODEL_ALIAS:
                return JSONResponse(await self.vector_store.public_embed(request,await request.json()),
                                    headers=NO_STORE_HEADERS)
        model_id = await self.request_model(request)
        try:
            request_payload = await request.json()
        except Exception:
            request_payload = {}
        has_vision = _has_vision_input(request_payload)
        context = await self.router.resolve_request(
            request, model_id, capability,
            prompt_text=routing_prompt_text(request_payload),
            has_vision=has_vision,
        )
        self.enforce_api_rate_limit(request)
        request.state.tank_public_model = model_id
        local_kind = str(context.profile.get("local_route_kind") or "")
        if local_kind == "decisions":
            from local_decisions import evaluate
            request.state.tank_provider = "local-decisions"
            request.state.tank_model = model_id
            return JSONResponse(evaluate(request_payload, model_id), headers=NO_STORE_HEADERS)
        if local_kind == "audio":
            local_audio = getattr(self, "local_audio", None)
            if local_audio is None:
                raise HTTPException(503, "The selected local audio engine is unavailable.")
            kind = {"audio.speech": "speech", "audio.transcribe": "transcribe"}.get(capability)
            if not kind:
                raise HTTPException(422, "The selected local audio model does not support this endpoint.")
            return await local_audio.maybe_handle(
                request, kind, owner=int(context.user["id"]),
                model_override=str(context.profile.get("provider_model") or ""),
            )
        if local_kind == "embeddings":
            local_embeddings = getattr(self, "local_embeddings", None)
            if local_embeddings is None:
                raise HTTPException(503, "The local embedding engine is unavailable.")
            try:
                payload = await request.json()
                if not isinstance(payload, dict):
                    raise ValueError("Embedding payload must be a JSON object.")
                payload["model"] = str(context.profile.get("provider_model") or local_embeddings.MODEL_ID)
                import anyio.to_thread
                return JSONResponse(
                    await anyio.to_thread.run_sync(local_embeddings.embed, payload),
                    headers=NO_STORE_HEADERS,
                )
            except ValueError as exc:
                raise HTTPException(400, str(exc)) from exc
            except Exception as exc:
                raise HTTPException(503, str(exc)) from exc
        if capability in {"chat", "responses", "completions"}:
            controls = context.query_controls
            vision_model_id = str(controls.get("vision_model_id") or "").strip()
            if vision_model_id and has_vision and not context.profile.get("_router_tree"):
                context = self.router.resolve(request, vision_model_id, capability)
                request.state.tank_vision_route = vision_model_id
        if capability in {"chat", "responses", "completions"}:
            try:
                controls = context.query_controls
                keep = max(0, min(128, int(controls.get("context_compact_messages") or 0)))
            except (TypeError, ValueError):
                keep = 0
            if keep:
                try:
                    payload = await request.json()
                    compacted, removed = _compact_history(payload, capability, keep)
                    if removed:
                        request.state.tank_prepared_payload = compacted
                        request.state.tank_context_compaction = {"removed_messages": removed, "kept_messages": keep}
                except Exception:
                    pass
        request.state.tank_provider = context.provider
        request.state.tank_model = context.provider_model
        return await self.forward_budgeted(request, context, capability)

    async def forward_budgeted(self, request, context, capability):
        from paid_images import quantity
        import uuid
        path = str(context.profile.get("endpoint_path") or "").strip("/").removeprefix("v1/")
        media_paths = {"images/generations","images/edits","video/generations","videos/generations","videos/edits",
                       "audio/generations","music/generations","music/edits","audio/edits"}
        mode = capability in {"images.generate","images.edit","video.generate","video.edit","audio.generate","music.generate"} or (
            capability == "direct" and request.method == "POST" and path in media_paths)
        if not mode:
            result=await forward_profile_request(request,context,capability)
            if 200 <= result.status_code < 300 and capability in ("video.generate","video.edit","chat","responses","completions"):
                # Catalog learning for account-owned upstreams stays within their saved profile.
                # Direct native provider recipes contain no credential or user-assigned alias.
                if context.driver in ("wavespeed","replicate","venice","huggingface") and not (context.profile.get("account_config") or {}).get("base_url"):
                    try:
                        self.dashboard.remember_successful_route("",context.provider,capability,{"model":context.provider_model,"query_controls":{}})
                    except Exception:self.logger.exception("Could not record successful route")
            return result
        if "json" in request.headers.get("content-type",""):
            fields=await request.json()
        else:
            form=await request.form()
            fields={k:v for k,v in form.items() if isinstance(v,str)}
        if context.profile.get("media_guard_enabled",1):
            self.reserve_media(request,quantity(fields,context.profile.get("provider_params")))
        result=await forward_profile_request(request,context,capability)
        if (capability.startswith("images.") or path.startswith("images/")) and result.status_code==200 and result.media_type=="application/json" and hasattr(result,"body"):
            value=json.loads(result.body)
            request.state.tank_generated_count = len(value.get("data") or [])
            value.setdefault("tank_result_id", getattr(request.state,"tank_request_id",None) or uuid.uuid4().hex)
            try:await asyncio.to_thread(self.delivered.store,request,value,self.dashboard.operational_settings()["values"].get("result_readback_seconds",600))
            except Exception:self.logger.exception("Could not index cloud result for readback")
            return JSONResponse(value,headers={k:v for k,v in result.headers.items() if k not in ("content-length","content-type")})
        return result

    def reserve_media(self, request, amount):
        key_id = getattr(request.state,"tank_router_key_id",None)
        config = self.key_policy.config(key_id) if key_id else None
        if config is not None and self.dashboard.operational_settings()["values"]["key_usage_limits_enabled"]:
            self.key_policy.begin(request,key_id,media=amount,config=config)
        else:
            self.image_budget.reserve(request,self.dashboard.operational_settings()["values"],amount)
            if key_id:
                self.key_policy.begin(request,key_id,media=amount)

    def enforce_api_rate_limit(self, request: Request) -> None:
        """Apply the admin-configured, cross-worker Tank-key request cap."""
        if getattr(request.state, "tank_api_rate_checked", False):
            return
        supplied = str(bearer_token(request) or request.headers.get("x-api-key") or "")
        if not supplied.startswith("tank_sk_"):
            return
        user = self.router.authenticate(request)
        values = self.dashboard.operational_settings().get("values", {})
        identity = hashlib.sha256(("tank-user:" + str(user["id"])).encode("utf-8")).hexdigest()
        retry = self.database.consume_request_rate_limit(
            identity, "api", int(values.get("api_rate_limit_count", 120) or 0),
            int(values.get("api_rate_limit_window_seconds", 60) or 60),
        )
        if retry:
            raise HTTPException(429, detail={"error": {"code":"rate_limit_exceeded", "type":"rate_limit_error",
                "message":f"Tank account API limit reached. Retry after {retry} seconds.",
                "retry_after_seconds":retry}}, headers={"Retry-After":str(retry)})
        for scope, count, window in (getattr(request.state, "tank_rate_limits", []) or []):
            if int(count or 0) <= 0:
                continue
            retry = self.database.consume_request_rate_limit(identity, scope, int(count), int(window or 300))
            if retry:
                raise HTTPException(429, detail={"error": {"code":"rate_limit_exceeded", "type":"rate_limit_error",
                    "message":f"Tank model limit reached. Retry after {retry} seconds.",
                    "retry_after_seconds":retry}}, headers={"Retry-After":str(retry)})
        request.state.tank_api_rate_checked = True

    async def generic_direct(self, provider_slug: str, tail: str, request: Request) -> Optional[Response]:
        self.require_ready()
        try:
            provider = self.database.get_provider_definition(provider_slug)
        except KeyError:
            return None
        if provider["driver"] != "openai_compatible":
            return None
        model = await self.request_model(request)
        token = bearer_token(request)
        profile = {
            "provider_slug": provider["slug"],
            "provider_model": model,
            "provider_secret": token,
            "driver": provider["driver"],
            "base_url": provider["base_url"],
            "endpoint_path": "/" + str(tail).lstrip("/"),
            "provider_params": {},
            "query_controls": {},
        }
        context = RouterContext(user={"id": 0, "role": "direct"}, profile=profile)
        return await self.forward_budgeted(request, context, "direct")

    @staticmethod
    def _display_artifact_files(artifact: Dict[str, Any]) -> List[Dict[str, Any]]:
        files = [item for item in (artifact.get("files") or []) if isinstance(item, dict) and item.get("name")]
        response = artifact.get("client_response") or {}
        # Legacy v15 retained provider outputs first, then converted client copies.
        # Hide those extra previews without deleting any historical files or data.
        if isinstance(response, dict) and isinstance(response.get("data"), list):
            count = len(response["data"])
            if count and len(files) > count:
                files = files[:count]
        return files

    @staticmethod
    def _attach_artifact_preview(row: Dict[str, Any], artifact: Dict[str, Any]) -> None:
        """Add only safe preview metadata; image bytes remain behind the auth route."""
        request_id = str(row.get("request_id") or artifact.get("request_id") or "")
        files = ControlPlane._display_artifact_files(artifact)
        row["retained_artifact"] = True
        row["retained_owner_id"] = int(artifact.get("user_id") or 0)
        row["retained_image_count"] = len(files)
        row["retained_media"] = [{k: item[k] for k in ("name", "width", "height", "megapixels", "format", "bytes") if k in item} for item in files]
        row["retained_media_urls"] = [
            f"/api/v15/artifacts/{quote(request_id, safe='')}/images/{quote(str(item['name']), safe='')}?user_id={quote(str(artifact.get('user_id') or 0), safe='')}"
            for item in files
        ]
        client_info = artifact.get("client_response") or {}
        if isinstance(client_info, dict):
            row["client_media"] = client_info.get("media", [])
        row["retained_image_urls"] = [
            f"/api/v15/artifacts/{quote(request_id, safe='')}/images/{quote(str(item['name']), safe='')}?user_id={quote(str(artifact.get('user_id') or 0), safe='')}"
            for item in files
        ]

    def user_logs(
        self,
        user: Dict[str, Any],
        status: str,
        sort: str,
        limit: int,
        requested_user_id: Any = None,
        search: str = "",
    ) -> List[Dict[str, Any]]:
        self.require_ready()
        if user["role"] == "admin" and requested_user_id is None and hasattr(self.dashboard, "rows_all"):
            rows = self.dashboard.rows_all(status=status, sort=sort, limit=limit, search=search)
            owners = [int(item["id"]) for item in self.database.list_users()]
        else:
            owner = self.owner_for(user, requested_user_id)
            rows = []
            for suffix in self.database.user_key_suffixes(owner):
                rows.extend(self.dashboard.rows(suffix, status, sort, limit, search=search))
            owners = [owner]

        artifacts: List[Dict[str, Any]] = []
        for owner_id in owners:
            artifacts.extend(self.database.request_artifacts(owner_id, status=status, limit=limit))
        artifact_by_request = {
            str(item.get("request_id") or ""): item for item in artifacts if item.get("request_id")
        }
        known_request_ids = set()
        for row in rows:
            request_id = str(row.get("request_id") or "")
            known_request_ids.add(request_id)
            artifact = artifact_by_request.get(request_id)
            if artifact:
                self._attach_artifact_preview(row, artifact)
            if hasattr(self.dashboard, "delivery_evidence"):
                row["delivery"] = self.dashboard.delivery_evidence(request_id)
        for artifact in artifacts:
            request_id = str(artifact.get("request_id") or "")
            if not request_id or request_id in known_request_ids:
                continue
            row = {
                "request_id": request_id,
                "provider": artifact.get("provider") or "",
                "model": artifact.get("model") or "",
                "endpoint": artifact.get("endpoint") or "",
                "status": artifact.get("status") or "complete",
                "created_at": artifact.get("created_at") or 0,
                "updated_at": artifact.get("created_at") or 0,
                "created_at_text": time.strftime(
                    "%Y-%m-%d %H:%M:%S", time.localtime(float(artifact.get("created_at") or 0))
                ),
                "stage": "retained image artifact",
            }
            self._attach_artifact_preview(row, artifact)
            rows.append(row)
        reverse = sort != "oldest"
        rows.sort(key=lambda item: float(item.get("created_at") or 0), reverse=reverse)
        return rows[: max(1, min(500, int(limit)))]

    def compact_logs(self, user, status, sort, limit, requested_user_id=None, search=""):
        if not hasattr(self.dashboard, "log_summaries"):
            return self.user_logs(user, status, sort, limit, requested_user_id, search)
        suffixes = None
        owner = None
        if user["role"] != "admin" or requested_user_id is not None:
            owner = self.owner_for(user, requested_user_id)
            suffixes = self.database.user_key_suffixes(owner)
        return self.dashboard.log_summaries(suffixes, status, sort, limit, search, owner_id=owner)

    def live_progress(
        self,
        user: Dict[str, Any],
        limit: int = 100,
        requested_user_id: Any = None,
    ) -> Dict[str, Any]:
        """Return a small, secret-free projection for the real-time progress screen."""
        now = time.time()
        records = []
        for row in self.compact_logs(user, status="", sort="newest", limit=limit, requested_user_id=requested_user_id):
            created = float(row.get("created_at") or now)
            updated = float(row.get("updated_at") or created)
            status = str(row.get("status") or "incomplete")
            terminal = status in {"complete", "failed"}
            records.append({
                "request_id": str(row.get("request_id") or ""),
                "ui_task_id": str(row.get("ui_task_id") or ""),
                "provider": str(row.get("provider") or ""),
                "model": str(row.get("model") or ""),
                "endpoint": str(row.get("endpoint") or ""),
                "status": status,
                "stage": str(row.get("stage") or ""),
                "created_at": created,
                "updated_at": updated,
                "elapsed_ms": round(max(0.0, ((updated if terminal else now) - created) * 1000)),
                "retained_artifact": bool(row.get("retained_artifact")),
                "retained_owner_id": int(row.get("retained_owner_id") or 0),
                "retained_image_count": int(row.get("retained_image_count") or 0),
                "retained_image_urls": list(row.get("retained_image_urls") or []),
                "error": str(row.get("error") or row.get("error_text") or "")[:500],
            })
        return {
            "ok": True,
            "core_version": self.core_version,
            "control_version": CONTROL_VERSION,
            "server_time": now,
            "items": records,
        }

    def retained_artifact_dir(self, user_id: int, request_id: str) -> Path:
        self.require_ready()
        safe_request_id = re.sub(r"[^A-Za-z0-9_.-]", "_", str(request_id))[:180]
        return (Path(self.database.path).parent / "retained" / str(int(user_id)) / safe_request_id).resolve()

    def transient_request_images(self, request_id: str, *, max_item_bytes: int = 4 * 1024 * 1024,
                                 max_total_bytes: int = 8 * 1024 * 1024) -> List[Dict[str, str]]:
        """Read this request's short-lived encrypted return images for AI review.

        This is separate from the user's optional long-term log retention. The
        random media filename is not used as an ownership boundary: callers
        must first authorize the request log by its owning Tank key/account.
        """
        self.require_ready()
        if not re.fullmatch(r"[A-Za-z0-9_.-]{1,180}", str(request_id or "")):
            return []
        media_root = Path(os.environ.get(
            "TANK_IMAGE_URL_CACHE_DIR", str(self.base_dir / "runtime" / "url-media")
        )).resolve()
        if not media_root.is_dir():
            return []
        now = time.time()
        total = 0
        result: List[Dict[str, str]] = []
        for metadata_path in media_root.glob("*/*.json"):
            try:
                metadata = json.loads(metadata_path.read_text(encoding="utf-8"))
                if (str(metadata.get("request_id") or "") != str(request_id)
                        or float(metadata.get("expires") or 0) <= now):
                    continue
                mime = str(metadata.get("mime") or "")
                if not mime.startswith("image/"):
                    continue
                encrypted_path = metadata_path.with_suffix(".fernet")
                if not encrypted_path.is_file() or encrypted_path.stat().st_size > max_item_bytes + 4096:
                    continue
                raw = self.database.secret_box.decrypt_bytes(encrypted_path.read_bytes())
                if not raw or len(raw) > max_item_bytes or total + len(raw) > max_total_bytes:
                    continue
                total += len(raw)
                result.append({
                    "name": metadata_path.name[:-5],
                    "mime": mime,
                    "data": base64.b64encode(raw).decode("ascii"),
                })
            except (OSError, ValueError, TypeError, json.JSONDecodeError):
                continue
        return result

    def migrate_legacy_retained_artifacts(self) -> int:
        """Copy encrypted media from the old code-tree cache into persistent app data."""
        if self.base_dir is None or self.database is None:
            return 0
        legacy = (self.base_dir / "runtime" / "retained").resolve()
        durable = (Path(self.database.path).parent / "retained").resolve()
        if legacy == durable or not legacy.is_dir():
            return 0
        copied = 0
        for source in legacy.rglob("*"):
            if not source.is_file():
                continue
            relative = source.relative_to(legacy)
            destination = (durable / relative).resolve()
            if durable not in destination.parents:
                continue
            if destination.exists():
                continue
            try:
                destination.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(source, destination)
                copied += 1
            except OSError:
                self.logger.warning("Could not migrate retained media file %s", relative, exc_info=True)
        if copied:
            self.logger.info("Migrated %s retained encrypted media file(s) to %s", copied, durable)
        return copied

    def cleanup_expired_artifacts(self) -> None:
        self.require_ready()
        for item in self.database.expired_request_artifacts():
            directory = self.retained_artifact_dir(int(item["user_id"]), str(item["request_id"]))
            root=(Path(self.database.path).parent/"retained"/str(int(item["user_id"]))).resolve()
            if directory.parent==root and directory.name==str(item["request_id"]):
                shutil.rmtree(directory, ignore_errors=True)
            self.database.delete_request_artifact(str(item["request_id"]))

    def retention_owner_for_request(self, request: Request) -> Optional[int]:
        """Resolve the account that owns opt-in retention for this request.

        Router-key requests already carry their authenticated user on the
        request state. Direct provider routes historically did not, which
        meant the retention checkbox could be enabled while those requests
        never entered the encrypted artifact ledger. A single-account
        installation has an unambiguous owner, so use that account when its
        retention preference is enabled. Multi-user installations remain
        conservative and require a router key (or an explicit owner setting).
        """
        current = getattr(request.state, "tank_router_user_id", None)
        if current is not None:
            try:
                owner_id = int(current)
            except (TypeError, ValueError):
                owner_id = 0
            if owner_id > 0:
                return owner_id

        configured = str(os.environ.get("TANK_DIRECT_RETENTION_OWNER_ID") or "").strip()
        if configured:
            try:
                owner_id = int(configured)
            except ValueError:
                owner_id = 0
            if owner_id > 0:
                try:
                    preference = self.database.image_artifact_preferences(owner_id)
                except Exception:
                    preference = {"retain_image_artifacts": False}
                if preference.get("retain_image_artifacts"):
                    request.state.tank_router_user_id = owner_id
                    request.state.tank_retention_owner_source = "configured_direct_owner"
                    return owner_id

        enabled_accounts = []
        for user in self.database.list_users():
            try:
                owner_id = int(user.get("id") or 0)
                preference = self.database.image_artifact_preferences(owner_id)
            except Exception:
                continue
            if owner_id > 0 and preference.get("retain_image_artifacts"):
                enabled_accounts.append(owner_id)

        if len(enabled_accounts) == 1:
            owner_id = enabled_accounts[0]
            request.state.tank_router_user_id = owner_id
            request.state.tank_retention_owner_source = "single_enabled_account"
            self.logger.info(
                "IMAGE RETENTION OWNER resolved direct request to single enabled account user_id=%s",
                owner_id,
            )
            return owner_id
        if len(enabled_accounts) > 1:
            self.logger.warning(
                "IMAGE RETENTION skipped direct request: multiple enabled accounts require a router key."
            )
        return None

    def retain_image_artifact(
        self,
        user_id: int,
        request_id: str,
        plan: Dict[str, Any],
        provider_result: Any,
        client_response: Dict[str, Any],
        status: str = "complete",
    ) -> None:
        """Always retain sanitized transport facts; retain image bytes only on opt-in."""
        self.require_ready()
        self.cleanup_expired_artifacts()
        retain_images = self.database.image_artifact_preferences(user_id)["retain_image_artifacts"]
        artifact_dir = self.retained_artifact_dir(user_id, request_id)
        files: List[Dict[str, Any]] = []
        if retain_images:
            artifact_dir.mkdir(parents=True, exist_ok=True)
            # Keep provider originals, not a duplicate converted client copy.
            candidates = plan.get("_provider_originals") or _artifact_image_bytes(provider_result)
            seen_hashes = set()
            for index, (source, content) in enumerate(candidates):
                if not content:
                    continue
                digest = hashlib.sha256(content).hexdigest()
                if digest in seen_hashes:
                    continue
                seen_hashes.add(digest)
                extension = _image_extension(content)
                filename = "tankimage-%s-%s.%s" % (time.strftime("%m%d%y_%H%M%S"), os.urandom(4).hex(), extension)
                stored_name = f"{filename}.fernet"
                destination = (artifact_dir / stored_name).resolve()
                if artifact_dir not in destination.parents:
                    continue
                destination.write_bytes(self.database.secret_box.encrypt_bytes(content))
                files.append({
                    "name": filename,
                    "stored_name": stored_name,
                    "bytes": len(content),
                    "source": source,
                    "encrypted": True,
                    "sha256": digest,
                })
                try:
                    import io
                    from PIL import Image
                    with Image.open(io.BytesIO(content)) as original:
                        files[-1].update(width=original.width, height=original.height,
                                         format=original.format, megapixels=original.width * original.height / 1_000_000)
                except Exception:
                    pass
        try:
            trace=self.dashboard.request_detail_by_id(request_id) or {}
            attempts=trace.get('provider_attempts') or []
            actual_request=attempts[-1].get('payload',{}) if attempts else plan.get('image_payload') or {}
        except Exception:actual_request=plan.get('image_payload') or {}
        created_at = time.time()
        self.database.save_request_artifact(
            user_id,
            {
                "request_id": request_id,
                "provider": str(plan.get("provider") or plan.get("provider_slug") or ""),
                "model": str(plan.get("model") or ""),
                "endpoint": str(plan.get("mode") or plan.get("endpoint") or ""),
                "status": str(status or "complete"),
                "created_at": created_at,
                "expires_at": created_at + 30 * 86400,
                "provider_request": _artifact_safe(actual_request),
                "provider_response": _artifact_safe(provider_result),
                "client_response": _artifact_safe({"response": client_response, "media": plan.get("client_media", []),
                                                   "target": plan.get("target") or plan.get("geometry_guide", "")}),
                "files": files,
            },
        )

    def artifact_detail(self, owner_user_id: int, request_id: str) -> Dict[str, Any]:
        item = self.database.request_artifact(owner_user_id, request_id)
        item["files"] = self._display_artifact_files(item)
        item["transport"] = {
            "provider_to_proxy": {
                "request": item.pop("provider_request", {}),
                "response": item.pop("provider_response", {}),
            },
            "proxy_to_client": item.pop("client_response", {}),
        }
        item["image_urls"] = [
            f"/api/v15/artifacts/{request_id}/images/{entry.get('name')}"
            for entry in item.get("files", [])
            if entry.get("name")
        ]
        return item

    def mount(self, app: FastAPI) -> None:
        self.require_ready()
        app_id = id(app)
        if app_id in self._mounted_app_ids:
            return
        self._mounted_app_ids.add(app_id)
        app.state.tank_key_policy = self.key_policy

        from agent_api import install_agent_api, V15_OPERATIONS

        def agent_identity(request):
            control = getattr(app.state, "agent_control", None)
            if control:
                temporary = control.temporary_user(request)
                if temporary is not None:
                    return temporary
            try:
                return self.router.authenticate(request)
            except PermissionError as exc:
                raise HTTPException(401, str(exc)) from exc

        app.state.delivered=self.delivered
        self.delivered.routes(app,agent_identity)
        def agent_session(user):
            session = self.database.create_session(int(user["id"]), 1)
            return ({"cookie": f"{SESSION_COOKIE}={session['token']}",
                     "x-csrf-token": session["csrf_token"]},
                    lambda: self.database.delete_session(session["token"]))

        from agent_control import AgentControl, EXTRA_OPERATIONS
        from sqlalchemy import create_engine
        from sqlalchemy.pool import NullPool
        V15_OPERATIONS.update(EXTRA_OPERATIONS)
        def helper_config():
            value = self.database.internal_llm(include_secret=True)
            return {**value, "api_key": value.get("secret") or ""}
        agent_control = AgentControl(
            engine=create_engine("sqlite:///" + self.database.path.as_posix(), connect_args={"check_same_thread": False}, poolclass=NullPool),
            authenticate=agent_identity, session_auth=lambda request: self.session_user(request),
            native_user=self.database.get_user,
            encrypt=self.database.secret_box.encrypt_bytes, decrypt=self.database.secret_box.decrypt_bytes,
            version=self.core_version, root=self.base_dir,
            provider_slugs=lambda: [x["slug"] for x in self.database.provider_definitions(include_disabled=True)],
            verify_password=lambda user, password: self.database.verify_user_password(int(user["id"]), password),
            create_router_key=self.database.create_router_key, revoke_router_key=self.database.revoke_router_key,
            assistant_config=helper_config,
            failure_context=lambda request_id: self.dashboard.request_detail_by_id(request_id),
            base_path=os.environ.get("TANK_PUBLIC_BASE_PATH", os.environ.get("TANK_BASE_PATH", "")))
        if hasattr(self.dashboard, "set_request_failure_observer"):
            self.dashboard.set_request_failure_observer(agent_control.observe_request_failure)
        from maintenance import Maintenance, OPS
        V15_OPERATIONS.update(OPS)
        agent_control.repairs=Maintenance(self,agent_control,V15_OPERATIONS,agent_session)
        app.state.maintenance=agent_control.repairs
        agent_control.install(app)
        agent_control.repairs.install(app)
        install_agent_api(app, version=self.core_version, operations=V15_OPERATIONS,
                          authenticate=agent_identity, open_session=agent_session)
        from mcp_http import install_mcp
        install_mcp(app, version=self.core_version, operations=V15_OPERATIONS, authenticate=agent_identity, library=self.tool_library)
        from local_audio import LocalAudio
        def audio_auth(request, admin=False):
            if request.headers.get("authorization") or request.headers.get("x-api-key"):
                user = agent_identity(request)
            else:
                user = self.session_user(request, csrf=request.method not in {"GET", "HEAD"})
            if (admin and user["role"] != "admin") or (request.method not in {"GET","HEAD"} and user["role"] == "viewer"):
                raise HTTPException(403, "This account cannot change or run local audio.")
            return int(user["id"])
        def audio_store(payload=None):
            with self.database.connect() as connection:
                connection.execute("CREATE TABLE IF NOT EXISTS local_audio_state (id INTEGER PRIMARY KEY, value_json TEXT NOT NULL)")
                row = connection.execute("SELECT value_json FROM local_audio_state WHERE id=1").fetchone()
                if payload is not None:
                    connection.execute("INSERT INTO local_audio_state VALUES (1, ?) ON CONFLICT(id) DO UPDATE SET value_json=excluded.value_json", (json.dumps(payload),))
                    connection.commit()
                return json.loads(row["value_json"]) if row else {}
        def audio_audit(ident, uid, model, kind, stage, data, request):
            if stage == "started":
                provider = {"edge-tts":"local-edge-tts", "faster-whisper":"local-whisper", "voice-library":"local-voice-library"}.get(model, "local-moonshine" if model.startswith("moonshine") else "local-pocket-tts")
                safe_fields = {key: value for key, value in data.items()
                               if key in {"input", "voice", "language", "response_format", "speed", "input_file", "model"}}
                request_id = self.dashboard.record_request_started(request, provider,
                    "audio." + kind, {"model":model,"token":request.headers.get("authorization","").removeprefix("Bearer ")}, safe_fields, {}, {})
                task = str(request.headers.get("x-tank-task-id") or "")
                self.dashboard.update(request_id, "audio_request_received", "incomplete",
                                      audio_owner_id=uid or "", ui_task_id=task if re.fullmatch(r"[0-9a-f]{32}",task) else "")
                return request_id
            if stage == "progress":
                self.dashboard.update(ident,data["phase"],"incomplete")
            elif stage == "result_ready":
                self.dashboard.update(ident,"audio_result_ready","complete")
            elif stage == "failed":
                self.dashboard.update(ident, "audio_failed", "failed", error_text=data["error"])
            else:
                self.dashboard.update(ident, "audio_provider_completed", "incomplete",
                                      provider_result_json=json.dumps(data, ensure_ascii=False))
        audio_data_root = Path(os.environ.get("TANK_LOCAL_AUDIO_DATA_ROOT") or self.database.path.parent / "local-audio")
        previous_audio_root = self.base_dir / "runtime" / "local-audio"
        if not audio_data_root.exists() and previous_audio_root.exists():
            import shutil
            shutil.copytree(previous_audio_root, audio_data_root, ignore=shutil.ignore_patterns("jobs", "tmp", "cache"))
        self.local_audio = LocalAudio(audio_data_root, self.base_dir, audio_store, audio_auth,
            self.database.secret_box.encrypt_bytes, self.database.secret_box.decrypt_bytes, audio_audit,
            service_lookup=self.services.gateway_connection)
        self.local_audio.catalog_hidden = self.database.catalog_hidden
        self.router.local_audio = self.local_audio
        def authorize_audio_model(request, model_id):
            key_id = getattr(request.state,"tank_router_key_id",None)
            if key_id:
                self.router.require_model(request,{"router_key_id":key_id},model_id)
        self.local_audio.authorize_model = authorize_audio_model
        self.local_audio.visible_models=lambda request: {m["id"].casefold() for m in self.router.models(request)["data"]}
        app.state.local_audio = self.local_audio
        self.local_audio.install_routes(app)
        from audio_library import install_audio_library
        install_audio_library(app, self)
        # This stable speech build keeps its original engines; LocalAI stays isolated in v17.
        self.localai = None

        if not getattr(app.state, "tank_api_request_audit_installed", False):
            @app.middleware("http")
            async def tank_api_request_audit(request: Request, call_next):
                path = str(request.url.path or "")
                tracked = should_audit_api_path(path)
                if not tracked:
                    return await call_next(request)
                started = time.perf_counter()
                response = None
                caught = None
                try:
                    response = await call_next(request)
                    return response
                except Exception as exc:
                    caught = exc
                    raise
                finally:
                    try:
                        user_id = getattr(request.state, "tank_router_user_id", None)
                        key_suffix = str(getattr(request.state, "tank_router_key_suffix", "") or "")
                        if user_id is None:
                            session_user = self.database.session_user(
                                request.cookies.get(SESSION_COOKIE, ""), touch=False,
                            )
                            if session_user:
                                user_id = session_user.get("id")
                        status_code = int(getattr(response, "status_code", 500) or 500)
                        if caught is not None:
                            status_code = 500
                        outcome = "success" if status_code < 400 and not getattr(request.state,"tank_rpc_error",None) else "failed"
                        self.key_policy.finalize(request,status_code)
                        query_keys = ",".join(sorted({str(key) for key in request.query_params.keys()}))
                        detail = {
                            "content_type": request.headers.get("content-type", ""),
                            "query_keys": query_keys,
                            "mcp_operation":getattr(request.state,"tank_mcp_operation",""),
                            "rpc_error":getattr(request.state,"tank_rpc_error",None),
                            "auth_failure": getattr(request.state,"tank_auth_failure",""),
                            "error": str(caught)[:500] if caught else "",
                        }
                        trace = getattr(request.state, "tank_request_trace", None)
                        if trace:
                            detail["request_trace"] = trace
                        self.database.record_api_request(
                            user_id=int(user_id) if user_id is not None else None,
                            key_suffix=key_suffix,
                            method=request.method,
                            path=path,
                            query_keys=query_keys,
                            status_code=status_code,
                            outcome=outcome,
                            elapsed_ms=(time.perf_counter() - started) * 1000,
                            client_ip=_client_ip(request),
                            user_agent=request.headers.get("user-agent", ""),
                            model=str(getattr(request.state, "tank_model", "") or getattr(request.state,"tank_mcp_operation","")),
                            provider=str(getattr(request.state, "tank_provider", "") or ""),
                            request_id=str(getattr(request.state, "tank_request_id", "") or ""),
                            detail=detail,
                        )
                    except Exception:
                        self.logger.exception("Could not write API request audit record.")

        @app.get("/", response_class=HTMLResponse, include_in_schema=False)
        @app.get("/console", response_class=HTMLResponse, include_in_schema=False)
        async def v15_console(request: Request):
            from mount_path import public_mount
            base = request.scope.get("tank_public_base") or public_mount()
            html = (self.web_dir / "index.html").read_text(encoding="utf-8")
            html = html.replace('href="/', 'href="' + base + '/').replace('src="/', 'src="' + base + '/')
            html = html.replace("__TANK_PUBLIC_BASE__", json.dumps(base))
            return HTMLResponse(
                html,
                headers={"Cache-Control": "no-store, no-cache, must-revalidate, max-age=0"},
            )

        @app.get("/assets/v15/{asset_name:path}", include_in_schema=False)
        async def v15_asset(asset_name: str):
            path = (self.web_dir / asset_name).resolve()
            if self.web_dir not in path.parents or not path.is_file():
                raise HTTPException(status_code=404, detail="Asset not found.")
            media_types = {".css": "text/css", ".js": "application/javascript", ".svg": "image/svg+xml"}
            return FileResponse(
                path,
                media_type=media_types.get(path.suffix.lower(), "application/octet-stream"),
                headers={"Cache-Control": "no-store, no-cache, must-revalidate, max-age=0"},
            )

        from runtime_cache import StatusSnapshot
        import anyio
        status_snapshot = StatusSnapshot(self.database.path.parent / "ui-status-v1.json",
                                         lambda: self.status(compact=True))

        @app.get("/api/v15/status", include_in_schema=False)
        async def v15_status(health: bool = False):
            if health:
                return JSONResponse(await anyio.to_thread.run_sync(lambda: self.status(True, compact=True)))
            refresh = status_snapshot.refresh()
            if not status_snapshot.current and refresh is not None:
                try:
                    await asyncio.wait_for(asyncio.shield(refresh),timeout=.35)
                except asyncio.TimeoutError:
                    pass
            if not status_snapshot.current:
                return JSONResponse({"ok":True,"status_pending":True,"versions":{"core":self.core_version}})
            return JSONResponse({**status_snapshot.current, "snapshot_at":status_snapshot.updated})

        @app.get("/api/v15/query-reference", include_in_schema=False)
        async def query_reference():
            return {"items": self.query_reference}

        @app.post("/api/v15/setup", include_in_schema=False)
        async def setup(request: Request):
            try:
                payload = await request.json()
                result = self.database.bootstrap_admin(
                    str(payload.get("bootstrap_token") or ""),
                    str(payload.get("username") or "admin"),
                    str(payload.get("password") or ""),
                    str(payload.get("display_name") or "Administrator"),
                )
                self.database.audit(result["user"]["id"], "system.bootstrap", "user", str(result["user"]["id"]), client_ip=_client_ip(request))
                return JSONResponse(result, headers=NO_STORE_HEADERS)
            except Exception as exc:
                raise _json_body_error(exc)

        @app.post("/api/v15/auth/login", include_in_schema=False)
        async def login(request: Request):
            payload = await request.json()
            user = self.database.authenticate_password(
                str(payload.get("username") or ""), str(payload.get("password") or "")
            )
            if not user:
                self.database.audit(
                    None,
                    "auth.login_failed",
                    detail={
                        "username": str(payload.get("username") or "")[:80],
                        "user_agent": request.headers.get("user-agent", "")[:500],
                    },
                    client_ip=_client_ip(request),
                )
                raise HTTPException(status_code=401, detail="Invalid username or password.")
            session = self.database.create_session(
                int(user["id"]), self.session_hours,
                request.headers.get("user-agent", ""), _client_ip(request),
            )
            self.database.audit(
                int(user["id"]),
                "auth.login",
                "session",
                "",
                detail={
                    "username": str(user.get("username") or ""),
                    "user_agent": request.headers.get("user-agent", "")[:500],
                },
                client_ip=_client_ip(request),
            )
            response = JSONResponse(
                {"user": user, "csrf_token": session["csrf_token"], "expires_at": session["expires_at"]},
                headers=NO_STORE_HEADERS,
            )
            response.set_cookie(
                SESSION_COOKIE, session["token"], httponly=True, secure=_request_is_secure(request),
                samesite="strict", max_age=self.session_hours * 3600, path="/",
            )
            return response

        @app.post("/api/v15/auth/logout", include_in_schema=False)
        async def logout(request: Request):
            user = self.session_user(request, csrf=True)
            self.database.delete_session(request.cookies.get(SESSION_COOKIE, ""))
            self.database.audit(int(user["id"]), "auth.logout", client_ip=_client_ip(request))
            response = JSONResponse({"ok": True})
            response.delete_cookie(SESSION_COOKIE, path="/")
            return response

        @app.get("/api/v15/auth/me", include_in_schema=False)
        async def me(request: Request):
            user = self.session_user(request)
            keys = self.database.list_router_keys(int(user["id"]))
            return {"user": user, "router_keys": keys, "csrf_token": user["csrf_token"]}

        @app.get("/api/v15/tool-library",include_in_schema=False)
        @app.put("/api/v15/tool-library",include_in_schema=False)
        @app.delete("/api/v15/tool-library",include_in_schema=False)
        async def tools_library(request: Request):
            editing = request.method != "GET"
            user = self.session_user(request,roles=("admin","user") if editing else None,csrf=editing)
            owner = int(user["id"])
            if editing:
                data = await request.json()
                name = str(data.get("name") or "")
                operation = str(data.get("operation") or "")
                try:
                    if request.method == "DELETE":
                        self.tool_library.remove(owner,name)
                    else:
                        self.tool_library.save(owner,name,operation,str(data.get("description") or ""),
                            data.get("expression",""),data.get("llm_model",""))
                except ValueError as exc:
                    raise HTTPException(422,str(exc))
                self.database.audit(owner,"tool_library."+request.method.lower(),"named_tool",name)
            from .tool_library import TOOLS, TOOL_TEMPLATES
            return {"items":self.tool_library.list(owner),
                    "operations":[{"id":key,"label":title,"fields":fields,"name":TOOL_TEMPLATES[key][0],
                                   "description":TOOL_TEMPLATES[key][1]} for key,(title,fields) in TOOLS.items()]}

        @app.post("/api/v15/tool-library/draft",include_in_schema=False)
        async def draft_named_tool(request: Request):
            self.session_user(request, roles=("admin",), csrf=True)
            payload = await request.json()
            goal = str(payload.get("goal") or "").strip()
            if not goal or len(goal) > 1200:
                raise HTTPException(422, "Describe what the tool should do in up to 1200 characters.")
            config = self.database.internal_llm(include_secret=True)
            if not config["enabled"] or not config["base_url"] or not config["model"]:
                raise HTTPException(409, "Choose and enable an Internal LLM in Cloud Routing.")
            from .tool_library import TOOLS
            from agent_control import AgentControl
            operations = "\n".join(f"{key}: {title}. Inputs: {', '.join(fields) or 'none'}."
                                    for key, (title, fields) in TOOLS.items())
            instructions = (
                "Draft a name and usage description for one existing Tank operation. "
                "Use one operation from the list. Do not invent operations or input fields. "
                "For tool.expression supply expression, a Python expression using text, string literals, +, strip(), upper(), lower(), title(), str() or len(). "
                "Return a JSON object with name, operation and description. The name must use "
                "2–40 lowercase letters, digits or underscores and start with a letter. "
                'If the request cannot be done with these operations, return {"unsupported":true}.\n' + operations
            )
            try:
                answer = await AgentControl.call_helper({**config, "api_key": config["secret"]}, [
                    {"role":"system", "content":instructions}, {"role":"user", "content":goal}
                ])
                raw = re.search(r"\{[\s\S]*\}", answer or "")
                proposal = json.loads(raw[0]) if raw else {}
                if proposal.get("unsupported") is True:
                    raise HTTPException(422, "That task needs an operation outside this tool library.")
                fields = {field: str(proposal.get(field) or "") for field in ("name", "operation", "description")}
                self.tool_library.validate(**fields)
                if fields["operation"]=="tool.expression":
                    from tool_program import evaluate
                    fields["expression"]=proposal.get("expression") or "text.strip()"
                    evaluate(fields["expression"],"test")
                return fields
            except httpx.HTTPError as exc:
                raise HTTPException(502, "Could not contact the Internal LLM.") from exc
            except (AttributeError, ValueError) as exc:
                raise HTTPException(422, "The Internal LLM did not return a usable tool draft.") from exc

        @app.get("/api/v15/providers", include_in_schema=False)
        async def providers(request: Request, all: bool = False):
            user = self.session_user(request)
            return {"items": self.database.provider_definitions(include_disabled=all and user["role"] == "admin")}

        @app.get("/api/v15/provider-accounts", include_in_schema=False)
        async def provider_accounts(request: Request, user_id: Optional[int] = None):
            user = self.session_user(request)
            owner = self.owner_for(user, user_id)
            return {"items": self.database.list_provider_accounts(owner)}

        @app.get("/api/v15/provider-accounts/{account_id}/models")
        async def discover_cloud_models(account_id: int, request: Request, user_id: Optional[int] = None):
            user = self.session_user(request)
            owner = self.owner_for(user, user_id)
            try:
                account, secret = self.database.provider_account_secret(account_id, owner)
            except (KeyError, PermissionError) as exc:
                raise HTTPException(404, "Enabled connection not found for this account.") from exc
            import httpx
            from cloud_discovery import discover
            try:
                return await discover(account,secret)
            except httpx.HTTPError:
                raise HTTPException(502, "Cannot reach the upstream model list. Check the URL and network connection.")
            except ValueError:
                raise HTTPException(502, "The upstream returned an invalid model catalog.")

        @app.get("/api/v15/provider-accounts/{account_id}/model-fields",include_in_schema=False)
        async def model_fields(account_id: int,request: Request,model: str,capability: str="",user_id: Optional[int]=None,refresh: bool=False):
            user = self.session_user(request)
            owner = self.owner_for(user,user_id)
            account, secret = self.database.provider_account_secret(account_id,owner)
            if len(model)>240 or not re.fullmatch(r"[A-Za-z0-9_.:/@-]+",model):
                raise HTTPException(422,"Enter a valid upstream model name.")
            provider = account["provider_slug"]
            cached = self.dashboard.schema_profile_get(provider,model) or {}
            schema = cached.get("schema")
            if (not schema or refresh) and provider in {"wavespeed","replicate"}:
                import image as runtime
                lookup = runtime.wavespeed_input_schema if provider == "wavespeed" else runtime.replicate_input_schema
                try:
                    schema = await asyncio.wait_for(asyncio.to_thread(
                        lookup, model, secret, **({"refresh":refresh} if provider=="wavespeed" else {})), timeout=18)
                except asyncio.TimeoutError:
                    schema = None
            properties = (schema or {}).get("properties") or {}
            source = "Provider schema" if properties else ""
            if not properties and capability in {"chat","responses","completions"}:
                properties = {
                    "temperature":{"type":"number","default":1},
                    "top_p":{"type":"number","default":1},
                    ("max_output_tokens" if capability=="responses" else "max_tokens"):{"type":"integer","default":1024},
                }
                source = "Common OpenAI fields"
            if not properties and account["driver"] == "openai_compatible":
                common = {
                    "images.generate": {"size":{"type":"string","default":"1024x1024"}, "n":{"type":"integer","default":1}},
                    "images.edit": {"size":{"type":"string","default":"1024x1024"}, "n":{"type":"integer","default":1}},
                    "audio.speech": {"voice":{"type":"string","default":"alloy"}, "speed":{"type":"number","default":1},
                                     "response_format":{"enum":["mp3","wav","opus","aac","flac","pcm"]}},
                    "audio.transcribe": {"language":{"type":"string","default":"en"},
                                         "response_format":{"enum":["json","text","srt","verbose_json","vtt"]}},
                    "embeddings": {"encoding_format":{"enum":["float","base64"]}},
                }
                properties = common.get(capability,{})
                if properties:
                    source = "Common OpenAI fields"
            return {"source":source,"schema_confirmed": source == "Provider schema","properties":{key:value for key,value in properties.items()
                    if not re.search(r"(?i)(secret|credential|api[_-]?key|token$|^prompt$|^model$)",key)},
                    "image_fields":[key for key in properties if key in {"image","images","image_input","input_image","input_images","image_url","input_image_url","reference_images"}]}

        @app.get("/api/v15/model-checks")
        async def check_model_routes(request: Request, user_id: Optional[int] = None, public_id: str = ""):
            user = self.session_user(request)
            owner = self.owner_for(user, user_id)
            profiles = await asyncio.to_thread(self.database.list_model_profiles, owner)
            routers = await asyncio.to_thread(self.database.list_model_routers, owner)
            by_id = {str(profile["id"]): profile for profile in profiles}
            checks = []
            for profile in profiles:
                if public_id and profile["public_id"] != public_id:
                    continue
                if not profile["enabled"]:
                    status, detail = "disabled", "This profile is disabled."
                else:
                    try:
                        await asyncio.to_thread(self.database.provider_account_secret,
                                               profile["provider_account_id"], owner)
                        status, detail = "configured", "Saved connection and model are available."
                    except (KeyError, PermissionError):
                        status, detail = "unavailable", "The provider connection is missing or disabled."
                if status == "configured" and profile["capability"] in {"images.edit","video.edit"}:
                    stored = await asyncio.to_thread(self.dashboard.schema_profile_get,
                                                     profile["provider_slug"], profile["provider_model"])
                    fields = ((stored or {}).get("schema") or {}).get("properties") or {}
                    key = profile["image_key"]
                    if key and fields and key not in fields:
                        status, detail = "invalid_image_field", "The saved image field is absent from the provider schema."
                    elif not fields and profile["driver"] in {"wavespeed","replicate"}:
                        status, detail = "schema_needed", "Load the edit schema before verifying source-image delivery."
                checks.append({"name":profile["public_id"],"capability":profile["capability"],
                               "upstream":profile["provider_model"],"status":status,"detail":detail})
            for route in routers:
                if public_id and route["public_id"] != public_id:
                    continue
                for cap, ids in route["bindings"].items():
                    missing = [rid for rid in ids if not str(rid).startswith("local:")
                               and (str(rid) not in by_id or not by_id[str(rid)]["enabled"])]
                    status = "disabled" if not route["enabled"] else "missing_binding" if missing else "configured"
                    detail = "A bound route is missing or disabled." if missing else "Saved capability bindings are present."
                    checks.append({"name":route["public_id"],"capability":cap,"status":status,"detail":detail})
            return {"items": checks, "type": "configuration_check", "inference_run": False}

        async def verify_draft(owner, account_id, routes):
            from cloud_discovery import verify_selection
            account, secret = self.database.provider_account_secret(int(account_id),owner)
            return await verify_selection(account,secret,routes)

        @app.get("/api/v15/provider-accounts/{account_id}/lookup-model")
        async def lookup_provider_model(account_id: int, model: str, request: Request, user_id: Optional[int]=None):
            user=self.session_user(request)
            owner=self.owner_for(user,user_id)
            from cloud_discovery import lookup_model
            try:
                account,secret=self.database.provider_account_secret(account_id,owner)
                result=await lookup_model(account,secret,model)
            except HTTPException:
                raise
            except Exception as exc:
                raise _json_body_error(exc)
            if not result:
                raise HTTPException(404,"The provider did not confirm this exact model ID. Check the connection or try another provider.")
            return result

        from release_admin import install_routes
        install_routes(app,self)

        @app.post("/api/v15/combined-models/restore")
        async def restore_mapping(request:Request):
            from combined_models import restore_routes
            user=self.session_user(request,roles=("admin","user"),csrf=True)
            data=await request.json()
            owner=self.owner_for(user,data.get("user_id"))
            try:return await asyncio.to_thread(restore_routes,self.database,int(user["id"]),owner,int(data["id"]))
            except Exception as exc:raise _json_body_error(exc)

        @app.post("/api/v15/combined-models")
        async def create_combined_model(request: Request):
            user=self.session_user(request,roles=("admin","user"),csrf=True)
            payload=await request.json()
            owner=self.owner_for(user,payload.get("user_id"))
            sources=payload.get("sources")
            from combined_models import CAPABILITIES,save_combined
            if not isinstance(sources,dict) or not sources or set(sources)-set(CAPABILITIES):
                raise HTTPException(422,"Select at least one valid endpoint and model.")
            checks={}
            prepared={}
            for cap,items in sources.items():
                many=isinstance(items,list)
                rows=items if many else [items]
                if not 1<=len(rows)<=20:
                    raise HTTPException(422,"Pick between one and twenty routes per endpoint.")
                prepared[cap]=[]
                for source in rows:
                    if not isinstance(source,dict):
                        raise HTTPException(422,"Choose a saved model or provider model for each endpoint.")
                    if source.get("profile_id"):
                        route=self.router._resolve_route_candidate(owner,source["profile_id"])
                        if not route:
                            raise HTTPException(422,"A saved model is unavailable.")
                        prepared[cap].append({"profile_id":source["profile_id"],"when":source.get("when","auto")})
                        continue
                    try:
                        account=int(source["provider_account_id"])
                    except (KeyError,TypeError,ValueError):
                        raise HTTPException(422,"Choose a provider for each upstream model.")
                    route={"provider_account_id":account,"provider_model":str(source.get("provider_model") or "").strip(),
                        "capability":str(source.get("native_capability") or "chat") if cap=="vision" else cap,
                        "vision":True if cap=="vision" else source.get("vision"),
                        "image_key":str(source.get("image_key") or "")}
                    if not route["provider_model"] or len(route["provider_model"])>240 or (cap=="vision" and route["capability"] not in {"chat","responses","completions"}):
                        raise HTTPException(422,"Enter a valid model ID and native vision API.")
                    if route["image_key"] and not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_.-]{0,127}",route["image_key"]):
                        raise HTTPException(422,"Enter a valid image input field.")
                    from combined_models import delivery_fields
                    try:
                        route.update(delivery_fields(source))
                    except ValueError as exc:
                        raise HTTPException(422,str(exc))
                    if cap not in ("images.edit","video.edit"):
                        route["image_key"]=""
                    checks.setdefault(account,[]).append(route)
                    prepared[cap].append({**route,"when":source.get("when","auto")})
                if not many:prepared[cap]=prepared[cap][0]
            try:
                reports=await asyncio.gather(*(verify_draft(owner,account,items) for account,items in checks.items()))
                if request.headers.get("x-tank-agent") and any(r.get("status")!="verified" for r in reports):
                    raise HTTPException(422,"The agent's proposed mapping was not confirmed. Existing routes were preserved.")
                result=await asyncio.to_thread(save_combined,self.database,int(user["id"]),owner,payload,prepared)
                return {**result,"verification":reports}
            except HTTPException:
                raise
            except Exception as exc:
                raise _json_body_error(exc)

        @app.post("/api/v15/provider-accounts/{account_id}/verify-models", include_in_schema=False)
        async def verify_cloud_models(account_id: int, request: Request):
            user = self.session_user(request,roles=("admin","user"),csrf=True)
            payload = await request.json()
            owner = self.owner_for(user,payload.get("user_id"))
            try:
                return await verify_draft(owner,account_id,payload.get("routes"))
            except HTTPException:
                raise
            except Exception as exc:
                raise _json_body_error(exc)

        @app.post("/api/v15/provider-accounts/{account_id}/import-models")
        async def import_cloud_models(account_id: int, request: Request):
            user = self.session_user(request, roles=("admin", "user"), csrf=True)
            payload = await request.json()
            owner = self.owner_for(user, payload.get("user_id"))
            try:
                routes = payload.get("routes")
                check = await verify_draft(owner,account_id,routes) if payload.get("verify") is True else None
                result = await asyncio.to_thread(self.database.import_model_capabilities,int(user["id"]),owner,account_id,routes)
                return {**result,"verification":check} if check else result
            except HTTPException:
                raise
            except Exception as exc:
                raise _json_body_error(exc)

        @app.post("/api/v15/provider-accounts", include_in_schema=False)
        async def save_provider_account(request: Request):
            user = self.session_user(request, roles=("admin", "user"), csrf=True)
            payload = await request.json()
            owner = self.owner_for(user, payload.get("user_id"))
            try:
                return self.database.save_provider_account(int(user["id"]), owner, payload)
            except Exception as exc:
                raise _json_body_error(exc)

        @app.delete("/api/v15/provider-accounts/{account_id}", include_in_schema=False)
        async def delete_provider_account(account_id: int, request: Request, user_id: Optional[int] = None):
            user = self.session_user(request, roles=("admin", "user"), csrf=True)
            owner = self.owner_for(user, user_id)
            try:
                self.database.delete_provider_account(int(user["id"]), owner, account_id)
                return {"ok": True}
            except Exception as exc:
                raise _json_body_error(exc)

        @app.get("/api/v15/model-catalog", include_in_schema=False)
        async def account_model_catalog(request: Request, user_id: Optional[int] = None):
            user = self.session_user(request)
            owner = self.owner_for(user,user_id)
            models = await asyncio.to_thread(self.router.catalog_for_owner,owner)
            return {"object":"list","data":models}

        @app.get("/api/v15/model-profiles", include_in_schema=False)
        async def model_profiles(request: Request, user_id: Optional[int] = None):
            user = self.session_user(request)
            owner = self.owner_for(user, user_id)
            return {"items": self.database.list_model_profiles(owner)}

        @app.get("/api/v15/learned-routes", include_in_schema=False)
        async def learned_routes(request: Request):
            self.session_user(request)
            # No provider secret is present in runtime learning. A route binds
            # to a user only when it is run through that user's own account.
            return {"items": self.dashboard.successful_model_catalog()}

        @app.post("/api/v15/model-profiles", include_in_schema=False)
        async def save_model_profile(request: Request):
            user = self.session_user(request, roles=("admin", "user"), csrf=True)
            payload = await request.json()
            owner = self.owner_for(user, payload.get("user_id"))
            try:
                check = None
                if payload.get("verify") is True:
                    caps = (payload.get("query_controls") or {}).get("native_text_apis") or [payload["capability"]]
                    check = await verify_draft(owner,payload["provider_account_id"],
                        [{**payload,"capability":cap,"vision":(payload.get("query_controls") or {}).get("vision_input")}
                         for cap in caps])
                profile = self.database.save_model_profile(int(user["id"]), owner, payload)
                return {**profile,"verification":check} if check else profile
            except HTTPException:
                raise
            except Exception as exc:
                raise _json_body_error(exc)

        @app.delete("/api/v15/model-profiles/{profile_id}", include_in_schema=False)
        async def delete_model_profile(profile_id: int, request: Request, user_id: Optional[int] = None):
            user = self.session_user(request, roles=("admin", "user"), csrf=True)
            owner = self.owner_for(user, user_id)
            try:
                self.database.delete_model_profile(int(user["id"]), owner, profile_id)
                return {"ok": True}
            except Exception as exc:
                raise _json_body_error(exc)

        @app.get("/api/v15/model-routers", include_in_schema=False)
        async def model_routers(request: Request, user_id: Optional[int] = None):
            user = self.session_user(request)
            owner = self.owner_for(user, user_id)
            return {"items": self.database.list_model_routers(owner)}

        @app.post("/api/v15/model-routers/test", include_in_schema=False)
        async def test_model_router(request: Request):
            user = self.session_user(request, roles=("admin","user"), csrf=True)
            payload = await request.json()
            owner = self.owner_for(user,payload.get("user_id"))
            from routing_rules import match_rule, validate_policy
            try:
                bindings = payload.get("bindings") or {}
                capability = str(payload.get("capability") or "")
                ids = [value for value in bindings.get(capability,[]) if self.router._resolve_route_candidate(owner,value)]
                policy = validate_policy(payload.get("policy",{}),bindings)
                index, rule = match_rule(policy,capability,str(payload.get("prompt") or "")[:7000],ids)
            except (ValueError,TypeError,AttributeError) as exc:
                raise HTTPException(422,str(exc))
            if not ids:
                raise HTTPException(422,"Select at least one available route for this capability.")
            return {"profile_id":rule["profile_id"] if rule else str(ids[0]),"rule":index+1 if rule else None,
                    "instruction":rule["instruction"] if rule else "",
                    "ai_routing_skipped":not rule and bool(payload.get("ai_routing_enabled"))}

        @app.post("/api/v15/model-routers", include_in_schema=False)
        async def save_model_router(request: Request):
            user = self.session_user(request, roles=("admin", "user"), csrf=True)
            payload = await request.json()
            owner = self.owner_for(user, payload.get("user_id"))
            try:
                return self.database.save_model_router(int(user["id"]), owner, payload)
            except Exception as exc:
                raise _json_body_error(exc)

        @app.delete("/api/v15/model-routers/{router_id}", include_in_schema=False)
        async def delete_model_router(router_id: int, request: Request, user_id: Optional[int] = None):
            user = self.session_user(request, roles=("admin", "user"), csrf=True)
            owner = self.owner_for(user, user_id)
            try:
                self.database.delete_model_router(int(user["id"]), owner, router_id)
                return {"ok": True}
            except Exception as exc:
                raise _json_body_error(exc)

        @app.get("/api/v15/router-keys", include_in_schema=False)
        async def router_keys(request: Request, user_id: Optional[int] = None):
            user = self.session_user(request)
            owner = self.owner_for(user, user_id)
            keys = self.database.list_router_keys(owner)
            self.model_access.annotate_keys(owner, keys)
            return {"items":keys}

        @app.put("/api/v15/router-keys/{key_id}/scope",include_in_schema=False)
        async def set_router_key_scope(key_id: int,request: Request,user_id: Optional[int]=None):
            admin = self.session_user(request,roles=("admin",),csrf=True)
            owner = self.owner_for(admin,user_id)
            data = await request.json()
            scope = data.get("scope")
            if scope not in {"read","inference","full"}:
                raise HTTPException(422,"Select Read, Inference, or Full access.")
            if not self.database.verify_user_password(int(admin["id"]),str(data.get("password") or "")):
                raise HTTPException(403,"Password confirmation failed.")
            if scope in {"full","inference"} and self.database.get_user(owner)["role"] == "viewer":
                raise HTTPException(403,"Viewer accounts cannot receive full-access keys.")
            with self.database.connect() as conn:
                updated = conn.execute("UPDATE router_keys SET access_scope=? WHERE id=? AND user_id=? AND active=1",
                                       ("read" if scope=="inference" else scope,key_id,owner))
                if updated.rowcount != 1:
                    raise HTTPException(404,"Active key not found.")
                conn.execute("DELETE FROM key_inference_permissions WHERE key_id=?",(key_id,))
                if scope=="inference":
                    conn.execute("INSERT INTO key_inference_permissions VALUES (?)",(key_id,))
            self.database.audit(int(admin["id"]),"router_key.scope","router_key",str(key_id),detail={"scope":scope})
            return {"scope":scope}

        @app.get("/api/v15/model-groups",include_in_schema=False)
        @app.post("/api/v15/model-groups",include_in_schema=False)
        @app.put("/api/v15/model-groups/{group_id}",include_in_schema=False)
        @app.delete("/api/v15/model-groups/{group_id}",include_in_schema=False)
        async def model_groups(request:Request,group_id:Optional[int]=None,user_id:Optional[int]=None):
            editing=request.method!="GET"
            user=self.session_user(request,roles=("admin","user") if editing else None,csrf=editing)
            owner=self.owner_for(user,user_id)
            if (request.method in ("POST","GET")) != (group_id is None):
                raise HTTPException(422,"Check the group ID.")
            items=self.router.assignable_catalog(owner)
            try:
                if request.method=="DELETE":
                    self.model_access.delete_group(owner,user["id"],group_id)
                elif editing:
                    body=await request.json()
                    if not isinstance(body,dict):
                        raise ValueError("Enter a group name and models.")
                    group_id=self.model_access.update_group(owner,user["id"],group_id,body,[m["id"] for m in items])
            except KeyError:
                raise HTTPException(404,"Model group not found.")
            except ValueError as exc:
                raise HTTPException(422,str(exc))
            return {"group_id":group_id,"groups":self.model_access.groups(owner),
                    "items":[{"id":m["id"],"global":m.get("global_model",False),
                        "capabilities":m.get("capabilities",[])} for m in items]}

        @app.get("/api/v15/router-keys/{key_id}/models", include_in_schema=False)
        @app.put("/api/v15/router-keys/{key_id}/models", include_in_schema=False)
        async def router_key_models(key_id: int, request: Request, user_id: Optional[int] = None):
            editing = request.method == "PUT"
            user = self.session_user(request, roles=("admin","user") if editing else None, csrf=editing)
            owner = self.owner_for(user,user_id)
            keys = self.database.list_router_keys(owner)
            if not any(item["id"] == key_id for item in keys):
                raise HTTPException(404,"Key not found.")
            choices = self.router.assignable_catalog(owner)
            if editing:
                body = await request.json()
                try:
                    if not isinstance(body,dict) or "models" not in body:
                        raise ValueError("Choose individual models or groups.")
                    config = self.model_access.save(key_id,body["models"],body.get("include_global"),
                            [m["id"] for m in choices],body.get("group_ids"))
                except ValueError as exc:
                    raise HTTPException(422,str(exc))
                self.database.audit(int(user["id"]),"router_key.models","router_key",str(key_id),detail=config)
            else:
                config = self.model_access.access(key_id)
            return {"access":config, "groups":self.model_access.groups(owner), "items": [{"id":m["id"],"global":m.get("global_model",False)} for m in choices]}

        @app.put("/api/v15/admin/allow-model-for-keys",include_in_schema=False)
        async def allow_model_for_keys(request: Request):
            admin = self.session_user(request,roles=("admin",),csrf=True)
            data = await request.json()
            owner = self.owner_for(admin,data.get("user_id"))
            model = str(data.get("model") or "")
            if not any(item["id"].casefold() == model.casefold() for item in
                       self.router.catalog_for_owner(owner,include_global=False)):
                raise HTTPException(404,"Select a model owned by this account.")
            count = self.model_access.allow_model_for_active_keys(owner,model)
            self.database.audit(int(admin["id"]),"router_key.models_bulk","user",str(owner),
                                detail={"model":model,"updated_keys":count})
            return {"updated_keys":count}

        @app.get("/api/v15/admin/global-models",include_in_schema=False)
        @app.put("/api/v15/admin/global-models",include_in_schema=False)
        async def share_global_model(request: Request):
            editing = request.method == "PUT"
            admin = self.session_user(request,roles=("admin",),csrf=editing)
            if editing:
                body = await request.json()
                owner = self.owner_for(admin,body.get("user_id"))
                router_id = int(body.get("router_id",0))
                try:
                    self.model_access.publish(owner,router_id,body.get("enabled") is True)
                except Exception as exc:
                    raise _json_body_error(exc)
                self.database.audit(int(admin["id"]),"model_router.share","model_router",str(router_id),
                                    detail={"global":body.get("enabled") is True})
            return {"items":[{"id":row["public_id"],"router_id":row["router_id"]} for row in self.model_access.global_rows()]}

        @app.get("/api/v15/router-keys/{key_id}/usage", include_in_schema=False)
        async def router_key_usage(key_id: int, request: Request, user_id: Optional[int] = None, hours: int = 24):
            user = self.session_user(request)
            owner = self.owner_for(user, user_id)
            if not any(row["id"] == key_id for row in self.database.list_router_keys(owner)):
                raise HTTPException(404,"Key not found.")
            if hours not in {1,4,24,168}:
                raise HTTPException(422,"Choose the last hour, four hours, day, or week.")
            return {"policy":self.key_policy.config(key_id),"items":self.key_policy.usage(key_id,hours),
                    "summary":self.key_policy.summary(key_id,hours), "timeline":self.key_policy.timeline(key_id,hours)}

        @app.put("/api/v15/router-keys/{key_id}/usage", include_in_schema=False)
        async def save_router_key_usage(key_id: int, request: Request, user_id: Optional[int] = None):
            admin = self.session_user(request, roles=("admin",), csrf=True)
            owner = self.owner_for(admin, user_id)
            if not any(row["id"] == key_id for row in self.database.list_router_keys(owner)):
                raise HTTPException(404,"Key not found.")
            try:
                policy = self.key_policy.save(key_id,await request.json())
            except ValueError as exc:
                raise HTTPException(422,str(exc))
            self.database.audit(int(admin["id"]),"router_key.policy","router_key",str(key_id),detail=policy)
            return {"policy":policy}

        @app.post("/api/v15/router-keys/rotate", include_in_schema=False)
        async def rotate_router_key(request: Request):
            user = self.session_user(request, roles=("admin", "user"), csrf=True)
            payload = await request.json()
            owner = self.owner_for(user, payload.get("user_id"))
            if not self.database.verify_user_password(
                int(user["id"]), str(payload.get("password") or "")
            ):
                self.database.audit(
                    int(user["id"]),
                    "router_key.reauth_failed",
                    "user",
                    str(owner),
                    client_ip=_client_ip(request),
                )
                raise HTTPException(status_code=403, detail="Password confirmation failed.")
            return JSONResponse(
                self.database.rotate_router_key(int(user["id"]), owner),
                headers=NO_STORE_HEADERS,
            )

        @app.post("/api/v15/router-keys", include_in_schema=False)
        async def create_router_key(request: Request):
            user = self.session_user(request, roles=("admin", "user"), csrf=True)
            payload = await request.json()
            owner = self.owner_for(user, payload.get("user_id"))
            if owner != int(user["id"]) and str(user.get("role")) != "admin":
                raise HTTPException(status_code=403, detail="Only an administrator may create keys for another account.")
            if not self.database.verify_user_password(int(user["id"]), str(payload.get("password") or "")):
                raise HTTPException(status_code=403, detail="Password confirmation failed.")
            try:
                existing = self.database.list_router_keys(owner)
                if sum(bool(item["active"]) for item in existing) >= 10:
                    raise ValueError("An account can have at most 10 router keys.")
                result = self.database.create_router_key(
                    int(user["id"]), owner, payload.get("name", "key"),
                    payload.get("access_scope", "full"), payload.get("expires_days"), group_ids=payload.get("group_ids",[]),
                )
                return JSONResponse(result, headers=NO_STORE_HEADERS)
            except Exception as exc:
                raise _json_body_error(exc)

        @app.delete("/api/v15/router-keys/{key_id}", include_in_schema=False)
        async def revoke_router_key(key_id: int, request: Request, user_id: Optional[int] = None, remove: bool = False):
            user = self.session_user(request, roles=("admin", "user"), csrf=True)
            owner = self.owner_for(user, user_id)
            try:
                if remove:
                    self.database.remove_inactive_router_key(int(user["id"]),owner,key_id)
                    return {"ok":True,"removed_id":key_id}
                self.database.revoke_router_key(int(user["id"]), owner, key_id)
                return {"ok": True, "revoked_id": key_id}
            except Exception as exc:
                raise _json_body_error(exc)

        @app.post("/api/v15/router-keys/reveal", include_in_schema=False)
        async def reveal_router_key(request: Request):
            user = self.session_user(request, csrf=True)
            payload = await request.json()
            if not self.database.verify_user_password(
                int(user["id"]), str(payload.get("password") or "")
            ):
                self.database.audit(
                    int(user["id"]),
                    "router_key.reauth_failed",
                    "user",
                    str(user["id"]),
                    client_ip=_client_ip(request),
                )
                raise HTTPException(status_code=403, detail="Password confirmation failed.")
            try:
                result = self.database.reveal_router_key(int(user["id"]), payload.get("key_id"))
            except ValueError as exc:
                raise HTTPException(status_code=409, detail=str(exc))
            except Exception as exc:
                raise _json_body_error(exc)
            self.database.audit(
                int(user["id"]),
                "router_key.reveal",
                "router_key",
                str(result["key_id"]),
                client_ip=_client_ip(request),
            )
            return JSONResponse(result, headers=NO_STORE_HEADERS)

        @app.get("/api/v15/logs", include_in_schema=False)
        async def logs(
            request: Request,
            status: str = "",
            sort: str = "newest",
            limit: int = 100,
            user_id: Optional[int] = None,
            search: str = "",
            compact: bool = False,
        ):
            user = self.session_user(request)
            method = self.compact_logs if compact else self.user_logs
            return {"items": await asyncio.to_thread(method, user, status, sort, limit, user_id, search)}

        @app.get("/api/v15/logs/stream", include_in_schema=False)
        async def logs_stream(
            request: Request,
            limit: int = 100,
            user_id: Optional[int] = None,
        ):
            user = self.session_user(request)
            if user_id is not None:
                self.owner_for(user, user_id)

            async def events():
                previous = ""
                heartbeat_at = time.monotonic()
                while True:
                    if await request.is_disconnected():
                        break
                    try:
                        payload = await asyncio.to_thread(self.live_progress, user, limit, user_id)
                        stable_payload = dict(payload)
                        stable_payload.pop("server_time", None)
                        stable_payload["items"] = [
                            {key: value for key, value in item.items() if key != "elapsed_ms"}
                            for item in payload.get("items", [])
                        ]
                        signature = json.dumps(
                            stable_payload, ensure_ascii=True, sort_keys=True, separators=(",", ":")
                        )
                        if signature != previous:
                            yield f"event: progress\ndata: {signature}\n\n"
                            previous = signature
                            heartbeat_at = time.monotonic()
                        elif time.monotonic() - heartbeat_at >= 15:
                            yield ": heartbeat\n\n"
                            heartbeat_at = time.monotonic()
                    except Exception as exc:
                        error = json.dumps({"ok": False, "message": str(exc)[:300]})
                        yield f"event: error\ndata: {error}\n\n"
                    await asyncio.sleep(max(1.5, min(10.0, float(os.environ.get("TANK_ACTIVITY_POLL_SECONDS", "2.5")))))

            return StreamingResponse(
                events(),
                media_type="text/event-stream",
                headers={
                    **NO_STORE_HEADERS,
                    "Connection": "keep-alive",
                    "X-Accel-Buffering": "no",
                },
            )

        @app.get("/api/v15/logs/privacy", include_in_schema=False)
        async def get_log_privacy(request: Request, user_id: Optional[int] = None):
            user = self.session_user(request, roles=("admin", "user"))
            owner = self.owner_for(user, user_id)
            suffixes = self.database.user_key_suffixes(owner)
            return {"readable": all(self.dashboard.readable(suffix) for suffix in suffixes)}

        @app.post("/api/v15/logs/privacy", include_in_schema=False)
        async def log_privacy(request: Request):
            user = self.session_user(request, roles=("admin", "user"), csrf=True)
            payload = await request.json()
            enabled = bool(payload.get("enabled", True))
            owner = self.owner_for(user, payload.get("user_id"))
            for suffix in self.database.user_key_suffixes(owner):
                self.dashboard.set_readable(suffix, enabled)
            self.database.audit(
                int(user["id"]),
                "logs.privacy",
                detail={"readable": enabled, "user_id": owner},
                client_ip=_client_ip(request),
            )
            return {"ok": True, "readable": enabled}

        @app.get("/api/v15/account/image-retention", include_in_schema=False)
        async def image_retention(request: Request, user_id: Optional[int] = None):
            user = self.session_user(request)
            owner = self.owner_for(user, user_id)
            return self.database.image_artifact_preferences(owner)

        @app.post("/api/v15/account/image-retention", include_in_schema=False)
        async def save_image_retention(request: Request):
            user = self.session_user(request, roles=("admin", "user"), csrf=True)
            payload = await request.json()
            owner = self.owner_for(user, payload.get("user_id"))
            return self.database.set_image_artifact_preferences(
                int(user["id"]), owner, bool(payload.get("retain_image_artifacts", False))
            )

        def diagnostic_user(request):
            return agent_identity(request) if request.headers.get("authorization") else self.session_user(request)

        @app.get("/v1/diagnostics/requests")
        async def diagnostic_requests(request: Request, status: str = "", limit: int = 100):
            user = diagnostic_user(request)
            return {"items": self.user_logs(user, status=status, sort="newest", limit=max(1, min(500, limit)))}

        @app.get("/api/v15/log-summary/{request_id}", include_in_schema=False)
        async def log_summary(request_id: str, request: Request, user_id: Optional[int] = None):
            user = diagnostic_user(request)
            owner = self.owner_for(user, user_id)
            item = await asyncio.to_thread(self.dashboard.request_overview_by_id, request_id)
            files = await asyncio.to_thread(self.database.request_artifact_media, owner, request_id)
            if not item and not files:
                raise HTTPException(404, "Request not found.")
            item = item or {"request_id":request_id,"status":"retained"}
            key_suffix = item.pop("key_suffix", None)
            audio_owner = item.pop("audio_owner_id", None)
            if user["role"] != "admin" and not files and audio_owner != owner and key_suffix not in self.database.user_key_suffixes(owner):
                raise HTTPException(404, "Request not found.")
            item["media"] = [
                {"name":f["name"],"width":f.get("width"),"height":f.get("height"),
                 "url":f"/api/v15/artifacts/{quote(request_id,safe='')}/images/{quote(str(f['name']),safe='')}"}
                for f in files if f.get("name")
            ]
            return JSONResponse(item, headers=NO_STORE_HEADERS)

        @app.get("/v1/diagnostics/requests/{request_id}")
        @app.get("/api/v15/logs/{request_id}", include_in_schema=False)
        async def diagnostic_request(request_id: str, request: Request, user_id: Optional[int] = None):
            user = diagnostic_user(request)
            detail = self.dashboard.request_detail_by_id(request_id)
            artifact_owner = self.owner_for(user, user_id)
            try:
                artifact = self.artifact_detail(artifact_owner, request_id)
            except (ValueError, KeyError):
                artifact = None
            if not detail and not artifact:
                raise HTTPException(404, "Request not found.")
            detail = detail or {"request_id": request_id, "status": "retained"}
            if user["role"] != "admin" and detail.get("key_suffix") not in self.database.user_key_suffixes(int(user["id"])) and detail.get("audio_owner_id") != int(user["id"]) and not artifact:
                raise HTTPException(404, "Request not found.")
            detail["retained"] = artifact
            return JSONResponse(detail, headers=NO_STORE_HEADERS)

        @app.post("/api/v15/logs/{request_id}/diagnose", include_in_schema=False)
        async def diagnose_log_request(request_id: str, request: Request):
            user = diagnostic_user(request)
            payload = await request.json()
            owner = self.owner_for(user, payload.get("user_id"))
            detail = self.dashboard.request_detail_by_id(request_id)
            if not detail:
                raise HTTPException(404, "Request not found.")
            try:
                artifact = self.database.request_artifact(owner, request_id)
            except (ValueError, KeyError):
                artifact = None
            owned_key = detail.get("key_suffix") in self.database.user_key_suffixes(owner)
            if user.get("role") != "admin" and not owned_key and detail.get("audio_owner_id") != int(user["id"]) and not artifact:
                raise HTTPException(404, "Request not found.")
            agent = getattr(request.app.state, "agent_control", None)
            if agent is None:
                raise HTTPException(503, "Internal AI diagnostics are unavailable.")
            media = []
            if payload.get("include_media") and artifact:
                directory = self.retained_artifact_dir(owner, request_id)
                total_bytes = 0
                for entry in artifact.get("files", []):
                    name = str(entry.get("name") or "")
                    mime = mimetypes.guess_type(name)[0] or ""
                    if not mime.startswith("image/"):
                        continue
                    stored_name = str(entry.get("stored_name") or name)
                    path = (directory / stored_name).resolve()
                    if directory not in path.parents or not path.is_file():
                        continue
                    raw = path.read_bytes()
                    if entry.get("encrypted"):
                        raw = self.database.secret_box.decrypt_bytes(raw)
                    if len(raw) > 4 * 1024 * 1024 or total_bytes + len(raw) > 8 * 1024 * 1024:
                        continue
                    total_bytes += len(raw)
                    media.append({"name": name, "mime": mime, "data": base64.b64encode(raw).decode("ascii")})
            if payload.get("include_media") and not media:
                # Even when long-term media retention is disabled, the return
                # URL cache remains encrypted and available for its active TTL.
                # Give the selected user's own AI review the output bytes from
                # this request so vision can inspect what actually returned.
                media = self.transient_request_images(request_id)
            result = await agent._diagnose_failed_request(
                request_id,
                str(detail.get("error_text") or detail.get("stage") or "Request failed without a detailed error."),
                media=media,
            )
            if not result.get("ok"):
                raise HTTPException(503, result.get("error") or "AI analysis failed.")
            return JSONResponse({**result, "request_id": request_id}, headers=NO_STORE_HEADERS)

        @app.get("/api/v15/artifacts/{request_id}", include_in_schema=False)
        async def retained_artifact(request_id: str, request: Request, user_id: Optional[int] = None):
            user = diagnostic_user(request)
            owner = self.owner_for(user, user_id)
            return JSONResponse(self.artifact_detail(owner, request_id), headers=NO_STORE_HEADERS)

        @app.get("/api/v15/artifacts/{request_id}/images/{filename}", include_in_schema=False)
        async def retained_artifact_image(
            request_id: str, filename: str, request: Request, user_id: Optional[int] = None, thumbnail: int = 0
        ):
            user = diagnostic_user(request)
            owner = self.owner_for(user, user_id)
            detail = self.database.request_artifact(owner, request_id)
            names = {str(item.get("name")) for item in detail.get("files", [])}
            if filename not in names:
                raise HTTPException(status_code=404, detail="Retained image not found.")
            entry = next(item for item in detail.get("files", []) if str(item.get("name")) == filename)
            request.state.tank_media_parent_id = request_id
            directory = self.retained_artifact_dir(owner, request_id)
            stored_name = str(entry.get("stored_name") or filename)
            path = (directory / stored_name).resolve()
            if directory not in path.parents or not path.is_file():
                raise HTTPException(status_code=404, detail="Retained image file is unavailable.")
            media_type = {
                ".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".webp": "image/webp",
                ".mp3": "audio/mpeg", ".wav": "audio/wav", ".ogg": "audio/ogg", ".m4a": "audio/mp4",
                ".aac": "audio/aac", ".flac": "audio/flac", ".mp4": "video/mp4", ".webm": "video/webm",
                ".mov": "video/quicktime", ".m4v": "video/x-m4v", ".avi": "video/x-msvideo",
            }.get(Path(filename).suffix.lower(), "application/octet-stream")
            if thumbnail:
                if not media_type.startswith("image/") or thumbnail not in {192, 512}:
                    raise HTTPException(422, "Choose a supported image preview size.")
                def preview():
                    import io
                    from PIL import Image, ImageOps
                    data = path.read_bytes()
                    if entry.get("encrypted"):
                        data = self.database.secret_box.decrypt_bytes(data)
                    with Image.open(io.BytesIO(data)) as source:
                        source.draft("RGB", (thumbnail, thumbnail))
                        image = ImageOps.exif_transpose(source)
                        image.thumbnail((thumbnail, thumbnail))
                        output = io.BytesIO()
                        image.convert("RGB").save(output, "JPEG", quality=76)
                        return output.getvalue()
                try:
                    data = await asyncio.to_thread(preview)
                except (OSError, ValueError) as error:
                    raise HTTPException(422, "Could not prepare a preview for this image.") from error
                return Response(data, media_type="image/jpeg", headers={"Cache-Control":"private, no-store"})
            if bool(entry.get("encrypted")):
                try:
                    return Response(
                        self.database.secret_box.decrypt_bytes(path.read_bytes()),
                        media_type=media_type,
                        headers=NO_STORE_HEADERS,
                    )
                except ValueError as exc:
                    raise HTTPException(status_code=500, detail=str(exc)) from exc
            return FileResponse(path, media_type=media_type, headers=NO_STORE_HEADERS)

        @app.get("/api/v15/admin/users", include_in_schema=False)
        async def admin_users(request: Request):
            self.session_user(request, roles=("admin",))
            return {"items": self.database.list_users()}

        @app.post("/api/v15/admin/users", include_in_schema=False)
        async def admin_create_user(request: Request):
            admin = self.session_user(request, roles=("admin",), csrf=True)
            payload = await request.json()
            try:
                return self.database.create_user(
                    int(admin["id"]), str(payload.get("username") or ""),
                    str(payload.get("password") or ""), str(payload.get("role") or "user"),
                    str(payload.get("display_name") or ""),
                )
            except Exception as exc:
                raise _json_body_error(exc)

        @app.post("/api/v15/playground/run", include_in_schema=False)
        async def playground_run(request: Request, profile_id: Optional[str] = None):
            user = self.session_user(request, roles=("admin", "user"), csrf=True)
            owner = self.owner_for(user, request.query_params.get("user_id"))
            if not self.playground_callback:
                raise HTTPException(status_code=503, detail="Playground dispatcher is not ready.")
            return await self.playground_callback(user, owner, profile_id, request)

        @app.put("/api/v15/admin/users/{user_id}", include_in_schema=False)
        async def admin_update_user(user_id: int, request: Request):
            admin = self.session_user(request, roles=("admin",), csrf=True)
            payload = await request.json()
            try:
                return self.database.update_user(int(admin["id"]), user_id, payload)
            except Exception as exc:
                raise _json_body_error(exc)

        @app.post("/api/v15/admin/users/{user_id}/password", include_in_schema=False)
        async def admin_reset_password(user_id: int, request: Request):
            admin = self.session_user(request, roles=("admin",), csrf=True)
            payload = await request.json()
            try:
                self.database.reset_password(int(admin["id"]), user_id, str(payload.get("password") or ""))
                return {"ok": True}
            except Exception as exc:
                raise _json_body_error(exc)

        @app.post("/api/v15/admin/providers", include_in_schema=False)
        async def admin_save_provider(request: Request):
            admin = self.session_user(request, roles=("admin",), csrf=True)
            payload = await request.json()
            try:
                return self.database.save_provider_definition(int(admin["id"]), payload)
            except Exception as exc:
                raise _json_body_error(exc)

        @app.get("/api/v15/admin/services", include_in_schema=False)
        async def admin_services(request: Request, health: bool = True):
            self.session_user(request, roles=("admin",))
            return {"items": await asyncio.to_thread(self.services.list, health)}

        @app.post("/api/v15/admin/services/{slug}/{action}", include_in_schema=False)
        async def admin_service_action(slug: str, action: str, request: Request):
            admin = self.session_user(request, roles=("admin",), csrf=True)
            try:
                payload = await request.json() if request.headers.get("content-length", "0") != "0" else {}
                if action == "install":
                    result = await asyncio.to_thread(self.services.install, slug)
                elif action == "start":
                    result = await asyncio.to_thread(self.services.start, slug)
                elif action == "stop":
                    result = await asyncio.to_thread(self.services.stop, slug)
                elif action == "configure":
                    result = self.services.configure(slug, payload)
                else:
                    raise ValueError("Service action must be install, start, stop, or configure.")
                self.database.audit(int(admin["id"]), f"service.{action}", "service", slug, client_ip=_client_ip(request))
                return result
            except Exception as exc:
                raise _json_body_error(exc)

        @app.get("/api/v15/admin/services/{slug}/log", include_in_schema=False)
        async def admin_service_log(slug: str, request: Request, lines: int = 200):
            self.session_user(request, roles=("admin",))
            return {"slug": slug, "log": self.services.tail_log(slug, lines)}

        @app.get("/api/v15/admin/modules", include_in_schema=False)
        async def admin_modules(request: Request):
            self.session_user(request, roles=("admin",))
            return {"items": self.modules.list()}

        @app.get("/api/v15/admin/modules/file", include_in_schema=False)
        async def admin_module_file(request: Request, area: str, path: str):
            self.session_user(request, roles=("admin",))
            try:
                return self.modules.read(area, path)
            except Exception as exc:
                raise _json_body_error(exc)

        @app.post("/api/v15/admin/modules/file", include_in_schema=False)
        async def admin_save_module_file(request: Request):
            admin = self.session_user(request, roles=("admin",), csrf=True)
            payload = await request.json()
            try:
                result = self.modules.write(
                    str(payload.get("area") or ""), str(payload.get("path") or ""),
                    str(payload.get("content") or ""),
                )
                self.database.audit(int(admin["id"]), "module.write", "module", f"{result['area']}:{result['path']}", client_ip=_client_ip(request))
                return result
            except Exception as exc:
                raise _json_body_error(exc)

        @app.delete("/api/v15/admin/modules/file", include_in_schema=False)
        async def admin_delete_module_file(request: Request, area: str, path: str):
            admin = self.session_user(request, roles=("admin",), csrf=True)
            try:
                self.modules.delete(area, path)
                self.database.audit(int(admin["id"]), "module.delete", "module", f"{area}:{path}", client_ip=_client_ip(request))
                return {"ok": True}
            except Exception as exc:
                raise _json_body_error(exc)

        @app.post("/api/v15/admin/modules/reload", include_in_schema=False)
        async def admin_reload_modules(request: Request):
            admin = self.session_user(request, roles=("admin",), csrf=True)
            changed = self.reload_callback() if self.reload_callback else []
            self.database.audit(int(admin["id"]), "module.reload", detail={"changed": changed}, client_ip=_client_ip(request))
            return {"ok": True, "changed": changed}

        @app.get("/api/v15/image-output-profiles", include_in_schema=False)
        async def image_output_profiles(request: Request):
            self.session_user(request)
            values = self.dashboard.operational_settings()["values"]
            return {"items":[{"id":row["id"],"label":row["label"]} for row in values["image_output_profiles"]]}

        @app.post("/api/v15/admin/operational-settings/test", include_in_schema=False)
        async def test_operational_settings(request: Request):
            self.session_user(request,roles=("admin",),csrf=True)
            import image
            from operational_settings import SCHEMA, validate
            from image_output_profiles import preview_profile, select_profile
            body = await request.json()
            try:
                settings = self.dashboard.operational_settings()["values"]
                settings.update(validate(body.get("values") or {}))
                group = str(body.get("group") or "")
                if group not in {spec["group"] for spec in SCHEMA.values()}:
                    raise ValueError("Choose a settings section to test.")
                if group == "Image processing":
                    profile = body.get("profile") or select_profile(settings,"")
                    if settings["default_image_output_profile"] and not select_profile(settings,""):
                        raise ValueError("The default image processing preset is missing.")
                    if profile:
                        preview = await asyncio.to_thread(preview_profile,profile,test_endpoint=body.get("test_endpoint") is True)
                        if body.get("test_endpoint") is True and preview.get("upscaler") != "applied":
                            raise ValueError("The upscaler did not return a usable image. Delivery would fall back to Pillow.")
                        return {"message":"Sample image decoded successfully.", "preview":preview}
                if group == "Prompt handling":
                    prompt = str(body.get("prompt") or "Make a vertical image --ar 9:16")[:4000]
                    clean,geometry,params,_ = image.parse_prompt_overrides(
                        prompt,settings["prompt_extraction_variables"],settings["prompt_extraction_rules"])
                    return {"message":"Prompt parsed successfully. No inference ran.","prompt":clean,
                            "aspect_ratio":geometry.get("aspect_ratio"),"mapped_fields":sorted(params)}
                if group == "Output":
                    fmt = settings["output_mode"]
                    if fmt not in {"webp","jpeg","png"}:
                        fmt = settings["return_format_order"].split(",")[0]
                    return {"message":"Sample image encoded and decoded successfully.",
                            "preview":await asyncio.to_thread(preview_profile,
                                {"id":"test","label":"Output check","format":fmt})}
                if group == "AI repair":
                    configured = self.database.internal_llm()
                    if settings["repair_prompt_rewrite"] and not all(configured.get(k) for k in ("enabled","base_url","model")):
                        raise ValueError("Enable and select the Internal LLM before using prompt rewriting.")
                return {"message":"Settings validated. No upstream inference ran."}
            except (TypeError,ValueError,AttributeError,OSError) as exc:
                raise HTTPException(422,str(exc))

        @app.get("/api/v15/admin/operational-settings", include_in_schema=False)
        async def read_operational_settings(request: Request):
            self.session_user(request, roles=("admin",))
            return self.dashboard.operational_settings()

        @app.put("/api/v15/admin/operational-settings", include_in_schema=False)
        async def write_operational_settings(request: Request):
            admin = self.session_user(request, roles=("admin",), csrf=True)
            before = self.dashboard.operational_settings()["values"]
            try:
                result = self.dashboard.operational_settings(await request.json())
            except (ValueError, TypeError) as exc:
                raise HTTPException(422, str(exc))
            self.database.audit(int(admin["id"]), "settings.updated", detail={"before": before, "after": result["values"]})
            return result

        @app.post("/api/v15/admin/runtime/restart", include_in_schema=False)
        async def admin_restart_runtime(request: Request):
            admin = self.session_user(request, roles=("admin",), csrf=True)
            if os.environ.get("TANK_LAUNCHED", "0") != "1":
                raise HTTPException(
                    status_code=409,
                    detail="Core restart requires launcher.py or start.sh. Provider modules and dashboard assets can still reload in place.",
                )
            self.database.audit(int(admin["id"]), "runtime.restart", client_ip=_client_ip(request))
            asyncio.get_running_loop().call_later(0.75, lambda: os._exit(75))
            return {"ok": True, "message": "Runtime restart requested."}

        @app.get("/api/v15/admin/global-catalog", include_in_schema=False)
        async def global_catalog(request: Request):
            admin = self.session_user(request, roles=("admin",))
            await self.local_audio.gateway.whisper_options()
            items = self.router.shared_local_models() + self.database.model_catalog(int(admin["id"]))
            items.extend({"id": r["public_id"]} for r in self.database.list_model_routers(int(admin["id"])) if r.get("enabled"))
            voices = self.local_audio.public_voices(None)
            warning = ""
            try:
                voices.extend(await self.local_audio.gateway.voices("edgetts"))
            except HTTPException as exc:
                warning = str(exc.detail)
            items.extend({"id":"voice:"+v["id"], "name":v.get("name") or v["id"]} for v in voices)
            return {"items":items, "hidden":sorted(self.database.catalog_hidden()), "warning":warning}

        @app.post("/api/v15/admin/global-catalog", include_in_schema=False)
        async def update_global_catalog(request: Request):
            admin = self.session_user(request, roles=("admin",), csrf=True)
            changes = (await request.json()).get("changes")
            try:
                self.database.set_catalog_visibility(changes)
            except ValueError as exc:
                raise HTTPException(422, str(exc))
            self.database.audit(int(admin["id"]), "global_catalog.updated", detail=changes)
            return {"ok":True}

        @app.get("/api/v15/admin/embeddings", include_in_schema=False)
        async def admin_embeddings_status(request: Request):
            self.session_user(request, roles=("admin",))
            service = getattr(self, "local_embeddings", None)
            if service is None:
                raise HTTPException(503, "The local embeddings service is unavailable.")
            return service.status()

        @app.post("/api/v15/admin/embeddings/install", include_in_schema=False)
        async def admin_embeddings_install(request: Request):
            admin = self.session_user(request, roles=("admin",), csrf=True)
            service = getattr(self, "local_embeddings", None)
            if service is None:
                raise HTTPException(503, "The local embeddings service is unavailable.")
            result = service.install()
            self.database.audit(int(admin["id"]), "embeddings.install", detail={"model": result["model"]}, client_ip=_client_ip(request))
            return result

        def internal_llm_form(config):
            manual = self.database.internal_llm(resolve_profile=False)
            return {**config, "manual": {field: manual[field] for field in
                    ("base_url", "model", "endpoint_kind", "has_secret")}}

        @app.get("/api/v15/admin/internal-llm", include_in_schema=False)
        async def admin_internal_llm(request: Request):
            self.session_user(request, roles=("admin",))
            return internal_llm_form(self.database.internal_llm())

        @app.post("/api/v15/admin/internal-llm/models", include_in_schema=False)
        async def admin_discover_internal_llm_models(request: Request):
            self.session_user(request, roles=("admin",), csrf=True)
            payload = await request.json()
            base = str(payload.get("base_url") or "").strip().rstrip("/")
            current = self.database.internal_llm(include_secret=True, resolve_profile=False)
            secret = str(payload.get("secret") or "") or (current["secret"] if base == current["base_url"] else "")
            from urllib.parse import urlsplit
            parts = urlsplit(base)
            if (parts.scheme not in {"http","https"} or not parts.hostname or parts.username
                    or parts.password or parts.query or parts.fragment):
                raise HTTPException(422,"Enter an HTTP(S) API base URL without credentials, query, or fragment.")
            from cloud_discovery import discover
            try:
                return await discover({"provider_slug":"openai","config":{"base_url":base},"base_url":base},secret)
            except httpx.HTTPError as exc:
                raise HTTPException(502, "Cannot reach the endpoint model list.") from exc
            except ValueError as exc:
                raise HTTPException(502, "The endpoint returned an invalid model list.") from exc

        @app.post("/api/v15/admin/internal-llm", include_in_schema=False)
        async def admin_save_internal_llm(request: Request):
            admin = self.session_user(request, roles=("admin",), csrf=True)
            payload = await request.json()
            try:
                return internal_llm_form(self.database.save_internal_llm(int(admin["id"]), payload))
            except Exception as exc:
                raise _json_body_error(exc)

        @app.get("/api/v15/admin/audit", include_in_schema=False)
        async def admin_audit(request: Request, limit: int = 250, kind: str = "all", outcome: str = ""):
            self.session_user(request, roles=("admin",))
            return {"items": self.database.list_audit(limit, kind=kind, outcome=outcome)}

        @app.get("/api/v15/admin/api-requests", include_in_schema=False)
        async def admin_api_requests(
            request: Request, outcome: str = "", days: int = 7, limit: int = 500,
        ):
            self.session_user(request, roles=("admin",))
            return {
                "items": self.database.list_api_requests(
                    outcome=outcome, days=days, limit=limit,
                ),
                "retention_days": 7,
            }

        @app.get("/v1/models", include_in_schema=True)
        async def v15_models(request: Request):
            try:
                await self.local_audio.gateway.whisper_options()
                return JSONResponse(self.router.models(request))
            except Exception as exc:
                raise _json_body_error(exc)

        @app.get("/v1/models/{model_id:path}", include_in_schema=True)
        async def v15_model(model_id: str, request: Request):
            try:
                return JSONResponse(self.router.model(request, model_id))
            except Exception as exc:
                raise _json_body_error(exc)

        @app.post("/v1/chat/completions", include_in_schema=True)
        async def v15_chat(request: Request):
            return await self.generic_global(request, "chat")

        @app.post("/api/v1/decisions", include_in_schema=False)
        @app.post("/v1/decisions")
        async def v15_decisions(request: Request):
            return await self.generic_global(request,"decisions")

        @app.post("/v1/responses", include_in_schema=True)
        async def v15_responses(request: Request):
            return await self.generic_global(request, "responses")

        @app.post("/v1/completions", include_in_schema=True)
        async def v15_completions(request: Request):
            return await self.generic_global(request, "completions")

        from vector_store import VectorStore, MODEL_ALIAS
        self.vector_store = VectorStore(self)
        self.router.vector_store = self.vector_store
        self.vector_store.install_routes(app)

        @app.post("/api/v1/embeddings", include_in_schema=False)
        @app.post("/v1/embeddings", include_in_schema=True)
        async def v15_embeddings(request: Request):
            local_embeddings = getattr(self, "local_embeddings", None)
            if local_embeddings is not None:
                try:
                    payload = await request.json()
                except ValueError as exc:
                    raise HTTPException(status_code=400, detail="Embedding payload must be valid JSON.") from exc
                if isinstance(payload,dict) and payload.get("model")==MODEL_ALIAS:
                    return JSONResponse(await self.vector_store.public_embed(request,payload),headers=NO_STORE_HEADERS)
                if isinstance(payload, dict) and local_embeddings.accepts(payload.get("model")):
                    try:
                        user = self.router.authenticate(request)
                        self.router.require_model(request,user,payload.get("model"))
                        import anyio.to_thread
                        return JSONResponse(
                            await anyio.to_thread.run_sync(local_embeddings.embed, payload),
                            headers=NO_STORE_HEADERS,
                        )
                    except PermissionError as exc:
                        raise HTTPException(status_code=401, detail=str(exc)) from exc
                    except ValueError as exc:
                        raise HTTPException(status_code=400, detail=str(exc)) from exc
                    except Exception as exc:
                        raise HTTPException(status_code=503, detail=str(exc)) from exc
            return await self.generic_global(request, "embeddings")

        @app.post("/v1/videos/edits")
        async def edit_video(request: Request):
            return await self.generic_global(request,"video.edit")

        @app.post("/v1/videos/generations", include_in_schema=True)
        async def v15_video(request: Request):
            return await self.generic_global(request, "video.generate")
