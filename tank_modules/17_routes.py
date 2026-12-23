# =============================================================================
# THREE ROUTES
# =============================================================================
from control_plane.router import CAPABILITY_PATHS, RouterContext, routing_prompt_text
from image_repair import ImagePreflightError
import hashlib


def image_auto_edit_enabled(controls):
    if "auto_edit_route" in controls:
        return controls["auto_edit_route"]
    return tank_dashboard.operational_settings()["values"]["auto_edit_route"]


def enforce_tank_rate_limit(request, *, image=False):
    """Database-backed per-account limits shared by every worker process."""
    if getattr(request.state, "tank_api_rate_checked", False):
        return
    if not request_uses_router_key(request):
        return
    user = tank_control_plane.router.authenticate(request)
    values = tank_dashboard.operational_settings().get("values", {})
    identity = hashlib.sha256(("tank-user:" + str(user["id"])).encode("utf-8")).hexdigest()
    checks = [("api", values.get("api_rate_limit_count", 120), values.get("api_rate_limit_window_seconds", 60))]
    # Image output budgets are reserved after resolving the upstream and its parameters.
    checks.extend(getattr(request.state, "tank_rate_limits", []) or [])
    for scope, count, window in checks:
        retry = tank_control_plane.database.consume_request_rate_limit(identity, scope, int(count or 0), int(window or 60))
        if retry:
            raise HTTPException(
                status_code=429,
                detail={"error": {"code": "rate_limit_exceeded", "type": "rate_limit_error",
                                  "message": f"Tank account request limit reached ({scope}). Retry after {retry} seconds.",
                                  "retry_after_seconds": retry}},
                headers={"Retry-After": str(retry)},
            )
    request.state.tank_api_rate_checked = True


def markdown_error_message(provider: str, endpoint: str, exc: Exception) -> str:
    return (
        f"### Provider error: {provider}\n\n"
        f"**Endpoint:** `{endpoint}`  \n"
        f"**Proxy version:** `{VERSION}`\n\n"
        "```text\n"
        f"{str(exc)}\n"
        "```"
    )


def error_status_and_code(exc: Exception):
    text = str(exc or "").lower()
    if "generation fallback blocked" in text:
        return 409, "generation_fallback_blocked", "invalid_request_error"
    if "duplicate edit blocked" in text:
        return 409, "duplicate_edit_blocked", "invalid_request_error"
    if isinstance(exc, TimeoutError) or "timed out" in text or "timeout" in text:
        return 504, "provider_timeout", "provider_error"
    if isinstance(exc, PermissionError):
        return 401, "authentication_error", "authentication_error"
    if re.search(r"unauthori[sz]ed|invalid api key|authentication|forbidden|http 401|http 403", text):
        return 401, "authentication_error", "authentication_error"
    if re.search(r"rate.?limit|too many requests|http 429", text):
        return 429, "rate_limit_exceeded", "rate_limit_error"
    if re.search(r"prompt.*too long|maximum.*prompt|token.*limit|context.*length|max(?:imum)?[_ ]length", text):
        return 400, "prompt_too_long", "invalid_request_error"
    if re.search(
        r"contentmoderationerror|content moderation|flagged for:|flagged as sensitive|"
        r"content[_ ]policy|\(e005\)",
        text,
    ):
        return 422, "content_moderation_error", "invalid_request_error"
    if re.search(r"image delivery|no readable source image|source image data was sent|zero input images|no source image", text):
        return 422, "image_delivery_failed", "invalid_request_error"
    if isinstance(exc, ValueError):
        return 400, "invalid_request", "invalid_request_error"
    return 502, "provider_error", "provider_error"


def openai_error_response(provider: str, endpoint: str, exc: Exception, status_code: int = None) -> JSONResponse:
    if isinstance(exc,ImagePreflightError):
        return JSONResponse(exc.detail,status_code=exc.status_code,headers=exc.headers)
    if isinstance(exc,HTTPException) and isinstance(exc.detail,dict) and exc.detail.get("error",{}).get("code") in {"media_rate_limit","key_abuse_lock","invalid_api_key","read_only_key","model_not_allowed"}:
        return JSONResponse(exc.detail,status_code=exc.status_code,headers=exc.headers)
    detected_status, code, error_type = error_status_and_code(exc)
    local_status = getattr(exc, "status_code", None)
    if isinstance(local_status, int) and 400 <= local_status <= 599:
        detected_status = local_status
    status_code = int(status_code or detected_status)
    markdown = markdown_error_message(provider, endpoint, exc)
    return JSONResponse(
        status_code=status_code,
        content={
            "error": {
                "message": markdown,
                "type": error_type,
                "param": None,
                "code": code,
            },
            "detail": markdown,
            "message": markdown,
            "proxy_version": VERSION,
            "provider": provider,
            "endpoint": endpoint,
        },
        headers={
            "X-Tank-Proxy-Version": VERSION,
            "X-Tank-Error-Code": code,
        },
    )


def openai_model_list(provider_slug: str = "", capability: str = "", imagerouter_catalog=None) -> Dict[str, Any]:
    normalized_provider = "huggingface" if provider_slug == "hf" else provider_slug
    profiles = tank_dashboard.route_profiles(provider=normalized_provider, capability=capability)
    capability_paths = {
        "images.generate": "/images/generations",
        "images.edit": "/images/edits",
        "audio.speech": "/audio/speech",
        "audio.transcribe": "/audio/transcriptions",
        "audio.translate": "/audio/translations",
        "video.generate": "/videos/generations",
        "video.edit": "/videos/edits",
        "chat": "/chat/completions",
        "responses": "/responses",
        "completions": "/completions",
        "embeddings": "/embeddings",
    }
    data = []
    seen = set()
    for profile in profiles:
        alias = profile["alias"] if normalized_provider else f"{profile['provider']}:{profile['alias']}"
        controls = dict(profile.get("controls") or {})
        provider_params = dict(profile.get("provider_params") or {})
        query_parameters = dict(controls)
        query_parameters.update(provider_params)
        stored_image_key = (
            profile.get("image_key")
            or query_parameters.get("imgkey")
            or query_parameters.get("image_key")
            or query_parameters.get("imagekey")
        )
        for legacy_image_key in ("imgkey", "image_key", "imagekey"):
            query_parameters.pop(legacy_image_key, None)
        if profile.get("capability") == "images.edit" and stored_image_key:
            query_parameters["imgkey"] = stored_image_key
        public_query = {}
        if "imgkey" in query_parameters:
            public_query["imgkey"] = query_parameters["imgkey"]
        payload_params = {
            key: value for key, value in query_parameters.items()
            if key != "imgkey" and value is not None
        }
        if payload_params:
            public_query["params"] = json.dumps(payload_params, ensure_ascii=True, separators=(",", ":"))
        encoded_query = urlencode(public_query)
        item = {
            "id": alias,
            "object": "model",
            "created": int(float(profile.get("created_at") or 0)),
            "owned_by": profile["provider"],
            "provider": profile["provider"],
            "provider_base_path": f"/{profile['provider']}/v1",
            "capability_path": capability_paths.get(profile["capability"], ""),
            "provider_model": profile["model"],
            "capability": profile["capability"],
            "endpoint": profile["endpoint"],
            "profile_id": profile["profile_id"],
            "profile_alias": profile["alias"],
            "image_key": profile.get("image_key") or "",
            "transport": profile.get("transport") or "",
            "controls": controls,
            "provider_params": provider_params,
            "query_parameters": query_parameters,
            "public_query_parameters": public_query,
            "query_string": encoded_query,
            "success_count": int(profile.get("success_count") or 0),
            "updated_at": int(float(profile.get("updated_at") or 0)),
            "source": "successful_route",
        }
        data.append(item)
        seen.add((item["id"], item["capability"]))

    if normalized_provider in ("", "huggingface"):
        catalog = tank_dashboard.provider_catalog(
            provider="huggingface",
            capability=capability,
        )
        for entry in catalog:
            model_id = entry["model"] if normalized_provider else f"huggingface:{entry['model']}"
            key = (model_id, entry["capability"])
            if key in seen:
                continue
            data.append({
                "id": model_id,
                "object": "model",
                "created": int(float(entry.get("model_created_at") or 0)),
                "owned_by": "huggingface",
                "provider": "huggingface",
                "provider_base_path": "/huggingface/v1",
                "capability_path": capability_paths.get(entry["capability"], ""),
                "provider_model": entry["model"],
                "capability": entry["capability"],
                "endpoint": capability_paths.get(entry["capability"], "").rsplit("/", 1)[-1],
                "task": entry["task"],
                "inference_providers": [
                    mapping.get("provider") for mapping in entry.get("provider_mappings", [])
                    if mapping.get("provider")
                ],
                "source": "huggingface_hub",
            })
            seen.add(key)
    if normalized_provider == "imagerouter":
        catalog = [entry for entry in (imagerouter_catalog or []) if not capability or entry.get("capability") == capability]
        for entry in catalog:
            model_id = entry["model"]
            key = (model_id, entry["capability"])
            if key in seen:
                continue
            metadata = (entry.get("provider_mappings") or [{}])[0]
            data.append({
                "id": model_id,
                "object": "model",
                "created": int(float(entry.get("model_created_at") or 0)),
                "owned_by": "imagerouter",
                "provider": "imagerouter",
                "provider_base_path": "/imagerouter/v1",
                "provider_model": model_id,
                "capability": entry["capability"],
                "capability_path": capability_paths.get(entry["capability"], ""),
                "endpoint": capability_paths.get(entry["capability"], "").rsplit("/", 1)[-1],
                "capabilities": [entry["capability"]],
                "input_modalities": metadata.get("input_modalities", []),
                "output_modalities": metadata.get("output_modalities", []),
                "supported_parameters": metadata.get("supported_parameters", []),
                "parameters": metadata.get("parameters", {}),
                "pricing": metadata.get("pricing", {}),
                "context_length": metadata.get("context_length"),
                "aliases": metadata.get("aliases", []),
                "source": "imagerouter_api",
            })
            seen.add(key)
    # Merge catalog rows that describe the same model across capabilities.
    # Both collections must be initialized before catalog rows are folded in;
    # otherwise every unauthenticated /v1/models request raises NameError.
    by_id = {}
    merged_data = []
    for item in data:
        existing = by_id.get(item["id"])
        if existing and existing.get("source") == item.get("source") and item.get("source") in {"huggingface_hub", "imagerouter_api"}:
            capabilities = existing.setdefault("capabilities", [existing.get("capability")])
            if item.get("capability") not in capabilities:
                capabilities.append(item.get("capability"))
            paths = existing.setdefault("capability_paths", [existing.get("capability_path")])
            if item.get("capability_path") not in paths:
                paths.append(item.get("capability_path"))
            continue
        item.setdefault("capabilities", [item.get("capability")])
        item.setdefault("capability_paths", [item.get("capability_path")])
        by_id[item["id"]] = item
        merged_data.append(item)
    return {"object": "list", "data": merged_data}


def request_uses_router_key(request: Request) -> bool:
    authorization = request.headers.get("authorization", "").strip()
    token = authorization.split(None, 1)[1].strip() if authorization.lower().startswith("bearer ") else request.headers.get("x-api-key", "").strip()
    return token.startswith("tank_sk_")


def cloud_capability_for_tail(tail: str) -> str:
    normalized = "/" + str(tail or "").strip("/")
    return next(
        (name for name, path in CAPABILITY_PATHS.items() if path == normalized),
        "",
    )


async def cloud_router_models(request: Request):
    if not request_uses_router_key(request):
        return openai_error_response(
            "cloud-router",
            "models",
            PermissionError("A Tank router key is required."),
            status_code=401,
        )
    try:
        return JSONResponse(tank_control_plane.router.cloud_models(request))
    except Exception as exc:
        return openai_error_response("cloud-router", "models", exc, status_code=401)


async def cloud_router_model(model_id: str, request: Request):
    if not request_uses_router_key(request):
        return openai_error_response(
            "cloud-router",
            "models",
            PermissionError("A Tank router key is required."),
            status_code=401,
        )
    try:
        return JSONResponse(tank_control_plane.router.cloud_model(request, model_id))
    except KeyError:
        return JSONResponse(
            status_code=404,
            content={"error": {"message": "Model profile not found", "type": "invalid_request_error"}},
        )
    except Exception as exc:
        return openai_error_response("cloud-router", "models", exc, status_code=401)


async def cloud_router_request(tail: str, request: Request):
    tail = str(tail or "").strip("/")
    if tail.startswith("v1/"):
        tail = tail[3:]
    capability = cloud_capability_for_tail(tail)
    if not capability:
        return JSONResponse(
            status_code=404,
            content={"error": {"message": "Unknown cloud v1 endpoint", "type": "invalid_request_error"}},
        )
    if not request_uses_router_key(request):
        return openai_error_response(
            "cloud-router",
            capability,
            PermissionError("A Tank router key is required."),
            status_code=401,
        )
    if tail.strip("/") != "models":
        model_id = await tank_control_plane.request_model(request)
        if model_id:
            try:
                tank_control_plane.router.cloud_model(request, model_id)
            except KeyError:
                return JSONResponse(status_code=404, content={"error": {"message": "Model is not enabled for the cloud-only endpoint.", "type": "invalid_request_error", "code": "model_not_exposed"}})
    if request.method.upper() == "GET" and capability == "images.edit" and not await request.body():
        return JSONResponse({
            "ok": True,
            "endpoint": f"/cloud/v1/{str(tail).strip('/')}",
            "accepted_methods": ["POST", "GET_WITH_BODY"],
            "message": "Submit an OpenAI image-edit payload with POST or a body-bearing GET.",
        })
    try:
        if capability == "images.generate":
            result = await run_global_profile_request("create", request)
        elif capability == "images.edit":
            result = await run_global_profile_request("edit", request)
        elif capability == "audio.speech":
            result = await run_global_audio_profile_request("speech", request)
        elif capability == "audio.transcribe":
            result = await run_global_audio_profile_request("transcription", request)
        elif capability == "audio.translate":
            result = await run_global_audio_profile_request("translation", request)
        else:
            result = await tank_control_plane.generic_global(request, capability)
        return result if isinstance(result, Response) else JSONResponse(result)
    except Exception as exc:
        logger.error("TRACEBACK cloud %s:\n%s", capability, traceback.format_exc())
        return openai_error_response("cloud-router", capability, exc)


@app.get("/cloud/v1/models")
@app.get("/proxy/v1/models")
@app.get("/api/cloud/models")
@app.get("/api/cloud/v1/models")
async def cloud_models(request: Request):
    return await cloud_router_models(request)


@app.get("/cloud/v1/models/{model_id:path}")
@app.get("/proxy/v1/models/{model_id:path}")
@app.get("/api/cloud/models/{model_id:path}")
@app.get("/api/cloud/v1/models/{model_id:path}")
async def cloud_model(model_id: str, request: Request):
    return await cloud_router_model(model_id, request)


@app.api_route(
    "/cloud/v1/{tail:path}",
    methods=["GET", "POST", "PUT", "PATCH", "DELETE"],
)
@app.api_route(
    "/proxy/v1/{tail:path}",
    methods=["GET", "POST", "PUT", "PATCH", "DELETE"],
)
@app.api_route(
    "/api/cloud/{tail:path}",
    methods=["GET", "POST", "PUT", "PATCH", "DELETE"],
)
@app.api_route(
    "/api/cloud/v1/{tail:path}",
    methods=["GET", "POST", "PUT", "PATCH", "DELETE"],
)
async def cloud_v1(tail: str, request: Request):
    return await cloud_router_request(tail, request)


_hf_background_catalog = None
_hf_catalog_last_started = 0.0

def refresh_public_hf_catalog_later():
    global _hf_background_catalog, _hf_catalog_last_started
    now = time.monotonic()
    if (_hf_background_catalog and not _hf_background_catalog.done()) or now-_hf_catalog_last_started<300:
        return
    _hf_catalog_last_started = now
    async def refresh():
        try:
            await ensure_huggingface_catalog()
        except Exception:
            logger.warning("Public Hugging Face catalog refresh unavailable")
    _hf_background_catalog = asyncio.create_task(refresh())


@app.get("/api/v1/models")
@app.get("/api/models")
@app.get("/v1/models")
async def global_models(request: Request, capability: str = "", refresh: bool = False):
    if request_uses_router_key(request):
        try:
            return JSONResponse(await asyncio.to_thread(tank_control_plane.router.models,request))
        except Exception as exc:
            return openai_error_response("router", "models", exc, status_code=401)
    if refresh:
        try:
            await asyncio.wait_for(ensure_huggingface_catalog(force=True),timeout=8)
        except Exception:
            logger.warning("Hugging Face refresh did not complete; serving the stored model list")
    else:
        refresh_public_hf_catalog_later()
    catalog = await asyncio.to_thread(openai_model_list,capability=capability)
    hidden = tank_control_plane.database.catalog_hidden()
    catalog["data"].extend(m for m in tank_control_plane.router.shared_local_models()
                           if not capability or capability in m.get("capabilities", []))
    catalog["data"] = [m for m in catalog["data"] if m["id"] not in hidden]
    return JSONResponse(catalog)


@app.get("/{provider_slug}/v1/models")
async def provider_models(provider_slug: str, request: Request, capability: str = "", refresh: bool = False):
    if request_uses_router_key(request):
        listing=tank_control_plane.router.models(request)
        if provider_slug.casefold()!="api":
            provider="huggingface" if provider_slug=="hf" else provider_slug.casefold()
            listing["data"]=[r for r in listing["data"] if r.get("provider")==provider or r.get("owned_by")==provider]
        return JSONResponse(listing)
    if provider_slug.lower() in ("huggingface", "hf"):
        try:
            await ensure_huggingface_catalog(request, force=refresh)
        except Exception as exc:
            logger.warning("Hugging Face model list refresh failed: %s", exc)
    elif provider_slug.lower() == "imagerouter":
        try:
            catalog = await ensure_imagerouter_catalog(request, force=refresh)
        except Exception as exc:
            return openai_error_response("imagerouter", "models", exc)
        return JSONResponse(openai_model_list(provider_slug.lower(), capability=capability, imagerouter_catalog=catalog))
    return JSONResponse(openai_model_list(provider_slug.lower(), capability=capability))


@app.get("/v1/models/{model_id:path}")
async def global_model(model_id: str, request: Request):
    if request_uses_router_key(request):
        try:
            return JSONResponse(tank_control_plane.router.model(request, model_id))
        except KeyError:
            return JSONResponse(status_code=404, content={"error": {"message": "Model profile not found", "type": "invalid_request_error"}})
        except Exception as exc:
            return openai_error_response("router", "models", exc, status_code=401)
    provider_slug, separator, alias = model_id.partition(":")
    profile = tank_dashboard.resolve_route_profile(provider_slug, alias) if separator else None
    catalog = tank_dashboard.resolve_provider_catalog(provider_slug, alias) if separator else None
    if not profile and not catalog:
        return JSONResponse(status_code=404, content={"error": {"message": "Model profile not found", "type": "invalid_request_error"}})
    item = next((item for item in openai_model_list().get("data", []) if item.get("id") == model_id), None)
    return JSONResponse(item or {"error": {"message": "Model profile not found"}})


@app.get("/{provider_slug}/v1/models/{model_id:path}")
async def provider_model(provider_slug: str, model_id: str, request: Request):
    if request_uses_router_key(request):
        try:
            item=tank_control_plane.router.model(request,model_id)
            provider="huggingface" if provider_slug=="hf" else provider_slug.casefold()
            if provider!="api" and provider not in {item.get("provider"),item.get("owned_by")}:
                raise KeyError("Model unavailable")
            return JSONResponse(item)
        except KeyError:
            return JSONResponse(status_code=404,content={"error":{"message":"Model not found."}})
    normalized_provider = "huggingface" if provider_slug == "hf" else provider_slug
    profile = tank_dashboard.resolve_route_profile(normalized_provider, model_id)
    catalog = tank_dashboard.resolve_provider_catalog(normalized_provider, model_id)
    if not profile and not catalog:
        return JSONResponse(status_code=404, content={"error": {"message": "Model profile not found", "type": "invalid_request_error"}})
    item = next((item for item in openai_model_list(normalized_provider).get("data", []) if item.get("id") == model_id), None)
    return JSONResponse(item or {"error": {"message": "Model profile not found"}})


def resolve_unqualified_global_profile(model_id: str, capability: str):
    """Resolve a raw saved provider model used by ordinary OpenAI clients.

    ``GET /v1/models`` advertises ``provider:alias`` values, but several
    clients send the saved provider model verbatim, especially for multipart
    image edits.  Permit that only when it identifies exactly one enabled
    profile for the requested capability; ambiguity remains a hard error.
    """
    requested = str(model_id or "").strip()
    if not requested:
        return None
    matches = [
        profile
        for profile in tank_dashboard.route_profiles(capability=capability)
        if requested in (str(profile.get("alias") or ""), str(profile.get("model") or ""))
    ]
    if len(matches) == 1:
        return matches[0]
    if len(matches) > 1:
        options = ", ".join(
            f"{profile.get('provider')}:{profile.get('alias')}"
            for profile in matches
        )
        raise ValueError(
            f"Model '{requested}' matches multiple saved {capability} profiles: {options}. "
            "Select the provider-qualified model from GET /v1/models."
        )
    return None


async def run_global_profile_request(mode: str, request: Request):
    parsed = await parse_request_fastapi(request)
    json_data, form_data, files_data = parsed
    query_controls = parse_query_controls(request.query_params)
    normalize_attached_images(json_data, form_data)
    tank_key = request_uses_router_key(request)
    if not tank_key and mode in ("create", "generation") and image_auto_edit_enabled(query_controls) and request_has_source_image(
        json_data, form_data, files_data, query_controls
    ):
        logger.warning(
            "GLOBAL IMAGE ROUTE LOCK requested_mode=%s effective_mode=edit "
            "reason=source_image_detected.",
            mode,
        )
        mode = "edit"
    global_alias = payload_value("model", json_data, form_data) or payload_value("modelId", json_data, form_data)
    if tank_key:
        capability = capability_for_mode(mode)

        def has_image(image_key=None):
            controls = {**query_controls, "image_key":image_key} if image_key else query_controls
            return request_has_source_image(json_data,form_data,files_data,controls)

        context = await tank_control_plane.router.resolve_request(
            request, str(global_alias or ""), capability,
            prompt_text=routing_prompt_text({"prompt": payload_value("prompt", json_data, form_data, "")}),
            image_source=has_image,
            auto_edit=image_auto_edit_enabled(query_controls),
        )
        capability = getattr(request.state,"tank_image_effective_capability",capability)
        if capability == "images.edit":
            mode = "edit"
            source_key = getattr(request.state,"tank_source_image_key",None)
            if source_key and source_key not in IMAGE_KEYS:
                attachment_fields = json_data if source_key in json_data else form_data
                attachment_fields["images"] = attachment_fields[source_key]
        request.state.tank_media_guard = bool(context.profile.get("media_guard_enabled", 1))
        request.state.tank_model_imb_disabled = not bool(context.profile.get("imb_enabled", 1))
        enforce_tank_rate_limit(request, image=True)
        settings = tank_dashboard.operational_settings()["values"]
        enabled = query_controls.get("image_route_fallback",context.query_controls.get("image_route_fallback",settings["image_route_fallback"]))
        repair_enabled = settings["technical_repair_enabled"] or context.query_controls.get("technical_repair") is True
        if repair_enabled:
            enabled = True
        attempts = query_controls.get("image_route_attempts",context.query_controls.get("image_route_attempts",
            settings["repair_preflight_attempts"] if repair_enabled else settings["image_route_attempts"]))
        candidates = list(getattr(request.state,"tank_image_route_candidates",[])) if enabled else []
        original_model = global_alias
        choices = [context.profile,*candidates[:max(0,min(6,int(attempts))-1)]]
        for index, candidate in enumerate(choices):
            if index:
                context = RouterContext(user=context.user,profile=candidate,database=context.database)
            try:
                if context.driver not in ("wavespeed","replicate","venice","huggingface","custom"):
                    if json_data:
                        request.state.tank_prepared_payload = dict(json_data)
                    return await tank_control_plane.forward_budgeted(request,context,capability)
                data = dict(json_data)
                form = dict(form_data)
                if "model" in data or not form:
                    data["model"] = context.provider_model
                else:
                    form["model"] = context.provider_model
                request.state.tank_provider = context.provider
                request.state.tank_model = context.provider_model
                request.state.tank_media_guard = bool(candidate.get("media_guard_enabled",1))
                request.state.tank_owned_image_route = True
                request.state.tank_image_contract_owner = "images.contract:" + str(candidate.get("id") or "")
                controls = {**context.query_controls,**{key:value for key,value in query_controls.items()
                            if key in ("image_contract_repair","image_prompt_vision","prompt_enhancement_enabled","image_ack_mode")}}
                if context.profile.get("image_key") and "image_key" not in query_controls:
                    controls["image_key"] = context.profile["image_key"]
                return await run_request(
                    context.provider,mode,request,query_controls_override=controls,
                    parsed_request=(data,form,files_data),provider_token_override=context.provider_secret)
            except ImagePreflightError:
                if index+1 >= len(choices):
                    raise
                logger.info("Trying configured image fallback before paid submission model=%s", original_model)
    provider_slug, separator, provider_alias = str(global_alias or "").partition(":")
    route_profile = tank_dashboard.resolve_route_profile(
        provider_slug, provider_alias, capability_for_mode(mode)
    ) if separator else None
    catalog_profile = tank_dashboard.resolve_provider_catalog(
        provider_slug, provider_alias, capability_for_mode(mode)
    ) if separator else None
    if not separator:
        matched_profile = resolve_unqualified_global_profile(
            str(global_alias or ""), capability_for_mode(mode)
        )
        if matched_profile:
            provider_slug = str(matched_profile["provider"])
            provider_alias = str(matched_profile["alias"])
            if "model" in json_data or not form_data:
                json_data["model"] = provider_alias
            else:
                form_data["model"] = provider_alias
            logger.info(
                "GLOBAL MODEL AUTO-RESOLVED requested_model=%s provider=%s alias=%s "
                "capability=%s.",
                global_alias,
                provider_slug,
                provider_alias,
                capability_for_mode(mode),
            )
            return await run_request(provider_slug, mode, request, parsed_request=parsed)
    # v15.32: an explicit provider is sufficient for first-call discovery.
    # A saved profile is an optimization, not a prerequisite for passthrough.
    if not separator or (provider_slug not in PROVIDER_IMAGE_CALLERS and provider_slug != "hf"):
        provider_slug = str(request.headers.get("x-tank-provider") or "").strip().lower()
        provider_alias = str(global_alias or "").strip()
    provider_slug = "huggingface" if provider_slug == "hf" else provider_slug
    if provider_slug not in PROVIDER_IMAGE_CALLERS or not provider_alias:
        raise ValueError(
            "The global image endpoint cannot determine the provider for this model. "
            "Use /wavespeed/v1/images/edits (or your provider slug), send "
            "model='wavespeed:your-model-id', or set X-Tank-Provider. "
            "A saved catalog entry is not required. Check that your reverse proxy preserves the provider slug."
        )
    if "model" in json_data or not form_data:
        json_data["model"] = provider_alias
    else:
        form_data["model"] = provider_alias
    return await run_request(provider_slug, mode, request, parsed_request=parsed)


async def run_global_audio_profile_request(mode: str, request: Request):
    parsed = await parse_request_fastapi(request)
    json_data, form_data, _ = parsed
    global_model = payload_value("model", json_data, form_data) or payload_value("modelId", json_data, form_data)
    if request_uses_router_key(request):
        capability = capability_for_mode(mode)
        context = await tank_control_plane.router.resolve_request(
            request, str(global_model or ""), capability,
            prompt_text=routing_prompt_text({"prompt": payload_value("prompt", json_data, form_data, "")}),
        )
        enforce_tank_rate_limit(request)
        if context.driver not in ("wavespeed", "replicate", "venice", "huggingface"):
            return await tank_control_plane.generic_global(request, capability)
        if "model" in json_data or not form_data:
            json_data["model"] = context.provider_model
        else:
            form_data["model"] = context.provider_model
        return await run_audio_request(
            context.provider,
            mode,
            request,
            parsed_request=parsed,
            provider_token_override=context.provider_secret,
        )
    provider_slug, separator, provider_model = str(global_model or "").partition(":")
    route_profile = tank_dashboard.resolve_route_profile(
        provider_slug, provider_model, capability_for_mode(mode)
    ) if separator else None
    catalog_profile = tank_dashboard.resolve_provider_catalog(
        provider_slug, provider_model, capability_for_mode(mode)
    ) if separator else None
    if not separator or not (route_profile or catalog_profile):
        raise ValueError(
            "Global /v1 audio requests require a model ID from GET /v1/models, formatted provider:model."
        )
    if "model" in json_data or not form_data:
        json_data["model"] = provider_model
    else:
        form_data["model"] = provider_model
    return await run_audio_request(provider_slug, mode, request, parsed_request=parsed)


async def run_control_plane_playground(
    user: Dict[str, Any], owner_user_id: int, profile_id: Optional[Any], request: Request,
):
    """Run either a saved profile or an unsaved provider-route draft.

    Drafts deliberately use the provider account secret only inside this
    server-side request. The browser never receives that credential and the
    draft does not become a public model until the user saves it separately.
    """
    try:
        payload = await request.json()
    except (json.JSONDecodeError, UnicodeDecodeError) as exc:
        raise HTTPException(status_code=400, detail="Playground payload must be valid JSON.") from exc
    if not isinstance(payload, dict):
        raise HTTPException(status_code=400, detail="Playground payload must be a JSON object.")

    route_draft = payload.pop("_playground_route", None)
    requested_capability = str(payload.pop("_playground_capability",""))
    db = tank_control_plane.database
    selected_key=request.query_params.get("key_id")
    if selected_key is not None and not profile_id:
        raise HTTPException(422,"Provider drafts use a provider credential. Select a saved model to test a router key.")
    def playground_key(model):
        try:
            return tank_control_plane.model_access.playground_credentials(owner_user_id,model,selected_key)
        except ValueError as exc:
            raise HTTPException(403,str(exc)) from exc
    draft_context = None
    router_key = ""
    capability = requested_capability
    log_provider = "router"
    query_pairs = []
    if isinstance(profile_id,str) and profile_id.startswith("catalog:"):
        model=profile_id.split(":",1)[1]
        entry=next((m for m in tank_control_plane.router.assignable_catalog(owner_user_id) if m["id"]==model),None)
        if not entry or capability not in entry.get("capabilities",[]):
            raise HTTPException(422,"Choose a published model and supported operation.")
        if capability=="vision":
            from control_plane.router import _has_vision_input
            if not _has_vision_input(payload.get("messages")):
                raise HTTPException(422,"Attach an image to test vision.")
            capability="chat"
        if capability not in CAPABILITY_PATHS:
            raise HTTPException(422,"Unsupported catalog operation.")
        router_key=playground_key(model)
        payload["model"]=model
        transport_path="/v1"+CAPABILITY_PATHS[capability]
        headers={"Authorization":"Bearer "+router_key,"Content-Type":"application/json","X-Tank-Playground":"1"}
    elif profile_id == "local-decisions":
        from local_decisions import MODEL_ID
        capability = "decisions"
        payload["model"] = MODEL_ID
        transport_path = "/v1/decisions"
        router_key=playground_key(MODEL_ID)
        headers = {"Authorization":"Bearer " + router_key,
                   "Content-Type":"application/json", "X-Tank-Playground":"1"}
    elif profile_id == "local-embedding":
        local_embeddings = getattr(tank_control_plane, "local_embeddings", None)
        if local_embeddings is None:
            raise HTTPException(status_code=503, detail="The local embedding worker is not ready.")
        try:
            router_key = playground_key(local_embeddings.MODEL_ID)
        except ValueError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        payload["model"] = local_embeddings.MODEL_ID
        transport_path = "/v1/embeddings"
        headers = {
            "Authorization": f"Bearer {router_key}",
            "Content-Type": "application/json",
            "X-Tank-Playground": "1",
        }
    elif isinstance(profile_id, str) and profile_id.startswith("local-audio:"):
        local_audio = getattr(tank_control_plane, "local_audio", None)
        model = profile_id.split(":", 1)[1].strip()
        transcription_models = {"moonshine-en", "faster-whisper", "local-whisper"}
        if local_audio is None or not model:
            raise HTTPException(status_code=503, detail="The selected local audio model is not ready.")
        try:
            router_key = playground_key(model)
        except ValueError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        capability = "audio.transcribe" if model in transcription_models else "audio.speech"
        payload["model"] = model
        transport_path = f"/v1{CAPABILITY_PATHS[capability]}"
        headers = {
            "Authorization": f"Bearer {router_key}",
            "Content-Type": "application/json",
            "X-Tank-Playground": "1",
        }
    elif isinstance(profile_id,str) and profile_id.startswith("router:"):
        tree = next((item for item in db.list_model_routers(owner_user_id)
                     if "router:"+str(item["id"])==profile_id and item["enabled"]),None)
        if not tree:
            raise HTTPException(404,"Router model not found.")
        if requested_capability=="vision" and "vision" in tree["bindings"]:
            from control_plane.router import _has_vision_input
            if not _has_vision_input(payload.get("messages")):
                raise HTTPException(422,"Attach an image to test vision.")
            requested_capability=capability="chat"
        elif requested_capability not in CAPABILITY_PATHS or requested_capability not in tree["bindings"]:
            raise HTTPException(422,"Choose an operation bound to this router model.")
        payload["model"] = tree["public_id"]
        transport_path = "/v1"+CAPABILITY_PATHS[requested_capability]
        router_key = playground_key(tree["public_id"])
        headers = {"Authorization":"Bearer "+router_key,"Content-Type":"application/json","X-Tank-Playground":"1"}
    elif profile_id:
        profile = next(
            (item for item in tank_control_plane.database.list_model_profiles(owner_user_id)
             if int(item.get("id") or 0) == int(profile_id)),
            None,
        )
        if not profile:
            raise HTTPException(status_code=404, detail="Saved model profile was not found for this account.")
        capability = str(profile.get("capability") or "")
        if requested_capability=="vision":
            from control_plane.router import _has_vision_input
            if not profile.get("query_controls",{}).get("vision_input") or not _has_vision_input(payload.get("messages")):
                raise HTTPException(422,"Choose a vision model and attach an image.")
            capability="chat"
        endpoint = CAPABILITY_PATHS.get(capability)
        if not endpoint:
            raise HTTPException(status_code=400, detail=f"Unsupported playground capability '{capability}'.")
        try:
            router_key = playground_key(profile["public_id"])
        except ValueError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        payload["model"] = str(profile["public_id"])
        log_provider = profile["provider_slug"]
        transport_path = f"/v1{endpoint}"
        headers = {
            "Authorization": f"Bearer {router_key}",
            "Content-Type": "application/json",
            "X-Tank-Playground": "1",
        }
    else:
        if not isinstance(route_draft, dict):
            raise HTTPException(status_code=400, detail="Choose a saved profile or provide a draft provider route.")
        capability = str(route_draft.get("capability") or "").strip().lower()
        endpoint = str(route_draft.get("endpoint_path") or CAPABILITY_PATHS.get(capability) or "").strip()
        if capability not in CAPABILITY_PATHS or not endpoint:
            raise HTTPException(status_code=400, detail=f"Unsupported playground capability '{capability}'.")
        try:
            account_id = int(route_draft.get("provider_account_id") or 0)
            if account_id:
                account, provider_secret = tank_control_plane.database.provider_account_secret(
                    account_id, owner_user_id,
                )
            else:
                definition = tank_control_plane.database.get_provider_definition(
                    str(route_draft.get("provider_slug") or "").strip()
                )
                if not definition.get("enabled"):
                    raise ValueError("This provider is disabled.")
                provider_secret = str(route_draft.get("temporary_key") or "").strip()
                if not provider_secret:
                    raise ValueError("Enter a request-only key or select a saved account.")
                account = {"provider_slug": definition["slug"]}
        except (KeyError, TypeError, ValueError) as exc:
            raise HTTPException(status_code=400, detail=f"Select an enabled provider account: {exc}") from exc
        provider_model = str(route_draft.get("provider_model") or "").strip()
        if not provider_model:
            raise HTTPException(status_code=400, detail="Provider model is required for a draft route.")
        payload["model"] = provider_model
        image_key = str(route_draft.get("image_key") or "").strip()
        if capability == "images.edit" and image_key:
            query_pairs.append(("imgkey", image_key))
        controls = route_draft.get("query_controls") or {}
        if not isinstance(controls, dict):
            raise HTTPException(status_code=400, detail="Query controls must be a JSON object.")
        provider_params = route_draft.get("provider_params") or {}
        if not isinstance(provider_params, dict):
            raise HTTPException(status_code=400, detail="Provider parameters must be a JSON object.")
        for key, value in controls.items():
            if key in ("image_key", "provider_params"):
                continue
            if value is not None:
                query_pairs.append((str(key), json.dumps(value) if isinstance(value, (dict, list)) else str(value)))
        merged_params = dict(provider_params)
        control_params = controls.get("provider_params")
        if isinstance(control_params, dict):
            merged_params = {**control_params, **merged_params}
        if merged_params:
            query_pairs.append(("params", json.dumps(merged_params, separators=(",", ":"))))
        log_provider = account["provider_slug"]
        if account.get("driver") == "openai_compatible":
            from control_plane.router import RouterContext
            draft_context = RouterContext(user={**user,"id":owner_user_id},profile={
                "provider_slug":account["provider_slug"],"driver":account["driver"],
                "provider_model":provider_model,"provider_secret":provider_secret,
                "account_config":account.get("config") or {},"base_url":account.get("base_url") or "",
                "endpoint_path":endpoint,"provider_params":merged_params,
                "query_controls":controls,"image_key":image_key,"capability":capability,
            },database=db)
        transport_path = f"/{str(account['provider_slug']).strip('/')}/v1/{endpoint.lstrip('/')}"
        headers = {
            "Authorization": f"Bearer {provider_secret}",
            "Content-Type": "application/json",
            "X-Tank-Playground": "1",
        }

    multipart = {}
    audio_file = payload.get("file")
    if capability in {"audio.transcribe", "audio.translate"} and isinstance(audio_file, str) and audio_file.startswith("data:"):
        import base64
        import mimetypes
        header, separator, encoded = audio_file.partition(",")
        if not separator or not header.endswith(";base64"):
            raise HTTPException(422,"Upload a valid audio file.")
        mime = header[5:-7]
        try:
            data = base64.b64decode(encoded,validate=True)
        except ValueError as exc:
            raise HTTPException(422,"Upload a valid audio file.") from exc
        fields = {key: value if isinstance(value,str) else json.dumps(value)
                  for key,value in payload.items() if key != "file"}
        multipart = {"data":fields, "files":{"file":("recording"+(mimetypes.guess_extension(mime) or ".wav"),data,mime)}}
        headers.pop("Content-Type",None)

    if draft_context:
        relay_request = request
        if multipart:
            encoded_request = httpx.Request("POST",str(request.url),**multipart)
            content = encoded_request.read()
            scope = dict(request.scope)
            scope["headers"] = [(key,value) for key,value in scope["headers"]
                                if key not in (b"content-type",b"content-length")]
            scope["headers"] += encoded_request.headers.raw
            scope["headers"] = [(key.lower(),value) for key,value in scope["headers"]]
            async def receive_upload():
                return {"type":"http.request","body":content,"more_body":False}
            relay_request = Request(scope,receive_upload)
        else:
            request.state.tank_prepared_payload = payload
        try:
            upstream = await tank_control_plane.forward_budgeted(relay_request,draft_context,capability)
            raw_body = getattr(upstream,"body",None)
            if raw_body is None:
                chunks = []
                async for chunk in upstream.body_iterator:
                    chunks.append(chunk if isinstance(chunk,bytes) else chunk.encode())
                raw_body = b"".join(chunks)
            response = httpx.Response(upstream.status_code,content=raw_body,headers=upstream.headers)
        except Exception as exc:
            failure = openai_error_response(log_provider,capability,exc)
            response = httpx.Response(failure.status_code,content=failure.body,headers=failure.headers)
    else:
        address = (request.client.host,request.client.port) if request.client else ("127.0.0.1",0)
        transport = httpx.ASGITransport(app=app,client=address)
        async with httpx.AsyncClient(transport=transport, trust_env=False, base_url="http://tank-playground") as client:
            response = await client.post(transport_path, params=query_pairs, headers=headers,
                                         **(multipart or {"json":payload}))
    playground_request_id = response.headers.get("x-request-id")
    if not playground_request_id:
        log_scope = {}
        if router_key:
            log_scope["token"] = router_key
        else:
            owner_keys = db.list_router_keys(owner_user_id)
            if owner_keys:
                log_scope["token"] = owner_keys[0]["key_suffix"]
        playground_request_id = tank_dashboard.record_request_started(request,log_provider,
            capability or "playground",
            {"model":payload.get("model"),**log_scope},payload,{}, {})
        try:
            outcome = response.json()
        except ValueError:
            outcome = {"content_type":response.headers.get("content-type"),"bytes":len(response.content)}
        if response.is_success:
            tank_dashboard.record_request_complete(playground_request_id,outcome)
        else:
            tank_dashboard.record_request_failed(playground_request_id,str(outcome)[:1800])
    request.state.tank_request_id = playground_request_id
    response_headers = {
        name: value for name, value in response.headers.items()
        if name.lower() in ("content-disposition", "x-tank-proxy-version", "x-tank-error-code",
                            "x-request-id", "x-receipt-token", "x-receipt-protocol")
    }
    response_headers.update({
        "x-request-id":playground_request_id,
        "Cache-Control": "no-store, no-cache, must-revalidate, max-age=0, private",
        "Pragma": "no-cache",
        "Expires": "0",
    })
    return Response(
        content=response.content,
        status_code=response.status_code,
        media_type=response.headers.get("content-type", "application/json").split(";", 1)[0],
        headers=response_headers,
    )


@app.post("/api/v1/images/generations")
@app.post("/v1/images/generations")
async def global_generations(request: Request):
    try:
        result = await run_global_profile_request("create", request)
        return result if isinstance(result, Response) else JSONResponse(result)
    except Exception as exc:
        logger.error("TRACEBACK global generations:\n%s", traceback.format_exc())
        return openai_error_response("saved-profile", "images.generations", exc)


@app.api_route("/api/v1/images/edits", methods=["GET", "POST"])
@app.api_route("/v1/images/edits", methods=["GET", "POST"])
async def global_edits(request: Request):
    if request.method.upper() == "GET" and not await request.body():
        return JSONResponse(content={
            "ok": True,
            "endpoint": "/v1/images/edits",
            "accepted_methods": ["POST", "GET_WITH_BODY"],
            "message": "Submit an OpenAI image-edit payload with POST or a body-bearing GET.",
        })
    try:
        result = await run_global_profile_request("edit", request)
        return result if isinstance(result, Response) else JSONResponse(result)
    except Exception as exc:
        logger.error("TRACEBACK global edits:\n%s", traceback.format_exc())
        return openai_error_response("saved-profile", "images.edits", exc)


@app.post("/{provider_slug}/v1/images/generations")
async def universal_generations(provider_slug: str, request: Request):
    if request_uses_router_key(request):
        return openai_error_response("router", "direct-provider", PermissionError("Use the standard or username API URL with a Tank key."), status_code=403)
    try:
        parsed = await parse_request_fastapi(request)
        json_data, form_data, files_data = parsed
        controls = parse_query_controls(request.query_params)
        direct_tail = "images/edits" if image_auto_edit_enabled(controls) and request_has_source_image(json_data, form_data, files_data, controls) else "images/generations"
        generic_response = await tank_control_plane.generic_direct(provider_slug.lower(), direct_tail, request)
        if generic_response is not None:
            return generic_response
        result = await run_request(provider_slug.lower(), "create", request, parsed_request=parsed)
        return result if isinstance(result, Response) else JSONResponse(result)
    except Exception as exc:
        logger.error("TRACEBACK %s generations:\n%s", provider_slug, traceback.format_exc())
        return openai_error_response(provider_slug, "images.generations", exc)


@app.api_route("/{provider_slug}/v1/images/edits", methods=["GET", "POST"])
async def universal_edits(provider_slug: str, request: Request):
    if request.method.upper() == "GET" and not await request.body():
        return JSONResponse(content={
            "ok": True,
            "provider": provider_slug.lower(),
            "endpoint": f"/{provider_slug}/v1/images/edits",
            "accepted_methods": ["POST", "GET_WITH_BODY"],
            "message": "Submit an OpenAI image-edit payload with POST or a body-bearing GET.",
        })
    if request.method.upper() == "GET":
        logger.warning(
            "CLIENT GET EDIT COMPAT provider=%s body_bytes=%s authorization=%s",
            provider_slug,
            len(await request.body()),
            "present" if request.headers.get("authorization") else "missing",
        )
    if request_uses_router_key(request):
        return openai_error_response("router", "direct-provider", PermissionError("Use the standard or username API URL with a Tank key."), status_code=403)
    try:
        generic_response = await tank_control_plane.generic_direct(provider_slug.lower(), "images/edits", request)
        if generic_response is not None:
            return generic_response
        result = await run_request(provider_slug.lower(), "edit", request)
        return result if isinstance(result, Response) else JSONResponse(result)
    except Exception as exc:
        logger.error("TRACEBACK %s edits:\n%s", provider_slug, traceback.format_exc())
        return openai_error_response(provider_slug, "images.edits", exc)


@app.post("/v1/audio/speech")
async def global_audio_speech(request: Request):
    try:
        local = await tank_control_plane.local_audio.maybe_handle(request, "speech")
        if local is not None: return local
        return await run_global_audio_profile_request("speech", request)
    except Exception as exc:
        logger.error("TRACEBACK global audio speech:\n%s", traceback.format_exc())
        return openai_error_response("saved-profile", "audio.speech", exc)


@app.post("/v1/audio/transcriptions")
async def global_audio_transcriptions(request: Request):
    try:
        local = await tank_control_plane.local_audio.maybe_handle(request, "transcribe")
        if local is not None: return local
        return await run_global_audio_profile_request("transcription", request)
    except Exception as exc:
        logger.error("TRACEBACK global audio transcription:\n%s", traceback.format_exc())
        return openai_error_response("saved-profile", "audio.transcriptions", exc)


@app.post("/v1/audio/translations")
async def global_audio_translations(request: Request):
    try:
        return await run_global_audio_profile_request("translation", request)
    except Exception as exc:
        logger.error("TRACEBACK global audio translation:\n%s", traceback.format_exc())
        return openai_error_response("saved-profile", "audio.translations", exc)


@app.api_route(
    "/api/{username}/v1/{tail:path}",
    methods=["GET", "POST", "PUT", "PATCH", "DELETE"],
    include_in_schema=True,
)
async def private_user_v1(username: str, tail: str, request: Request):
    """User-scoped OpenAI-compatible route: /api/<username>/v1/... ."""
    try:
        user = tank_control_plane.router.authenticate(request)
    except Exception as exc:
        return openai_error_response("router", tail or "models", exc, status_code=401)
    if str(user.get("username") or "").casefold() != str(username or "").casefold():
        return JSONResponse(status_code=403, content={"error": {"message": "This API key does not belong to that username route.", "type": "permission_error"}})
    normalized = str(tail or "").strip("/")
    if request.method == "GET" and normalized == "models":
        return JSONResponse(tank_control_plane.router.selected_models(request))
    if request.method == "GET" and normalized.startswith("models/"):
        wanted = normalized[len("models/"):].casefold()
        model = next((item for item in tank_control_plane.router.selected_models(request)["data"]
                      if str(item.get("id") or "").casefold() == wanted), None)
        return JSONResponse(model or {"error": {"message": "Model is not selected for this user.", "type": "invalid_request_error"}}, status_code=200 if model else 404)
    if request.method == "GET" and normalized in {"audio/voices", "voices"}:
        requested = str(request.query_params.get("model") or "").casefold()
        visible = {item["id"].casefold() for item in tank_control_plane.router.models(request)["data"]}
        trees = [item for item in tank_control_plane.database.list_model_routers(int(user["id"]))
                 if item.get("enabled") and item["public_id"].casefold() in visible]
        voices = []
        local_audio = getattr(tank_control_plane, "local_audio", None)
        for tree in trees:
            bindings = tree.get("bindings") or {}
            if "audio.speech" not in bindings:
                continue
            for route_id in bindings.get("audio.speech") or []:
                profile = tank_control_plane.router._resolve_route_candidate(int(user["id"]), route_id)
                if not profile:
                    continue
                engine = str(profile.get("local_route_kind") or "")
                model_id = str(profile.get("provider_model") or "")
                voice_model_ids = {model_id.casefold(), str(profile.get("public_id") or "").casefold()}
                if model_id.casefold() in {"edge-tts", "local-edge-tts"}:
                    voice_model_ids.update({"edge-tts", "local-edge-tts", "tts-1", "tts-1-hd"})
                if requested and requested not in voice_model_ids and requested != str(tree.get("public_id") or "").casefold():
                    continue
                if engine == "audio" and local_audio:
                    if model_id in {"edge-tts", "tts-1", "tts-1-hd"}:
                        voices.extend(await local_audio.gateway.voices("edgetts"))
                    else:
                        voices.extend(local_audio.public_voices(int(user["id"]), model=model_id))
                    continue
                provider = str(profile.get("provider_slug") or "").casefold()
                if provider in {"local-edge-tts", "edgetts", "edge-tts"} and local_audio:
                    voices.extend(await local_audio.gateway.voices("edgetts"))
                    continue
                # Generic OpenAI-compatible voice catalogs are optional; a missing catalog
                # does not invalidate the selected speech model.
                base = str((profile.get("account_config") or {}).get("base_url") or profile.get("base_url") or "").rstrip("/")
                if base.startswith(("http://", "https://")):
                    try:
                        headers = {"Authorization": "Bearer " + str(profile.get("provider_secret") or "")} if profile.get("provider_secret") else {}
                        async with httpx.AsyncClient(timeout=httpx.Timeout(8.0, connect=3.0), trust_env=False) as client:
                            reply = await client.get(base + "/audio/voices", headers=headers)
                        if reply.status_code < 400:
                            body = reply.json()
                            entries = body.get("data", body.get("voices", [])) if isinstance(body, dict) else body
                            if isinstance(entries, list):
                                voices.extend(item if isinstance(item, dict) else {"id": str(item), "name": str(item)} for item in entries)
                    except Exception:
                        pass
        unique = {}
        for voice in voices:
            if isinstance(voice, dict) and voice.get("id"):
                unique.setdefault(str(voice["id"]), voice)
        entries = list(unique.values())
        return JSONResponse({"object": "list", "data": entries, "voices": [v["id"] for v in entries]})
    if request.method == "GET" and normalized == "audio/models":
        models = []
        for item in tank_control_plane.router.selected_models(request)["data"]:
            capabilities = item.get("capabilities") or []
            if any(str(cap).startswith("audio.") for cap in capabilities):
                models.append(item)
        return JSONResponse({"object": "list", "data": models})
    if request.method == "POST":
        capability = next((name for name, path in CAPABILITY_PATHS.items() if path.lstrip("/") == normalized), "")
        if capability:
            try:
                requested_model = await tank_control_plane.request_model(request)
                tank_control_plane.router.require_model(request,user,requested_model)
                if capability in ("images.edit","images.generate"):
                    return await run_global_profile_request("edit" if capability=="images.edit" else "create",request)
                return await tank_control_plane.generic_global(request, capability)
            except Exception as exc:
                return openai_error_response("user-router", capability, exc)
    return JSONResponse(status_code=404, content={"error": {"message": "Unknown user-scoped API endpoint.", "type": "invalid_request_error"}})


@app.post("/api/v1/{tail:path}")
@app.post("/v1/{tail:path}")
async def global_profile_generic(tail: str, request: Request):
    capability = next(
        (name for name, path in CAPABILITY_PATHS.items() if path.lstrip("/") == tail.strip("/")),
        "",
    )
    if not capability:
        return JSONResponse(status_code=404, content={"error": {"message": "Unknown v1 endpoint", "type": "invalid_request_error"}})
    if not request_uses_router_key(request):
        return openai_error_response("saved-profile", capability, PermissionError("A Tank router key is required."), status_code=401)
    try:
        if capability in ("images.generate","images.edit"):
            return await run_global_profile_request("edit" if capability=="images.edit" else "create",request)
        return await tank_control_plane.generic_global(request, capability)
    except Exception as exc:
        logger.error("TRACEBACK global %s:\n%s", capability, traceback.format_exc())
        return openai_error_response("saved-profile", capability, exc)


@app.post("/{provider_slug}/v1/audio/speech")
async def universal_audio_speech(provider_slug: str, request: Request):
    if request_uses_router_key(request):
        return openai_error_response("router", "direct-provider", PermissionError("Use the standard or username API URL with a Tank key."), status_code=403)
    try:
        generic_response = await tank_control_plane.generic_direct(provider_slug.lower(), "audio/speech", request)
        if generic_response is not None:
            return generic_response
        return await run_audio_request(provider_slug, "speech", request)
    except Exception as exc:
        logger.error("TRACEBACK %s audio speech:\n%s", provider_slug, traceback.format_exc())
        return openai_error_response(provider_slug, "audio.speech", exc)


@app.post("/{provider_slug}/v1/audio/transcriptions")
async def universal_audio_transcriptions(provider_slug: str, request: Request):
    if request_uses_router_key(request):
        return openai_error_response("router", "direct-provider", PermissionError("Use the standard or username API URL with a Tank key."), status_code=403)
    try:
        generic_response = await tank_control_plane.generic_direct(provider_slug.lower(), "audio/transcriptions", request)
        if generic_response is not None:
            return generic_response
        return await run_audio_request(provider_slug, "transcription", request)
    except Exception as exc:
        logger.error("TRACEBACK %s audio transcription:\n%s", provider_slug, traceback.format_exc())
        return openai_error_response(provider_slug, "audio.transcriptions", exc)


@app.post("/{provider_slug}/v1/audio/translations")
async def universal_audio_translations(provider_slug: str, request: Request):
    if request_uses_router_key(request):
        return openai_error_response("router", "direct-provider", PermissionError("Use the standard or username API URL with a Tank key."), status_code=403)
    try:
        generic_response = await tank_control_plane.generic_direct(provider_slug.lower(), "audio/translations", request)
        if generic_response is not None:
            return generic_response
        return await run_audio_request(provider_slug, "translation", request)
    except Exception as exc:
        logger.error("TRACEBACK %s audio translation:\n%s", provider_slug, traceback.format_exc())
        return openai_error_response(provider_slug, "audio.translations", exc)


@app.post("/{provider_slug}/v1")
@app.post("/{provider_slug}/v1/")
async def owui_query_appended_images(provider_slug: str, request: Request):
    try:
        controls = parse_query_controls(request.query_params)
        mode, controls = extract_owui_appended_query_route(request, controls)
        if not mode:
            return JSONResponse(status_code=404, content={"error": "Unknown endpoint"})
        result = await run_request(provider_slug.lower(), mode, request, query_controls_override=controls)
        return result if isinstance(result, Response) else JSONResponse(result)
    except Exception as exc:
        logger.error("TRACEBACK %s owui query route:\n%s", provider_slug, traceback.format_exc())
        return openai_error_response(provider_slug, "owui_query_route", exc)


@app.post("/{provider_slug}/v1/{tail:path}")
async def capture_unknown_v1_post(provider_slug: str, tail: str, request: Request):
    if request_uses_router_key(request):
        return openai_error_response("router",tail,PermissionError("Use the standard or username API URL with a Tank key."),status_code=403)
    generic_response = await tank_control_plane.generic_direct(provider_slug, tail, request)
    if generic_response is not None:
        return generic_response
    body_bytes = await request.body()
    write_raw_v1_capture(request, body_bytes, route_hint=f"unknown_v1:{provider_slug}/{tail}")
    capture_id = tank_dashboard.record_inbound_capture(
        request, body_bytes, route_hint=f"unknown_v1:{provider_slug}/{tail}"
    )
    return JSONResponse(
        status_code=404,
        content={
            "error": {
                "message": markdown_error_message(provider_slug, f"unknown_v1:{tail}", ValueError("Unknown v1 endpoint")),
                "type": "provider_error",
                "code": "provider_error",
                "capture_id": capture_id,
            }
        },
    )


@app.post('/api/v15/admin/prompt-rules/preview',include_in_schema=False)
async def preview_prompt_rules(request:Request):
    tank_control_plane.session_user(request,roles=('admin',),csrf=True)
    data=await request.json();settings=tank_dashboard.operational_settings()['values']
    try:
        text,geometry,params,pure=parse_prompt_overrides(str(data.get('prompt') or '')[:32000],data.get('fields',settings.get('prompt_extraction_variables')),data.get('rules',settings.get('prompt_extraction_rules','[]')))
        return {'prompt':text,'geometry':geometry,'provider_params':params,'pure_provider_params':pure}
    except ValueError as e:raise HTTPException(422,str(e))


@app.get("/health")
async def health():
    return JSONResponse(content={
        "ok": True,
        "version": VERSION,
        "core_version": CORE_VERSION,
        "module_layout_version": MODULE_LAYOUT_VERSION,
        "module_count": len(MODULE_MANIFEST),
        "image_core_version": CORE_GEOMETRY_VERSION,
        "dashboard_version": DASHBOARD_VERSION,
        "dashboard_auto_refresh": tank_dashboard.DASHBOARD_AUTO_REFRESH,
        "log": str(LOG_PATH),
        "bind_ipv4": BIND_IPV4,
        "bind_ipv6": BIND_IPV6,
    })


@app.get("/api/v15/media-cache", include_in_schema=False)
async def media_cache_status(request: Request):
    user = tank_control_plane.session_user(request)
    if user.get("role") != "admin":
        return JSONResponse(status_code=403, content={"error": "Administrator access is required."})
    files = list(IMAGE_URL_CACHE_DIR.rglob("*.fernet")) if IMAGE_URL_CACHE_DIR.exists() else []
    byte_count = 0
    active_count = 0
    for encrypted in files:
        try:
            byte_count += encrypted.stat().st_size
            metadata = json.loads(encrypted.with_suffix(".json").read_text(encoding="utf-8"))
            if float(metadata.get("expires", 0)) > time.time():
                active_count += 1
        except (OSError, ValueError, TypeError, json.JSONDecodeError):
            continue
    return {
        "active": True,
        "storage": "encrypted per-file disk cache; only media metadata is held in RAM",
        "path": str(IMAGE_URL_CACHE_DIR),
        "active_items": active_count,
        "encrypted_items": len(files),
        "encrypted_bytes": byte_count,
        "ram_metadata_items": len(IMAGE_MEMORY_CACHE),
        "ttl_seconds": IMAGE_MEMORY_CACHE_TTL_SECONDS,
    }


@app.delete("/api/v15/media-cache", include_in_schema=False)
async def clear_media_cache(request: Request, confirm: bool = False):
    user = tank_control_plane.session_user(request)
    if user.get("role") != "admin":
        return JSONResponse(status_code=403, content={"error": "Administrator access is required."})
    if not confirm:
        return JSONResponse(status_code=400, content={"error": "Set confirm=true to clear cached media."})
    removed = 0
    if IMAGE_URL_CACHE_DIR.exists():
        for metadata_path in IMAGE_URL_CACHE_DIR.rglob("*.json"):
            encrypted_path = metadata_path.with_suffix(".fernet")
            try:
                encrypted_path.unlink(missing_ok=True)
                metadata_path.unlink(missing_ok=True)
                removed += 1
            except OSError as exc:
                logger.warning("MEDIA CACHE CLEAR FAILED path=%s reason=%s", metadata_path, exc)
    IMAGE_MEMORY_CACHE.clear()
    logger.warning("ADMIN CLEARED ENCRYPTED MEDIA CACHE removed=%s user_id=%s", removed, user.get("id"))
    return {"ok": True, "removed_items": removed, "ram_metadata_items": 0}


@app.api_route("/{provider_slug}/images/{filename}", methods=["GET", "HEAD"])
async def serve_image(provider_slug: str, filename: str, request: Request):
    item = IMAGE_MEMORY_CACHE.get(filename)
    safe_provider = re.sub(r"[^a-zA-Z0-9_-]", "", str(provider_slug or "").lower()) or "generic"
    # Keep only lookup metadata in RAM. Image bytes are read from the encrypted
    # disk cache for each request so a client-side fetch cannot evict the bytes
    # needed by a later vision/readback request in the same prediction.
    if item and item.get("expires", 0) > time.time() and item.get("provider") not in (safe_provider, "generic"):
        logger.info("MEDIA DELIVERY MISS provider=%s filename=%s reason=provider_mismatch", safe_provider, filename)
        return JSONResponse(status_code=404, content={"error": "image not found"})
    IMAGE_MEMORY_CACHE.pop(filename, None)
    if not re.fullmatch(r"[A-Za-z0-9_.-]{1,240}", filename):
        logger.info("MEDIA DELIVERY MISS provider=%s filename=%s reason=invalid_filename", safe_provider, filename)
        return JSONResponse(status_code=404, content={"error": "image not found"})
    metadata_path = IMAGE_URL_CACHE_DIR / safe_provider / f"{filename}.json"
    encrypted_path = IMAGE_URL_CACHE_DIR / safe_provider / f"{filename}.fernet"
    try:
        metadata = json.loads(metadata_path.read_text(encoding="utf-8"))
        if (
            metadata.get("provider") not in (safe_provider, "generic")
            or float(metadata.get("expires", 0)) <= time.time()
            or not encrypted_path.is_file()
        ):
            raise ValueError("Expired or missing media")
        secret_box = getattr(getattr(tank_control_plane, "database", None), "secret_box", None)
        if secret_box is None:
            raise ValueError("Media decryption is unavailable")
        if metadata.get("issuing_key"):
            ticket=request.query_params.get("ticket","")
            try:
                if not ticket or secret_box.decrypt_bytes(ticket.encode())!=filename.encode():
                    raise ValueError("Signed link required")
            except Exception:
                return JSONResponse(status_code=404,content={"error":"Invalid media link"})
        raw = secret_box.decrypt_bytes(encrypted_path.read_bytes())
    except (OSError, ValueError, TypeError, json.JSONDecodeError):
        logger.info("MEDIA DELIVERY MISS provider=%s filename=%s reason=missing_expired_or_unreadable", safe_provider, filename)
        return JSONResponse(status_code=404, content={"error": "image not found"})
    request.state.tank_media_parent_id = metadata.get("request_id", "")
    media_type = metadata.get("mime") or "application/octet-stream"
    logger.info("MEDIA DELIVERY HIT provider=%s filename=%s source=encrypted_disk_cache bytes=%s method=%s",
                safe_provider, filename, len(raw), request.method.upper())
    return Response(
        content=b"" if request.method.upper() == "HEAD" else raw,
        media_type=media_type,
        headers={
            "Cache-Control": "private, max-age=0, no-store",
            "Content-Disposition": f'inline; filename="{filename}"',
            "Content-Length": str(len(raw)),
            "X-Content-Type-Options": "nosniff",
        },
    )


tank_control_plane.initialize(
    base_dir=BASE_DIR,
    core_version=CORE_VERSION,
    dashboard_version=DASHBOARD_VERSION,
    image_core_version=CORE_GEOMETRY_VERSION,
    dashboard=tank_dashboard,
    logger=logger,
    query_reference=QUERY_CONTROL_REFERENCE,
    reload_callback=reload_changed_provider_modules,
    playground_callback=run_control_plane_playground,
)
tank_control_plane.mount(app)


tank_dashboard.mount(
    app=app,
    core_version=CORE_VERSION,
    port=DEFAULT_PORT,
    bind_ipv4=BIND_IPV4,
    bind_ipv6=BIND_IPV6,
    provider_workers=PROVIDER_THREAD_WORKERS,
    anyio_tokens=ANYIO_THREAD_TOKENS,
    log_path=LOG_PATH,
    query_control_reference=QUERY_CONTROL_REFERENCE,
)


@app.api_route("/{unmatched_path:path}", methods=["POST", "PUT", "PATCH", "DELETE"], include_in_schema=False)
async def capture_unmatched_api_request(unmatched_path: str, request: Request):
    body_bytes = await request.body()
    route_hint = f"unmatched:{unmatched_path}"
    write_raw_v1_capture(request, body_bytes, route_hint=route_hint)
    capture_id = tank_dashboard.record_inbound_capture(request, body_bytes, route_hint=route_hint)
    return JSONResponse(
        status_code=404,
        content={
            "error": {
                "message": markdown_error_message("unknown", route_hint, ValueError("Unknown API endpoint")),
                "type": "route_error",
                "code": "unknown_endpoint",
                "capture_id": capture_id,
            }
        },
    )


# Keep this wrapper outermost so FastAPI/Starlette-generated responses receive
# the same headers as dashboard, API, binary, redirect, and provider responses.
from client_receipts import ReceiptService
_receipts = ReceiptService(tank_dashboard.record_delivery, secret=tank_control_plane.database.secret_box.receipt_secret)
_receipts.install(app)
app = NoCacheASGIMiddleware(app)


def create_listener_socket(family: int, host: str, port: int) -> socket.socket:
    sock = socket.socket(family, socket.SOCK_STREAM)
    sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    if family == socket.AF_INET6:
        sock.setsockopt(socket.IPPROTO_IPV6, socket.IPV6_V6ONLY, 1)
    sock.bind((host, port))
    sock.listen(2048)
    sock.set_inheritable(True)
    return sock


def create_bind_sockets() -> List[socket.socket]:
    sockets = []
    try:
        if BIND_IPV4:
            sockets.append(create_listener_socket(socket.AF_INET, BIND_IPV4, DEFAULT_PORT))
        if BIND_IPV6:
            sockets.append(create_listener_socket(socket.AF_INET6, BIND_IPV6, DEFAULT_PORT))
    except Exception:
        for listener in sockets:
            listener.close()
        raise
    if not sockets:
        raise RuntimeError("No listeners configured. Set TANK_BIND_IPV4, TANK_BIND_IPV6, or both.")
    return sockets


def listener_access_urls(port: int) -> List[str]:
    import psutil

    try:
        adapters = psutil.net_if_addrs()
    except (OSError, psutil.Error):
        # Some container runtimes restrict network interface enumeration.
        adapters = {}
    urls = set()
    for addresses in adapters.values():
        for address in addresses:
            value = str(address.address or "").strip()
            if not value or value in ("0.0.0.0", "::"):
                continue
            if address.family == socket.AF_INET:
                urls.add(f"http://{value}:{port}")
            elif address.family == socket.AF_INET6 and not value.lower().startswith("fe80:"):
                urls.add(f"http://[{value}]:{port}")
    return sorted(urls)


if __name__ == "__main__":
    import uvicorn
    bind_sockets = create_bind_sockets()
    for listener in bind_sockets:
        logger.info(
            "Starting %s listener=%s app=%s workers=%s",
            VERSION,
            listener.getsockname(),
            APP_IMPORT_TARGET,
            UVICORN_WORKERS,
        )
    for access_url in listener_access_urls(DEFAULT_PORT):
        logger.info("Starting %s access_url=%s", VERSION, access_url)
    config = uvicorn.Config(
        APP_IMPORT_TARGET,
        workers=UVICORN_WORKERS,
        proxy_headers=True,
        forwarded_allow_ips=os.getenv("TANK_TRUSTED_PROXY_CIDRS","127.0.0.1,::1"),
        lifespan="auto",
        timeout_graceful_shutdown=20,
        log_level="debug",
        access_log=True,
        log_config=None,
    )
    uvicorn.Server(config).run(sockets=bind_sockets)


