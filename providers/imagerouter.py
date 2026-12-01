"""ImageRouter OpenAI-compatible model catalog."""
import asyncio as _ir_asyncio
import hashlib as _ir_hashlib
import httpx as _ir_httpx
import logging as _ir_logging
import os as _ir_os
import time as _ir_time

IMAGEROUTER_CATALOG_TTL_SECONDS = max(300, int(_ir_os.environ.get("TANK_IMAGEROUTER_CATALOG_TTL", "21600")))
IMAGEROUTER_CATALOG_LIMIT = max(1, min(5000, int(_ir_os.environ.get("TANK_IMAGEROUTER_CATALOG_LIMIT", "2000"))))
IMAGEROUTER_CATALOG_LOCK = _ir_asyncio.Lock()
IMAGEROUTER_CATALOG_CACHE = {}
IMAGEROUTER_CATALOG_URL = "https://api.imagerouter.io/v3/models"


def imagerouter_request_token(request):
    authorization = str(request.headers.get("authorization") or "").strip()
    if authorization.lower().startswith("bearer "):
        token = authorization.split(None, 1)[1].strip()
    else:
        token = str(request.headers.get("x-api-key") or "").strip()
    if not token or token.startswith(("tank_sk_", "tank_v16_")):
        raise PermissionError("Pass the ImageRouter API key as Bearer authorization to refresh its model catalog.")
    return token


async def ensure_imagerouter_catalog(request, force=False):
    token = imagerouter_request_token(request)
    key_fingerprint = _ir_hashlib.sha256(token.encode()).hexdigest()
    now = _ir_time.time()
    cached = IMAGEROUTER_CATALOG_CACHE.get(key_fingerprint)
    if cached and not force and now - cached["fetched_at"] < IMAGEROUTER_CATALOG_TTL_SECONDS:
        return cached["entries"]
    async with IMAGEROUTER_CATALOG_LOCK:
        now = _ir_time.time()
        cached = IMAGEROUTER_CATALOG_CACHE.get(key_fingerprint)
        if cached and not force and now - cached["fetched_at"] < IMAGEROUTER_CATALOG_TTL_SECONDS:
            return cached["entries"]
        params = {
            "limit": IMAGEROUTER_CATALOG_LIMIT,
            "sort": "name",
            "fields": "id,aliases,architecture,created,supported_parameters,parameters,context_length,pricing",
        }
        try:
            async with _ir_httpx.AsyncClient(timeout=_ir_httpx.Timeout(45.0, connect=10.0), follow_redirects=False) as client:
                response = await client.get(IMAGEROUTER_CATALOG_URL, headers={"Authorization": "Bearer " + token}, params=params)
            if response.status_code >= 400:
                raise RuntimeError("ImageRouter model catalog returned HTTP " + str(response.status_code) + ".")
            payload = response.json()
        except Exception as exc:
            if cached:
                _ir_logging.getLogger("tank.imagerouter").warning("ImageRouter catalog refresh failed; serving this key's cached models (%s).", type(exc).__name__)
                return cached["entries"]
            raise
        models = payload.get("data", payload.get("models", [])) if isinstance(payload, dict) else payload
        if not isinstance(models, list):
            raise RuntimeError("ImageRouter model catalog response did not contain a model list.")
        entries = []
        for model in models[:IMAGEROUTER_CATALOG_LIMIT]:
            if not isinstance(model, dict) or not str(model.get("id") or "").strip():
                continue
            model_id = str(model["id"]).strip()
            architecture = model.get("architecture") if isinstance(model.get("architecture"), dict) else {}
            inputs = {str(x).lower() for x in (architecture.get("input_modalities") or [])}
            outputs = {str(x).lower() for x in (architecture.get("output_modalities") or [])}
            metadata = {
                "provider": model_id.split("/", 1)[0] if "/" in model_id else "imagerouter",
                "aliases": model.get("aliases") or [],
                "input_modalities": sorted(inputs),
                "output_modalities": sorted(outputs),
                "supported_parameters": model.get("supported_parameters") if isinstance(model.get("supported_parameters"), list) else [],
                "parameters": model.get("parameters") or {},
                "pricing": model.get("pricing") or {},
                "context_length": model.get("context_length"),
            }
            created = model.get("created")
            try:
                created = float(created) if created is not None else None
            except (TypeError, ValueError):
                created = None
            capabilities = []
            if "text" in outputs:
                capabilities.extend(("chat", "responses"))
            if "image" in outputs:
                capabilities.append("images.generate")
                if "image" in inputs:
                    capabilities.append("images.edit")
            if "video" in outputs:
                capabilities.append("video.generate")
            for capability in capabilities:
                entries.append({"model": model_id, "capability": capability, "task": capability,
                    "status": "live", "provider_mappings": [metadata], "model_created_at": created})
        if not entries:
            raise RuntimeError("ImageRouter returned no models with supported text, image, or video modalities.")
        IMAGEROUTER_CATALOG_CACHE[key_fingerprint] = {"fetched_at": _ir_time.time(), "entries": entries}
        _ir_logging.getLogger("tank.imagerouter").info("IMAGEROUTER CATALOG REFRESHED models=%s entries=%s", len(models), len(entries))
        return entries

