# WaveSpeed owns this transport/schema cache. The normalized schema is also
# persisted through the dashboard schema_profiles table.
WAVESPEED_SCHEMA_CACHE: Dict[str, Tuple[float, Dict[str, Any]]] = {}
WAVESPEED_SCHEMA_CACHE_TTL_SECONDS = int(os.environ.get("TANK_WAVESPEED_SCHEMA_CACHE_TTL", "3600"))


def run_wavespeed_rest(model, payload, token, timeout_seconds, poll_interval=1.0):
    base_url = os.environ.get("WAVESPEED_BASE_URL", "https://api.wavespeed.ai").rstrip("/")
    headers = {"Content-Type": "application/json", "Authorization": f"Bearer {token}"}
    inactivity_timeout, max_wait_seconds, poll_http_timeout = provider_poll_limits(timeout_seconds)
    response = requests.post(
        f"{base_url}/api/v3/{model}",
        json=payload,
        headers=headers,
        timeout=(10, max_wait_seconds),
    )
    if response.status_code != 200:
        raise RuntimeError(f"Failed to submit prediction: HTTP {response.status_code}: {response.text}")
    result = response.json()
    data = result.get("data", {})
    if payload.get("enable_sync_mode"):
        if data.get("status") == "completed":
            return {"outputs": data.get("outputs", [])}
        raise RuntimeError(f"Prediction failed (task_id: {data.get('id', 'unknown')}): {data.get('error') or 'Unknown error'}")
    request_id = data.get("id")
    if not request_id:
        raise RuntimeError(f"No request ID in response: {result}")

    started_at = time.monotonic()
    last_activity_at = started_at
    while True:
        timeout_error = provider_poll_timeout_error(
            "Wavespeed", request_id, started_at, last_activity_at, inactivity_timeout,
        )
        if timeout_error:
            raise timeout_error
        try:
            response = requests.get(
                f"{base_url}/api/v3/predictions/{request_id}/result",
                headers=headers,
                timeout=(10, poll_http_timeout),
            )
            if response.status_code != 200:
                logger.warning(
                    "Wavespeed REST: poll failed task_id=%s HTTP %s; continuing same task until inactivity timeout.",
                    request_id,
                    response.status_code,
                )
                time.sleep(poll_interval)
                continue
            result = response.json()
            last_activity_at = time.monotonic()
        except (requests.RequestException, ValueError) as exc:
            logger.warning(
                "Wavespeed REST: poll transport failed task_id=%s; continuing same task until inactivity timeout. error=%s",
                request_id,
                exc,
            )
            time.sleep(poll_interval)
            continue
        data = result.get("data", {})
        status = data.get("status")
        if status == "completed":
            return {"outputs": data.get("outputs", [])}
        if status == "failed":
            raise RuntimeError(f"Prediction failed (task_id: {request_id}): {data.get('error') or 'Unknown error'}")
        time.sleep(poll_interval)


def wavespeed_task_id_from_error(error_text):
    match = re.search(
        r"\btask_id\s*[:=]\s*([a-zA-Z0-9_-]{8,})\b",
        str(error_text or ""),
        re.I,
    )
    return match.group(1) if match else None


def poll_wavespeed_accepted_task(task_id, token, timeout_seconds, poll_interval=None):
    """Recover one accepted WaveSpeed task without ever submitting another task."""
    base_url = os.environ.get("WAVESPEED_BASE_URL", "https://api.wavespeed.ai").rstrip("/")
    headers = {"Authorization": f"Bearer {token}"}
    inactivity_timeout, max_wait_seconds, poll_http_timeout = provider_poll_limits(timeout_seconds)
    interval = max(
        0.25,
        float(poll_interval or os.environ.get(
            "TANK_PROVIDER_POLL_INTERVAL_SECONDS",
            str(DEFAULT_PROVIDER_POLL_INTERVAL_SECONDS),
        )),
    )
    started_at = time.monotonic()
    last_activity_at = started_at
    unknown_failure_checks = 0

    logger.warning(
        "Wavespeed accepted-task recovery started task_id=%s; polling same task only.",
        task_id,
    )
    while True:
        timeout_error = provider_poll_timeout_error(
            "Wavespeed accepted", task_id, started_at, last_activity_at, inactivity_timeout,
        )
        if timeout_error:
            raise timeout_error
        try:
            response = requests.get(
                f"{base_url}/api/v3/predictions/{task_id}/result",
                headers=headers,
                timeout=(10, poll_http_timeout),
            )
            if response.status_code != 200:
                logger.warning(
                    "Wavespeed accepted-task poll failed task_id=%s HTTP %s; continuing same task until inactivity timeout.",
                    task_id,
                    response.status_code,
                )
                time.sleep(interval)
                continue
            result = response.json()
            last_activity_at = time.monotonic()
        except (requests.RequestException, ValueError) as exc:
            logger.warning(
                "Wavespeed accepted-task poll transport failed task_id=%s; continuing same task until inactivity timeout. error=%s",
                task_id,
                exc,
            )
            time.sleep(interval)
            continue
        data = result.get("data", {}) if isinstance(result, dict) else {}
        status = str(data.get("status") or "").strip().lower()
        outputs = data.get("outputs") or data.get("output")
        if status == "completed" or outputs:
            logger.info(
                "Wavespeed accepted-task recovery completed task_id=%s status=%s.",
                task_id,
                status or "output_present",
            )
            return {"outputs": outputs if isinstance(outputs, list) else [outputs]}
        if status in ("failed", "error", "canceled", "cancelled"):
            provider_error = data.get("error") or data.get("message")
            if provider_error:
                raise RuntimeError(
                    f"Prediction failed (task_id: {task_id}): {provider_error}"
                )
            unknown_failure_checks += 1
            if unknown_failure_checks >= 3:
                raise RuntimeError(
                    f"Prediction failed (task_id: {task_id}): Unknown error after "
                    "three checks of the same accepted task; no replacement task was submitted."
                )
        else:
            unknown_failure_checks = 0
        time.sleep(interval)



def wavespeed_models_schema_map(token):
    import hashlib
    cache_key = ("models", hashlib.sha256(str(token or "").encode()).hexdigest())
    now = time.time()
    cached = WAVESPEED_SCHEMA_CACHE.get(cache_key)
    if cached and now - cached[0] < WAVESPEED_SCHEMA_CACHE_TTL_SECONDS:
        return cached[1]
    base_url = os.environ.get("WAVESPEED_BASE_URL", "https://api.wavespeed.ai").rstrip("/")
    headers = {"Authorization": f"Bearer {token}", "Accept": "application/json"}
    try:
        response = requests.get(f"{base_url}/api/v3/models", headers=headers, timeout=(2, 5))
        if response.status_code != 200:
            logger.info("Wavespeed schema list fetch failed status=%s body=%s", response.status_code, response.text[:300])
            return {}
        data = response.json()
        model_map = {}
        for item in data.get("data") or []:
            model_id = item.get("model_id") or item.get("name")
            api_schemas = (((item.get("api_schema") or {}).get("api_schemas")) or [])
            request_schema = None
            api_path = None
            for schema_item in api_schemas:
                if schema_item.get("type") == "model_run" or not request_schema:
                    request_schema = schema_item.get("request_schema")
                    api_path = schema_item.get("api_path")
                    if schema_item.get("type") == "model_run":
                        break
            if model_id and isinstance(request_schema, dict):
                model_map[model_id] = {
                    "model": model_id,
                    "properties": request_schema.get("properties") or {},
                    "required": request_schema.get("required") or [],
                    "api_path": api_path,
                }
        WAVESPEED_SCHEMA_CACHE[cache_key] = (now, model_map)
        logger.info("Wavespeed schema list loaded models=%s", len(model_map))
        return model_map
    except Exception as exc:
        logger.info("Wavespeed schema list fetch error=%s", exc)
        return {}


def wavespeed_input_schema(model_ref, token, *, refresh=False):
    model_ref = str(model_ref or "").strip()
    if not model_ref:
        return None
    public_base = os.environ.get(
        "TANK_WAVESPEED_SCHEMA_BASE",
        "https://wavespeed.ai/center/default/api/v1/model_schema",
    ).rstrip("/")
    source_url = f"{public_base}/{model_ref}"
    now = time.time()
    cached = WAVESPEED_SCHEMA_CACHE.get(model_ref)
    if (
        not refresh and cached
        and now - cached[0] < WAVESPEED_SCHEMA_CACHE_TTL_SECONDS
        and cached[1]
    ):
        return cached[1]
    db_cached = tank_dashboard.schema_profile_get("wavespeed", model_ref)
    cache_expires_at = float((db_cached or {}).get("expires_at") or 0)
    if (
        not refresh and db_cached
        and db_cached.get("status") == "loaded"
        and cache_expires_at > now
        and isinstance(db_cached.get("schema"), dict)
    ):
        schema = db_cached["schema"]
        WAVESPEED_SCHEMA_CACHE[model_ref] = (now, schema)
        return schema
    if not refresh and db_cached and db_cached.get("status") == "failed" and now - float(db_cached.get("fetched_at") or 0) < 20:
        return None
    last_good = tank_dashboard.schema_profile_get("wavespeed",model_ref,allow_expired=True)
    direct_error = None
    try:
        response = requests.get(source_url, headers={"Accept": "application/json"}, timeout=(2, 4))
        response.raise_for_status()
        response_body = response.json()
        document = response_body.get("data", response_body)
        if not isinstance(document, dict):
            raise ValueError("Unexpected WaveSpeed schema document")
        schemas = (document.get("components") or {}).get("schemas") or {}
        path_items = document.get("paths") or {}
        api_path = next((path for path, methods in path_items.items()
                         if isinstance(methods, dict) and "post" in methods), None)
        result_path = next((path for path, methods in path_items.items()
                            if isinstance(methods, dict) and "get" in methods), None)
        input_schema = schemas.get("Input") or schemas.get("input") or document.get("request_schema") or document
        if not input_schema.get("properties") and api_path:
            post = path_items[api_path].get("post") or {}
            content = (post.get("requestBody") or {}).get("content") or {}
            input_schema = (content.get("application/json") or {}).get("schema") or {}
            ref = input_schema.get("$ref") or ""
            if ref.startswith("#/components/schemas/"):
                input_schema = schemas.get(ref.rsplit("/",1)[-1]) or {}
        properties = input_schema.get("properties")
        if not isinstance(properties, dict) or not properties:
            raise ValueError("WaveSpeed did not publish the model input properties")
        schema = {
            "model": model_ref,
            "properties": properties,
            "required": input_schema.get("required") or [],
            "api_path": api_path,
            "result_path": result_path,
            "schema_source": source_url,
        }
        WAVESPEED_SCHEMA_CACHE[model_ref] = (now, schema)
        tank_dashboard.schema_profile_put(
            "wavespeed", model_ref, schema, normalized_schema_profile(schema),
            source_url, WAVESPEED_SCHEMA_CACHE_TTL_SECONDS,
        )
        logger.info(
            "Wavespeed public schema loaded model=%s keys=%s required=%s api_path=%s",
            model_ref, list(properties.keys()), schema["required"], api_path,
        )
        return schema
    except Exception as exc:
        direct_error = exc
        logger.info("Wavespeed public schema fetch error model=%s error=%s", model_ref, exc)

    # The last verified contract can cover a temporary schema outage. A
    # provider rejection invalidates it explicitly and never takes this path.
    if last_good and last_good.get("status") == "loaded" and isinstance(last_good.get("schema"),dict):
        schema = last_good["schema"]
        WAVESPEED_SCHEMA_CACHE[model_ref] = (now,schema)
        logger.info("Wavespeed reused the last verified schema model=%s",model_ref)
        return schema

    schemas = wavespeed_models_schema_map(token)
    schema = schemas.get(model_ref)
    if schema:
        WAVESPEED_SCHEMA_CACHE[model_ref] = (now, schema)
        tank_dashboard.schema_profile_put(
            "wavespeed", model_ref, schema, normalized_schema_profile(schema),
            f"{os.environ.get('WAVESPEED_BASE_URL', 'https://api.wavespeed.ai').rstrip('/')}/api/v3/models",
            WAVESPEED_SCHEMA_CACHE_TTL_SECONDS,
        )
        logger.info("Wavespeed authenticated schema loaded model=%s keys=%s required=%s", model_ref, list(schema.get("properties", {}).keys()), schema.get("required"))
        return schema
    tank_dashboard.schema_profile_error("wavespeed", model_ref, source_url, direct_error or "schema missing")
    logger.info("Wavespeed schema missing model=%s", model_ref)
    return None


def wavespeed_schema_choose_image_key(schema, current_key):
    if not schema:
        return current_key
    properties = schema.get("properties") or {}
    if current_key in properties:
        return current_key
    for key in IMAGE_KEYS:
        if key in properties:
            return key
    return current_key


def wavespeed_schema_geometry_payload(plan, schema):
    # Match the current model schema; aspect-only models must receive their ratio.
    payload = complete_schema_geometry_payload(plan, schema, include_aspect="aspect_ratio" in ((schema or {}).get("properties") or {}))
    if not payload:
        return payload
    geometry = plan.get("geometry") or {}
    if "size" in payload and not schema_allowed_values(((schema or {}).get("properties") or {}).get("size") or {}) and geometry.get("width") and geometry.get("height"):
        payload["size"] = format_geometry_size(geometry.get("width"), geometry.get("height"), "*")
    return payload


def wavespeed_schema_filter_payload(payload, schema):
    if not schema:
        return dict(payload), []
    properties = schema.get("properties") or {}
    allowed = set(properties.keys())
    filtered = {}
    dropped = []
    for key, value in payload.items():
        if key in allowed or key == "prompt" or key in WAVESPEED_API_LEVEL_FLAGS:
            filtered[key] = value
        else:
            dropped.append(key)
    return filtered, dropped


def wavespeed_schema_filter_payload_with_forced_key(payload, schema, forced_image_key=None):
    filtered, dropped = wavespeed_schema_filter_payload(payload, schema)
    if forced_image_key and forced_image_key in payload and forced_image_key not in filtered:
        filtered[forced_image_key] = payload[forced_image_key]
        dropped = [key for key in dropped if key != forced_image_key]
        logger.info("Wavespeed: preserving explicitly requested image key '%s' despite schema filter.", forced_image_key)
    return filtered, dropped



# =============================================================================
# PROVIDER BLOCK: WAVESPEED
# =============================================================================
def run_wavespeed_caller(plan):
    transport = selected_transport("wavespeed")
    client = wavespeed.Client(api_key=plan["token"], max_retries=0) if transport == "sdk" else None
    current_key = plan["image_key"] or "images"
    forced_image_key = current_key if plan.get("image_key_forced") else None
    fallback_keys = [
        "images", "image", "input_image", "input_images", "image_input",
        "image_url", "input_image_url", "input_image_urls", "image_b64", "image_base64",
        "control_image", "source", "reference_image", "reference_images",
        "image_reference", "image_references", "reference", "mask", "mask_image",
    ]
    fallback_keys = [key for key in fallback_keys if key != current_key]
    schema = plan["prefetched_schema"] if "prefetched_schema" in plan else wavespeed_input_schema(plan["model"],plan["token"])
    learned = plan.get("verified_image_contract") or {}
    if (plan.get("repair_image_contract") or (not schema and learned)) and not plan.get("pure_mode"):
        repair_key = plan.get("schema_repair_key") or learned.get("image_key")
        if schema and forced_image_key not in (schema.get("properties") or {}):
            forced_image_key = None
        if repair_key and (not schema or repair_key in (schema.get("properties") or {})):
            current_key = repair_key
            forced_image_key = repair_key

    if forced_image_key:
        logger.info("Wavespeed image key forced by client/model prefix: %s", forced_image_key)
    else:
        schema_image_key = wavespeed_schema_choose_image_key(schema, current_key)
        if schema_image_key != current_key:
            logger.info("Wavespeed schema selected image key '%s' instead of requested '%s'.", schema_image_key, current_key)
            current_key = schema_image_key

    final_payload = {}
    final_payload.update(plan["image_payload"])
    final_payload.update(provider_direct_param_payload("wavespeed", plan))
    if current_key != (plan["image_key"] or "images"):
        old_key = plan["image_key"] or "images"
        if old_key in final_payload and current_key not in final_payload:
            final_payload[current_key] = final_payload.pop(old_key)
    schema_geometry = None
    if not plan.get("pure_mode"):
        for key, value in WAVESPEED_CRITICAL_FLAGS.items():
            final_payload.setdefault(key, value)
        final_payload.update(provider_safety_payload("wavespeed", plan, schema))
        final_payload = apply_provider_source_output_defaults(
            final_payload, schema, "wavespeed", known_format_key="output_format"
        )
        if schema:
            final_payload, schema_dropped = wavespeed_schema_filter_payload_with_forced_key(final_payload, schema, forced_image_key)
            logger.info(
                "Wavespeed schema filtered payload model=%s allowed_keys=%s dropped_keys=%s kept_keys=%s",
                schema.get("model"),
                list((schema.get("properties") or {}).keys()),
                schema_dropped,
                list(final_payload.keys()),
            )
        schema_geometry = wavespeed_schema_geometry_payload(plan, schema)
        if schema:
            # Send only the geometry fields this exact model declares. If the
            # schema has no geometry input, leave its sizing at provider default.
            if schema_geometry:
                final_payload.update(schema_geometry)
            logger.info(
                "Wavespeed schema geometry handoff model=%s geometry=%s schema_keys=%s",
                schema.get("model"), schema_geometry or {},
                list((schema.get("properties") or {}).keys()),
            )
        else:
            # Preserve prior behavior if schema discovery is unavailable.
            final_payload.update(provider_geometry_payload("wavespeed", plan))
        # Skill-supplied model fields are applied after core geometry so an
        # active model profile may use its own resolution/megapixel vocabulary.
        # The schema guard keeps unknown fields out; prompt --{...} is applied
        # later as the explicit final overlay.
        final_payload = apply_skill_provider_params("wavespeed", plan, final_payload, schema=schema)
    else:
        logger.info(
            "PURE --{{}} WAVESPEED PAYLOAD provider_defaults=false schema_filter=false geometry=false keys=%s",
            list(final_payload.keys()),
        )
    image_property_schema = ((schema or {}).get("properties") or {}).get(current_key) or {}
    force_scalar_image = schema_property_type(image_property_schema) == "string"
    provider_base64_fallback_used = not bool(final_payload.get("enable_base64_output", True))
    wavespeed_sync_mode = bool(final_payload.get("enable_sync_mode", False))
    provider_sync_fallback_used = not wavespeed_sync_mode
    provider_sync_enable_fallback_used = wavespeed_sync_mode
    wavespeed_dimension_limits = {}
    schema_geometry_fallback_used = False

    def switch_to_wavespeed_schema_geometry(reason):
        nonlocal schema_geometry_fallback_used
        if plan.get("pure_mode") or schema_geometry_fallback_used or schema_geometry is None:
            return False
        protected_geometry = prompt_direct_keys(plan) | set(
            provider_query_direct_param_payload("wavespeed", plan)
        )
        removed = []
        for key in REPLICATE_GEOMETRY_KEYS:
            if key in final_payload and key not in protected_geometry:
                final_payload.pop(key, None)
                removed.append(key)
        final_payload.update(schema_geometry)
        schema_geometry_fallback_used = True
        logger.info(
            "Wavespeed rejected complete core geometry; retrying schema geometry reason=%s removed=%s schema_geometry=%s",
            reason,
            sorted(removed),
            schema_geometry,
        )
        return True

    def wavespeed_rejected_fields(error_text):
        fields = set()
        fields.update(re.findall(
            r"(?:Unexpected|Unknown|Invalid|Unrecognized|unsupported)\s+"
            r"(?:field|input|parameter|key)[s]?[\s:]+['\"]?"
            r"([a-zA-Z_][a-zA-Z0-9_]*)['\"]?",
            error_text,
            re.I,
        ))
        fields.update(re.findall(
            r"['\"]([a-zA-Z_][a-zA-Z0-9_]*)['\"][\s]+is\s+not\s+"
            r"(?:allowed|supported|recognized)",
            error_text,
            re.I,
        ))
        fields.update(re.findall(r"input\.([a-zA-Z0-9_]+)[\s:]", error_text, re.I))
        fields.update(re.findall(
            r"['\"]loc['\"]\s*:\s*\[\s*['\"]body['\"]\s*,\s*['\"]input['\"]\s*,\s*['\"]([a-zA-Z_][a-zA-Z0-9_]*)['\"]",
            error_text,
            re.I,
        ))
        fields.update(re.findall(
            r"['\"]loc['\"]\s*:\s*\[\s*['\"]input['\"]\s*,\s*['\"]([a-zA-Z_][a-zA-Z0-9_]*)['\"]",
            error_text,
            re.I,
        ))
        fields.update(re.findall(
            r"unexpected\s+keyword\s+argument\s+['\"]([a-zA-Z_][a-zA-Z0-9_]*)['\"]",
            error_text,
            re.I,
        ))
        return fields

    def wavespeed_required_fields(error_text):
        return provider_error_required_fields(error_text)

    def wavespeed_error_after_accepted_task(error_text):
        text = str(error_text or "")
        lowered = text.lower()
        if re.search(r"\btask_id\s*[:=]\s*[a-f0-9]{16,}\b", text, re.I):
            return True
        if re.search(r"\bprediction\s+failed\b.*\b[a-f0-9]{16,}\b", text, re.I | re.S):
            return True
        if "prediction timed out" in lowered or "prediction failed" in lowered:
            return True
        return False

    def wavespeed_allowed_value_fixes(error_text):
        fixes = {}
        normalized_error = str(error_text or "").replace('\\"', '"')
        for field_name, allowed_text in re.findall(
            r"field\s+['\"]([a-zA-Z_][a-zA-Z0-9_]*)['\"]\s+must\s+be\s+one\s+of\s+\[([^\]]+)\]",
            normalized_error,
            re.I,
        ):
            allowed_values = re.findall(r"['\"]([^'\"]+)['\"]", allowed_text)
            if allowed_values:
                fixes[field_name] = allowed_values[0]
        return fixes

    def move_image_key(next_key):
        nonlocal current_key
        if current_key not in final_payload:
            return False
        logger.info("Wavespeed: image field '%s' rejected, retrying with '%s'.", current_key, next_key)
        final_payload[next_key] = final_payload.pop(current_key)
        current_key = next_key
        return True

    def switch_provider_input_to_proxy_url(reason):
        nonlocal current_key, fallback_keys
        if current_key not in final_payload:
            return False
        if not transport_value_has_data_uri(final_payload.get(current_key)):
            return False
        proxy_variant = materialize_provider_proxy_url_variant(
            plan.get("provider"),
            current_key,
            next((variant.get("items") for variant in plan.get("image_variants", []) if variant.get("name") == "proxy_url_lazy"), []),
            next((variant.get("headers") for variant in plan.get("image_variants", []) if variant.get("name") == "proxy_url_lazy"), None),
        )
        if not proxy_variant:
            logger.info("Wavespeed: provider requested URL-style image input, but no public proxy URL fallback is available.")
            return False
        logger.info("Wavespeed: image transport '%s' rejected, retrying provider input with proxy URL. reason=%s", current_key, reason)
        final_payload.pop(current_key, None)
        current_key = proxy_variant.get("key") or current_key
        final_payload[current_key] = proxy_variant["value"]
        fallback_keys = [key for key in fallback_keys if key != current_key]
        return True

    def disable_provider_base64(reason):
        nonlocal provider_base64_fallback_used
        if provider_base64_fallback_used or not final_payload.get("enable_base64_output"):
            return False
        final_payload["enable_base64_output"] = False
        provider_base64_fallback_used = True
        logger.info("Wavespeed: provider base64 output failed or unsupported; retrying provider URL output mode. reason=%s", reason)
        return True

    def disable_provider_sync(reason):
        nonlocal provider_sync_fallback_used, wavespeed_sync_mode
        if provider_sync_fallback_used:
            return False
        final_payload["enable_sync_mode"] = False
        wavespeed_sync_mode = False
        provider_sync_fallback_used = True
        logger.info("Wavespeed: provider sync mode failed or unsupported; retrying async URL-capable mode. reason=%s", reason)
        return True

    def enable_provider_sync(reason):
        nonlocal provider_sync_enable_fallback_used, wavespeed_sync_mode
        if provider_sync_enable_fallback_used or wavespeed_sync_mode:
            return False
        final_payload["enable_sync_mode"] = True
        wavespeed_sync_mode = True
        provider_sync_enable_fallback_used = True
        logger.info(
            "Wavespeed: provider explicitly required sync mode; retrying once with synchronous mode. reason=%s",
            reason,
        )
        return True

    def wavespeed_requires_sync_mode(error_text):
        normalized = str(error_text or "").lower()
        return bool(
            re.search(
                r"(?:enable[_ ]sync[_ ]mode|sync(?:hronous)?(?:[_ ]mode)?).{0,100}"
                r"(?:required|must|need|true|enabled)",
                normalized,
                re.I | re.S,
            )
            or re.search(
                r"(?:required|must|need).{0,100}(?:sync(?:hronous)?(?:[_ ]mode)?)",
                normalized,
                re.I | re.S,
            )
        )

    def normalize_wavespeed_output_format():
        if schema and "output_format" not in (schema.get("properties") or {}) and "output_format" not in final_payload:
            return
        raw_format = final_payload.get("output_format")
        if raw_format is None or str(raw_format).strip() == "":
            return
        normalized_format = str(raw_format).strip().lower()
        if normalized_format == "jpg":
            normalized_format = "jpeg"
        allowed = [
            str(value).strip().lower()
            for value in schema_allowed_values(
                ((schema or {}).get("properties") or {}).get("output_format") or {}
            )
        ]
        accepted = allowed or ["jpeg", "png", "webp"]
        if normalized_format not in accepted:
            logger.info(
                "Wavespeed: output_format '%s' is not accepted by provider; using 'png'.",
                raw_format,
            )
            normalized_format = "png" if "png" in accepted else accepted[0]
        final_payload["output_format"] = normalized_format

    def apply_wavespeed_rejected_dimension_limits(dimension_limits):
        geometry = plan.get("geometry") or {}
        width = int(final_payload.get("width") or geometry.get("width") or 0)
        height = int(final_payload.get("height") or geometry.get("height") or 0)
        if not width or not height:
            return False
        limited_width, limited_height, changed = dimensions_within_provider_limits(
            width, height, dimension_limits
        )
        if not changed:
            return False
        wavespeed_dimension_limits.update(dimension_limits)
        if "width" in final_payload:
            final_payload["width"] = limited_width
        if "height" in final_payload:
            final_payload["height"] = limited_height
        if "size" in final_payload and re.fullmatch(r"\d+\s*[xX*]\s*\d+", str(final_payload.get("size") or "")):
            delimiter = "*" if "*" in str(final_payload["size"]) else "x"
            final_payload["size"] = f"{limited_width}{delimiter}{limited_height}"
        logger.info(
            "Wavespeed explicit dimension rejection activated retry-only hard margins model=%s original=%sx%s retry=%sx%s limits=%s",
            plan.get("model"),
            width,
            height,
            limited_width,
            limited_height,
            wavespeed_dimension_limits,
        )
        return True

    def remember_successful_wavespeed_shape(send_payload):
        controls = {}
        provider_params = {}
        if plan.get("mode") == "edit" and current_key in send_payload:
            controls["image_key"] = current_key
            controls["provider_input_mode"] = (
                "b64" if transport_value_has_data_uri(send_payload.get(current_key)) else "url"
            )
        if "enable_base64_output" in send_payload:
            enabled = bool(send_payload.get("enable_base64_output"))
            provider_params["enable_base64_output"] = enabled
            controls["provider_output_mode"] = "b64" if enabled else "url"
        if provider_params:
            controls["provider_params"] = provider_params
        if controls:
            plan["learned_provider_profile"] = {"controls": controls}

    if not plan.get("pure_mode"):
        if plan.get("repair_image_contract") and learned.get("dimensions"):
            apply_wavespeed_rejected_dimension_limits(learned["dimensions"])
        normalize_wavespeed_output_format()

    logger.info(
        "WAVESPEED URI SILO transport=%s model=%s image_key=%s schema=%s geometry=%s keys=%s",
        transport,
        plan["model"],
        current_key,
        bool(schema),
        schema_geometry if schema_geometry is not None else {k: final_payload.get(k) for k in GEOMETRY_PROVIDER_KEYS},
        list(final_payload.keys()),
    )

    last_error = None
    wavespeed_attempt_limit = max(1, min(3, int(plan["provider_retries"]))) if WAVESPEED_ADAPTIVE_RESUBMIT else 3
    if not WAVESPEED_ADAPTIVE_RESUBMIT and plan["provider_retries"] != 1:
        logger.info(
            "Wavespeed adaptive and SDK resubmits are disabled; only one explicit pre-acceptance dimension rejection may trigger a reduced retry. configured_retries=%s",
            plan["provider_retries"],
        )
    for _ in range(wavespeed_attempt_limit):
        send_payload = dict(final_payload)
        if not plan.get("pure_mode"):
            send_payload = apply_query_direct_params("wavespeed", plan, send_payload)
            send_payload = enforce_single_output_default("wavespeed", plan, send_payload, schema)
            send_payload = apply_provider_output_mode("wavespeed", plan, send_payload)
            send_payload = apply_prompt_direct_params("wavespeed", plan, send_payload)
            send_payload = apply_schema_checked_override(plan,send_payload,schema)
            send_payload = enforce_single_output_default("wavespeed", plan, send_payload, schema)
        if force_scalar_image and current_key in send_payload and isinstance(send_payload[current_key], list) and len(send_payload[current_key]) == 1:
            send_payload[current_key] = send_payload[current_key][0]
        if plan.get("repair_image_contract") and wavespeed_dimension_limits and not plan.get("pure_mode"):
            geometry = plan.get("geometry") or {}
            width = int(send_payload.get("width") or geometry.get("width") or 0)
            height = int(send_payload.get("height") or geometry.get("height") or 0)
            size = re.fullmatch(r"(\d+)\s*([xX*])\s*(\d+)",str(send_payload.get("size") or ""))
            if size:
                width,height = int(size[1]),int(size[3])
            if width and height:
                width,height,changed = dimensions_within_provider_limits(width,height,wavespeed_dimension_limits)
                if changed:
                    if "width" in send_payload:
                        send_payload["width"] = width
                    if "height" in send_payload:
                        send_payload["height"] = height
                    if size:
                        send_payload["size"] = f"{width}{size[2]}{height}"
        validate_provider_image_submission("wavespeed", plan, send_payload, current_key, schema)
        logger.debug(
            "WAVESPEED PROVIDER ATTEMPT transport=%s model=%s image_key=%s scalar_image=%s payload=%s",
            transport,
            plan["model"],
            current_key,
            force_scalar_image,
            send_payload,
        )
        try:
            plan["provider_submit_attempted"] = True
            tank_dashboard.record_provider_attempt(
                plan.get("request_id"),
                "wavespeed",
                plan["model"],
                send_payload,
                attempt=_ + 1,
                transport=transport,
            )
            if transport == "rest":
                result = run_wavespeed_rest(plan["model"], send_payload, plan["token"], plan["timeout_seconds"])
            else:
                _, sdk_max_wait_seconds, _ = provider_poll_limits(plan["timeout_seconds"])
                result = client.run(
                    plan["model"],
                    send_payload,
                    timeout=sdk_max_wait_seconds,
                    enable_sync_mode=bool(send_payload.get("enable_sync_mode", wavespeed_sync_mode)),
                    max_retries=0,
                )
            remember_successful_wavespeed_shape(send_payload)
            if (plan.get("remember_image_contract") or plan.get("repair_image_contract")) and (plan.get("image_delivery") or {}).get("schema_confirmed"):
                plan["confirmed_image_contract"] = {"image_key":current_key,"dimensions":wavespeed_dimension_limits}
            remember_successful_client_image_defaults("wavespeed", plan, send_payload)
            return result
        except Exception as exc:
            text = str(exc)
            last_error = text
            if wavespeed_error_after_accepted_task(text):
                task_id = wavespeed_task_id_from_error(text)
                logger.error(
                    "Wavespeed task was already accepted by provider; not retrying to avoid duplicate paid generations. error=%s",
                    text,
                )
                if task_id:
                    try:
                        result = poll_wavespeed_accepted_task(
                            task_id,
                            plan["token"],
                            plan["timeout_seconds"],
                        )
                        remember_successful_wavespeed_shape(send_payload)
                        remember_successful_client_image_defaults("wavespeed", plan, send_payload)
                        return result
                    except Exception as recovery_exc:
                        raise RuntimeError(
                            f"Wavespeed accepted task {task_id} could not be recovered; "
                            f"no replacement task was submitted: {recovery_exc}"
                        ) from recovery_exc
                raise RuntimeError(f"Wavespeed API error after accepted task; not retried to avoid duplicate billing: {text}")
            if re.search(r"content.policy|moderation|content.safety|guardrail|unsafe.prompt",text,re.I):
                raise RuntimeError("WaveSpeed rejected the request under its content rules. Review the provider reason before changing the prompt: " + text) from exc
            if "504 Gateway Time-out" in text or "stgw" in text:
                raise RuntimeError("Wavespeed servers timed out. Try again later.")
            if plan.get("pure_mode"):
                raise RuntimeError(
                    f"Wavespeed rejected exclusive --{{{{...}}}} provider payload without rewrite: {text}"
                ) from exc
            rejected_fields = wavespeed_rejected_fields(text)
            rejected_geometry = rejected_fields & REPLICATE_GEOMETRY_KEYS
            if plan.get("repair_image_contract") and (rejected_geometry or current_key in rejected_fields or provider_error_dimension_max(text)):
                plan["image_contract_rejected"] = True
            if rejected_geometry and switch_to_wavespeed_schema_geometry(
                "rejected_fields=" + ",".join(sorted(rejected_geometry))
            ):
                continue
            schema_properties = set(((schema or {}).get("properties") or {}).keys())
            unsupported_geometry = {
                key for key in REPLICATE_GEOMETRY_KEYS
                if key in final_payload and key not in schema_properties
            }
            if (
                schema
                and unsupported_geometry
                and re.search(
                    r"invalid request|validation|unexpected|unknown|unsupported|not allowed|extra (?:field|input)|additional propert",
                    text,
                    re.I,
                )
                and switch_to_wavespeed_schema_geometry(
                    "validation_error_unsupported=" + ",".join(sorted(unsupported_geometry))
                )
            ):
                continue
            for format_key in ("output_format", "format"):
                if (
                    format_key in rejected_fields
                    and format_key not in prompt_direct_keys(plan)
                    and format_key not in provider_query_direct_param_payload("wavespeed", plan)
                    and format_key in final_payload
                ):
                    final_payload.pop(format_key, None)
                    logger.info(
                        "Wavespeed rejected unsupported format field '%s'; retrying provider default output.",
                        format_key,
                    )
                    break
            else:
                format_key = None
            if format_key:
                continue
            if retry_provider_source_output_format(
                "wavespeed", plan, final_payload, schema, text
            ):
                continue
            dimension_limits = provider_error_dimension_max(text)
            if dimension_limits:
                if not plan.get("repair_image_contract") and prompt_direct_keys(plan) & PROMPT_DIRECT_DIMENSION_KEYS:
                    raise RuntimeError(
                        "Wavespeed rejected explicit prompt --{} dimensions with hard margins "
                        f"{dimension_limits}. Direct parameters were not rewritten. Provider error: {text}"
                    )
                if apply_wavespeed_rejected_dimension_limits(dimension_limits):
                    continue
            if (
                "aspect_ratio" in rejected_fields
                and "aspect_ratio" not in prompt_direct_keys(plan)
                and "aspect_ratio" not in provider_query_direct_param_payload("wavespeed", plan)
                and "aspect_ratio" in final_payload
            ):
                final_payload.pop("aspect_ratio", None)
                logger.info(
                    "Wavespeed rejected aspect_ratio; retrying with the same calculated canvas and no aspect field."
                )
                continue
            # Keep async mode as the default. A model may still require the
            # synchronous API path; only an explicit provider error is allowed
            # to trigger this single pre-acceptance retry.
            if wavespeed_requires_sync_mode(text) and enable_provider_sync("provider_required_sync"):
                continue
            if not WAVESPEED_ADAPTIVE_RESUBMIT:
                logger.error(
                    "Wavespeed provider submit failed and adaptive resubmit is disabled; not retrying to avoid duplicate paid generations. error=%s",
                    text,
                )
                raise RuntimeError(f"Wavespeed API error; not retried to avoid duplicate billing: {text}")

            changed = False
            if re.search(r"(list|array).*(not|unsupported|invalid)|expected\s+(?:a\s+)?(?:string|str)", text, re.I):
                force_scalar_image = True
                continue

            lowered_error = text.lower()
            if error_suggests_input_image_transport(text) and switch_provider_input_to_proxy_url("error_text"):
                continue
            if (
                "base64" in lowered_error
                and re.search(r"unsupported|not supported|not support|invalid|failed|too large|exceed|payload|response|output", lowered_error, re.I)
                and disable_provider_base64("error_text")
            ):
                continue
            if (
                "sync" in lowered_error
                and re.search(r"unsupported|not supported|not support|invalid|failed|timeout|timed out|response", lowered_error, re.I)
                and disable_provider_sync("error_text")
            ):
                continue
            if "unknown error" in lowered_error:
                if disable_provider_base64("unknown_error"):
                    continue
                if disable_provider_sync("unknown_error"):
                    continue

            if error_suggests_size_delimiter_retry(text) and final_payload.get("size") and flip_plan_size_delimiter(plan, "wavespeed_error_text"):
                final_payload["size"] = plan["geometry"]["size"]
                continue

            for required_field in wavespeed_required_fields(text):
                if required_field in fallback_keys and current_key in final_payload:
                    fallback_keys.remove(required_field)
                    changed = move_image_key(required_field) or changed
                    break
            if changed:
                continue

            for field_name, replacement_value in wavespeed_allowed_value_fixes(text).items():
                if field_name in final_payload and final_payload.get(field_name) != replacement_value:
                    logger.info(
                        "Wavespeed: field '%s' value '%s' rejected, retrying with provider-allowed value '%s'.",
                        field_name,
                        final_payload.get(field_name),
                        replacement_value,
                    )
                    final_payload[field_name] = replacement_value
                    changed = True
            if changed:
                continue

            for field_name in wavespeed_rejected_fields(text):
                if field_name in prompt_direct_keys(plan):
                    logger.info("Wavespeed: prompt --{} direct param '%s' was rejected by provider; not stripping direct test param.", field_name)
                    raise RuntimeError(f"Wavespeed API error: {text}")
                if field_name in final_payload:
                    if schema and field_name in (schema.get("properties") or {}):
                        logger.info("Wavespeed: schema field '%s' rejected; disabling schema shaping and falling back to adaptive payload.", field_name)
                        tank_dashboard.schema_profile_invalidate("wavespeed", plan["model"], text)
                        WAVESPEED_SCHEMA_CACHE.pop(plan["model"], None)
                        schema = None
                        fallback_payload = {}
                        fallback_payload.update(plan["image_payload"])
                        fallback_payload.update(provider_direct_param_payload("wavespeed", plan))
                        for key, value in WAVESPEED_CRITICAL_FLAGS.items():
                            fallback_payload.setdefault(key, value)
                        fallback_payload.update(provider_geometry_payload("wavespeed", plan))
                        if current_key in final_payload:
                            fallback_payload[current_key] = final_payload[current_key]
                        final_payload.clear()
                        final_payload.update(fallback_payload)
                        normalize_wavespeed_output_format()
                        changed = True
                    elif field_name == current_key:
                        if transport_value_has_data_uri(final_payload.get(current_key)):
                            changed = switch_provider_input_to_proxy_url("rejected_image_field") or changed
                        if not changed and fallback_keys:
                            next_key = fallback_keys.pop(0)
                            changed = move_image_key(next_key) or changed
                    elif field_name == "enable_base64_output":
                        changed = disable_provider_base64("rejected_field") or changed
                    elif field_name == "enable_sync_mode":
                        changed = disable_provider_sync("rejected_field") or changed
                    else:
                        logger.info("Wavespeed: dropping rejected field '%s'.", field_name)
                        final_payload.pop(field_name, None)
                        changed = True
            if changed:
                continue

            raise RuntimeError(f"Wavespeed API error: {text}")
    raise RuntimeError(f"Wavespeed retries exhausted. Last error: {last_error}")


register_provider_driver("wavespeed", image_caller=run_wavespeed_caller)
