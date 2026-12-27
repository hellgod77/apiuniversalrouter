# Replicate owns this transport/schema cache. It is also persisted through the
# dashboard schema_profiles table; this dictionary is only a process-local fast path.
REPLICATE_SCHEMA_CACHE: Dict[str, Tuple[float, Dict[str, Any]]] = {}
REPLICATE_SCHEMA_CACHE_TTL_SECONDS = int(os.environ.get("TANK_REPLICATE_SCHEMA_CACHE_TTL", "3600"))


class ReplicatePredictionAcceptedError(RuntimeError):
    """A paid Replicate prediction exists and must never be submitted again."""

    def __init__(self, prediction_id, message):
        self.prediction_id = prediction_id or "unknown"
        super().__init__(
            f"Replicate prediction was already accepted (id={self.prediction_id}); "
            f"the proxy will not create another paid prediction. {message}"
        )


def run_replicate_rest(model_ref, payload, token, timeout_seconds):
    base_url = os.environ.get("REPLICATE_BASE_URL", "https://api.replicate.com").rstrip("/")
    inactivity_timeout, max_wait_seconds, poll_http_timeout = provider_poll_limits(timeout_seconds)
    wait_seconds = max(1, min(60, inactivity_timeout))
    headers = {
        "Authorization": f"Token {token}",
        "Content-Type": "application/json",
        "Prefer": f"wait={wait_seconds}",
    }
    ref = str(model_ref)
    if ":" in ref:
        _, version_id = ref.split(":", 1)
        url = f"{base_url}/v1/predictions"
        body = {"version": version_id, "input": payload}
    else:
        parts = ref.split("/", 1)
        if len(parts) != 2:
            raise RuntimeError(f"Invalid Replicate model reference for REST: {ref}")
        owner, name = parts
        url = f"{base_url}/v1/models/{owner}/{name}/predictions"
        body = {"input": payload}

    response = requests.post(url, json=body, headers=headers, timeout=(10, max_wait_seconds))
    if response.status_code not in (200, 201):
        raise RuntimeError(f"Replicate REST submit failed: HTTP {response.status_code}: {response.text}")
    prediction = response.json()
    prediction_id = prediction.get("id") or "unknown"
    logger.info("Replicate REST: prediction accepted id=%s", prediction_id)
    started_at = time.monotonic()
    last_activity_at = started_at
    try:
        while prediction.get("status") not in ("succeeded", "failed", "canceled"):
            timeout_error = provider_poll_timeout_error(
                "Replicate", prediction_id, started_at, last_activity_at, inactivity_timeout,
            )
            if timeout_error:
                raise timeout_error
            get_url = (prediction.get("urls") or {}).get("get")
            if not get_url:
                raise RuntimeError(f"response missing polling URL: {prediction}")
            time.sleep(1.0)
            try:
                response = requests.get(get_url, headers=headers, timeout=(10, poll_http_timeout))
                if response.status_code != 200:
                    logger.warning(
                        "Replicate REST: poll failed id=%s HTTP %s; continuing same prediction until inactivity timeout.",
                        prediction_id,
                        response.status_code,
                    )
                    continue
                prediction = response.json()
                last_activity_at = time.monotonic()
            except (requests.RequestException, ValueError) as exc:
                logger.warning(
                    "Replicate REST: poll transport failed id=%s; continuing same prediction until inactivity timeout. error=%s",
                    prediction_id,
                    exc,
                )
                continue
        if prediction.get("status") != "succeeded":
            raise RuntimeError(f"prediction failed: {prediction.get('error') or prediction}")
        output = prediction.get("output")
        if not output:
            raise RuntimeError(f"prediction succeeded but returned no output: {prediction}")
        return prediction
    except ReplicatePredictionAcceptedError:
        raise
    except Exception as exc:
        raise ReplicatePredictionAcceptedError(prediction_id, str(exc)) from exc


def prediction_to_dict(prediction):
    if isinstance(prediction, dict):
        return prediction
    for method_name in ("dict", "model_dump"):
        method = getattr(prediction, method_name, None)
        if callable(method):
            try:
                return method()
            except Exception:
                pass
    pass


    try:
        return dict(prediction)
    except Exception:
        pass
    return {
        "id": getattr(prediction, "id", None),
        "status": getattr(prediction, "status", None),
        "input": getattr(prediction, "input", None),
        "output": getattr(prediction, "output", None),
        "error": getattr(prediction, "error", None),
        "logs": getattr(prediction, "logs", None),
        "metrics": getattr(prediction, "metrics", None),
        "urls": getattr(prediction, "urls", None),
    }


def run_replicate_sdk_poll(model_ref, payload, token, timeout_seconds):
    inactivity_timeout, max_wait_seconds, _ = provider_poll_limits(timeout_seconds)
    poll_interval = float(os.environ.get("TANK_PROVIDER_POLL_INTERVAL_SECONDS", str(DEFAULT_PROVIDER_POLL_INTERVAL_SECONDS)))
    client = replicate.Client(api_token=token)
    ref = str(model_ref)
    create_kwargs = {"input": payload}
    if ":" in ref:
        _, version_id = ref.split(":", 1)
        create_kwargs["version"] = version_id
    else:
        create_kwargs["model"] = ref

    prediction = client.predictions.create(**create_kwargs)
    prediction_data = prediction_to_dict(prediction)
    prediction_id = prediction_data.get("id") or getattr(prediction, "id", None)
    if not prediction_id:
        raise ReplicatePredictionAcceptedError("unknown", f"create returned no prediction id: {prediction_data}")

    logger.info(
        "Replicate: polling prediction id=%s inactivity_timeout_seconds=%s max_wait_seconds=%s poll_interval=%s",
        prediction_id,
        inactivity_timeout,
        max_wait_seconds,
        poll_interval,
    )
    started_at = time.monotonic()
    last_activity_at = started_at
    poll_failures = 0
    try:
        while True:
            prediction_data = prediction_to_dict(prediction)
            status = str(prediction_data.get("status") or "").lower()
            output = prediction_data.get("output")
            error = prediction_data.get("error")
            if status in ("failed", "canceled", "cancelled"):
                raise RuntimeError(f"prediction failed status={status}: {error or prediction_data}")
            if output:
                logger.info("Replicate: prediction id=%s returned output status=%s", prediction_id, status or "unknown")
                return prediction_data
            if status == "succeeded":
                raise RuntimeError(f"prediction succeeded but returned no output: {prediction_data}")
            timeout_error = provider_poll_timeout_error(
                "Replicate", prediction_id, started_at, last_activity_at, inactivity_timeout,
            )
            if timeout_error:
                raise timeout_error
            time.sleep(max(0.25, poll_interval))
            try:
                prediction = client.predictions.get(prediction_id)
                last_activity_at = time.monotonic()
                poll_failures = 0
            except Exception as exc:
                poll_failures += 1
                status = getattr(exc,"status",None) or getattr(exc,"status_code",None)
                if poll_failures>=6 or status in {400,401,403,404,422}:
                    raise RuntimeError("Prediction status lookup failed: "+str(exc)) from exc
                logger.warning(
                    "Replicate: poll get failed id=%s; continuing to poll the same prediction. error=%s",
                    prediction_id,
                    exc,
                )
    except ReplicatePredictionAcceptedError:
        raise
    except Exception as exc:
        raise ReplicatePredictionAcceptedError(prediction_id, str(exc)) from exc


def replicate_model_owner_name(model_ref):
    ref = str(model_ref or "").strip()
    if ":" in ref:
        ref = ref.split(":", 1)[0]
    parts = ref.split("/")
    if len(parts) < 2:
        return None, None
    return parts[0], parts[1]


def replicate_resolve_schema_references(property_schema, schemas, seen=None):
    """Flatten local OpenAPI refs so enum-aware geometry can use them."""
    if not isinstance(property_schema, dict):
        return property_schema
    seen = set() if seen is None else set(seen)
    resolved = {}
    reference = str(property_schema.get("$ref") or "")
    if reference.startswith("#/components/schemas/"):
        name = reference.rsplit("/", 1)[-1]
        if name not in seen and isinstance(schemas.get(name), dict):
            seen.add(name)
            resolved.update(
                replicate_resolve_schema_references(schemas[name], schemas, seen)
            )
    for entry in property_schema.get("allOf") or []:
        if isinstance(entry, dict):
            resolved.update(replicate_resolve_schema_references(entry, schemas, seen))
    resolved.update(
        {key: value for key, value in property_schema.items() if key not in ("$ref", "allOf")}
    )
    return resolved


def replicate_input_schema_from_openapi(cache_key, openapi_schema, *, source_url, schema_version=None):
    """Normalize Replicate's OpenAPI Input shape for the provider adapter."""
    schemas = (
        ((openapi_schema or {}).get("components") or {}).get("schemas") or {}
    )
    input_schema = schemas.get("Input") or schemas.get("input") or {}
    properties = input_schema.get("properties") if isinstance(input_schema, dict) else None
    if not isinstance(properties, dict):
        return None
    properties = {
        key: replicate_resolve_schema_references(value, schemas)
        for key, value in properties.items()
    }
    result = {
        "model": cache_key,
        "properties": properties,
        "required": input_schema.get("required") or [],
        "schema_source": source_url,
    }
    if schema_version:
        result["schema_version"] = str(schema_version)
    return result


def replicate_public_schema_url(owner, name):
    base_url = os.environ.get("REPLICATE_PUBLIC_SCHEMA_BASE_URL", "https://replicate.com").rstrip("/")
    return f"{base_url}/{owner}/{name}/api/schema"


def replicate_public_input_schema_from_html(cache_key, html, *, source_url):
    """Read Replicate's public API-schema page without scraping visible docs text."""
    for match in re.finditer(
        r'<script[^>]+type=["\']application/json["\'][^>]*>(.*?)</script>',
        str(html or ""),
        flags=re.IGNORECASE | re.DOTALL,
    ):
        try:
            document = json.loads(match.group(1))
        except (TypeError, ValueError):
            continue
        version = document.get("version") if isinstance(document, dict) else None
        if not isinstance(version, dict):
            continue
        openapi_schema = ((version.get("_extras") or {}).get("dereferenced_openapi_schema"))
        result = replicate_input_schema_from_openapi(
            cache_key,
            openapi_schema,
            source_url=source_url,
            schema_version=version.get("id"),
        )
        if result:
            return result
    return None


def replicate_public_input_schema(cache_key, owner, name):
    """Fetch the model-published schema used by Replicate's own API page."""
    source_url = replicate_public_schema_url(owner, name)
    headers = {
        "Accept": "text/html,application/xhtml+xml",
        "User-Agent": f"TankProxy/{VERSION} schema-loader",
    }
    try:
        response = requests.get(source_url, headers=headers, timeout=(10, 30))
        if response.status_code != 200:
            logger.info(
                "Replicate public schema fetch failed model=%s status=%s",
                cache_key,
                response.status_code,
            )
            return None, source_url, f"HTTP {response.status_code}: {response.text[:500]}"
        result = replicate_public_input_schema_from_html(
            cache_key,
            response.text,
            source_url=source_url,
        )
        if not result:
            return None, source_url, "public schema page did not contain a dereferenced OpenAPI Input schema"
        return result, source_url, None
    except Exception as exc:
        return None, source_url, str(exc)


def replicate_input_schema(model_ref, token):
    owner, name = replicate_model_owner_name(model_ref)
    if not owner or not name:
        return None
    raw_model_ref = str(model_ref or "").strip()
    version_id = raw_model_ref.split(":", 1)[1].strip() if ":" in raw_model_ref else ""
    cache_key = f"{owner}/{name}:{version_id}" if version_id else f"{owner}/{name}"
    now = time.time()
    cached = REPLICATE_SCHEMA_CACHE.get(cache_key)
    public_source_url = replicate_public_schema_url(owner, name)
    if (
        cached
        and now - cached[0] < REPLICATE_SCHEMA_CACHE_TTL_SECONDS
        and (
            version_id
            or (cached[1] or {}).get("schema_source") == public_source_url
        )
    ):
        return cached[1]
    db_cached = tank_dashboard.schema_profile_get("replicate", cache_key)
    cache_expires_at = float((db_cached or {}).get("expires_at") or 0)
    public_error = None
    if not version_id:
        if (
            db_cached
            and db_cached.get("status") == "loaded"
            and cache_expires_at > now
            and isinstance(db_cached.get("schema"), dict)
            and db_cached.get("source_url") == public_source_url
        ):
            result = db_cached["schema"]
            REPLICATE_SCHEMA_CACHE[cache_key] = (now, result)
            return result
        public_schema, source_url, public_error = replicate_public_input_schema(cache_key, owner, name)
        if public_schema:
            REPLICATE_SCHEMA_CACHE[cache_key] = (now, public_schema)
            tank_dashboard.schema_profile_put(
                "replicate", cache_key, public_schema, normalized_schema_profile(public_schema),
                source_url, REPLICATE_SCHEMA_CACHE_TTL_SECONDS,
            )
            logger.info(
                "Replicate public schema loaded model=%s version=%s keys=%s required=%s",
                cache_key,
                public_schema.get("schema_version") or "unknown",
                list((public_schema.get("properties") or {}).keys()),
                public_schema["required"],
            )
            return public_schema

    # A version-pinned model must use its authenticated version schema. For
    # unpinned models, a public page can be unavailable or temporarily change
    # shape. Preserve the authenticated model API as the SDK-compatible fallback
    # and do not erase a still-valid cached fallback after a transient page error.
    if (
        db_cached
        and db_cached.get("status") == "loaded"
        and cache_expires_at > now
        and isinstance(db_cached.get("schema"), dict)
    ):
        result = db_cached["schema"]
        REPLICATE_SCHEMA_CACHE[cache_key] = (now, result)
        logger.info("Replicate using cached fallback schema model=%s source=%s", cache_key, db_cached.get("source_url"))
        return result

    base_url = os.environ.get("REPLICATE_BASE_URL", "https://api.replicate.com").rstrip("/")
    source_url = f"{base_url}/v1/models/{owner}/{name}"
    headers = {"Authorization": f"Bearer {token}", "Accept": "application/json"}
    try:
        response = requests.get(source_url, headers=headers, timeout=(10, 30))
        if response.status_code != 200:
            logger.info("Replicate schema fetch failed model=%s status=%s body=%s", cache_key, response.status_code, response.text[:300])
            tank_dashboard.schema_profile_error("replicate", cache_key, source_url, f"HTTP {response.status_code}: {response.text[:500]}")
            return None
        data = response.json()
        latest_version = data.get("latest_version") or {}
        result = replicate_input_schema_from_openapi(
            cache_key,
            latest_version.get("openapi_schema"),
            source_url=source_url,
            schema_version=latest_version.get("id"),
        )
        if not result:
            logger.info("Replicate schema missing Input.properties model=%s", cache_key)
            return None
        REPLICATE_SCHEMA_CACHE[cache_key] = (now, result)
        tank_dashboard.schema_profile_put(
            "replicate", cache_key, result, normalized_schema_profile(result),
            source_url, REPLICATE_SCHEMA_CACHE_TTL_SECONDS,
        )
        logger.info(
            "Replicate API fallback schema loaded model=%s keys=%s required=%s public_error=%s",
            cache_key, list((result.get("properties") or {}).keys()), result["required"], public_error,
        )
        return result
    except Exception as exc:
        logger.info("Replicate schema fetch error model=%s error=%s", cache_key, exc)
        tank_dashboard.schema_profile_error("replicate", cache_key, source_url, exc)
        return None


def replicate_schema_choose_image_key(schema, current_key):
    if not schema:
        return current_key
    properties = schema.get("properties") or {}
    if current_key in properties:
        return current_key
    for key in ("images", "image_input", "input_images", "input_image_urls", "reference_images", "image_references"):
        if key in properties:
            return key
    for key in ("image", "input_image", "image_url", "input_image_url", "image_b64", "image_base64", "reference_image", "image_reference", "control_image", "source", "mask", "mask_image"):
        if key in properties:
            return key
    return current_key


def replicate_schema_image_keys(schema):
    """Return image fields the downloaded Replicate model schema actually exposes."""
    properties = (schema or {}).get("properties") or {}
    return [key for key in IMAGE_KEYS if key in properties]


def replicate_schema_geometry_payload(plan, schema):
    payload = complete_schema_geometry_payload(plan, schema, include_aspect=True)
    if not payload:
        return payload
    properties = (schema or {}).get("properties") or {}
    result = dict(payload)
    aspect_schema = properties.get("aspect_ratio") or {}
    allowed_aspects = schema_allowed_values(aspect_schema)
    inferred_aspect = bool((plan.get("math_extra") or {}).get("_aspect_ratio_inferred_from_image"))
    target_aspect = str((plan.get("geometry") or {}).get("aspect_ratio") or "")
    match_input = next(
        (value for value in allowed_aspects if str(value).lower() == "match_input_image"),
        None,
    )
    if (
        result.get("aspect_ratio")
        and plan.get("mode") == "edit"
        and inferred_aspect
        and match_input is not None
        and target_aspect not in {str(value) for value in allowed_aspects}
    ):
        result["aspect_ratio"] = match_input
        logger.info(
            "Replicate schema maps unsupported inferred aspect %s to %s model=%s",
            target_aspect, match_input, plan.get("model"),
        )
    return result or None


def replicate_force_create_ar_geometry(plan):
    return False


def replicate_schema_has_size_enum(schema):
    if not schema:
        return False
    properties = schema.get("properties") or {}
    return "size" in properties and bool(schema_allowed_values(properties.get("size") or {}))


def replicate_schema_filter_payload(payload, schema):
    if not schema:
        return dict(payload), []
    properties = schema.get("properties") or {}
    allowed = set(properties.keys())
    filtered = {}
    dropped = []
    for key, value in payload.items():
        if key in allowed or key == "prompt" or key in REPLICATE_DIRECT_ALWAYS_FLAGS:
            filtered[key] = value
        else:
            dropped.append(key)
    return filtered, dropped



# =============================================================================
# PROVIDER BLOCK: REPLICATE
# =============================================================================
def run_replicate_caller(plan):
    if replicate is None:
        raise RuntimeError("Replicate package is not available")
    transport = selected_transport("replicate")
    current_key = plan["image_key"] or "images"
    fallback_keys = [
        "images", "image", "input_image", "input_images", "image_input",
        "image_url", "input_image_url", "input_image_urls", "image_b64", "image_base64",
        "control_image", "reference_image", "reference_images", "image_reference",
        "image_references", "reference", "source", "mask", "mask_image",
    ]
    fallback_keys = [key for key in fallback_keys if key != current_key]

    current_model = plan["model"]
    schema = plan["prefetched_schema"] if "prefetched_schema" in plan else replicate_input_schema(current_model,plan["token"])
    # Geometry retries may intentionally discard a stale schema profile. Keep
    # the initial profile for the separate image-delivery confirmation gate.
    delivery_schema = schema
    schema_image_key = replicate_schema_choose_image_key(schema, current_key)
    if schema and plan.get("mode") == "edit" and plan.get("image_key_forced"):
        schema_properties = (schema.get("properties") or {})
        if current_key not in schema_properties:
            valid_image_keys = replicate_schema_image_keys(schema)
            valid_text = ", ".join(valid_image_keys) if valid_image_keys else "none detected"
            raise ValueError(
                f"Replicate image key '{current_key}' was explicitly selected, but model "
                f"'{plan.get('model')}' does not expose that field. Schema image fields: "
                f"{valid_text}. Correct ?image_key=... or the model-prefix image tag before retrying."
            )
        logger.info(
            "REPLICATE EXPLICIT IMAGE KEY CONFIRMED model=%s image_key=%s schema_confirmed=True",
            plan.get("model"),
            current_key,
        )
    elif schema_image_key != current_key:
        logger.info("Replicate schema selected image key '%s' instead of default '%s'.", schema_image_key, current_key)
        current_key = schema_image_key

    base_payload = {}
    base_payload.update(plan["image_payload"])
    base_payload.update(provider_direct_param_payload("replicate", plan))
    if not plan.get("pure_mode"):
        base_payload = apply_provider_source_output_defaults(
            base_payload, schema, "replicate", known_format_key="output_format"
        )
    if current_key != (plan["image_key"] or "images"):
        old_key = plan["image_key"] or "images"
        if old_key in base_payload and current_key not in base_payload:
            base_payload[current_key] = base_payload.pop(old_key)
    if schema and not plan.get("pure_mode"):
        base_payload, schema_dropped = replicate_schema_filter_payload(base_payload, schema)
        logger.info(
            "Replicate schema filtered base payload model=%s allowed_keys=%s dropped_keys=%s kept_keys=%s",
            schema.get("model"),
            list((schema.get("properties") or {}).keys()),
            schema_dropped,
            list(base_payload.keys()),
        )

    prompt_schema = ((schema or {}).get("properties") or {}).get("prompt") or {}
    prompt_max_length = prompt_schema.get("maxLength")
    prompt_value = base_payload.get("prompt")
    if prompt_max_length is not None and isinstance(prompt_value, str):
        try:
            prompt_max_length = int(prompt_max_length)
        except (TypeError, ValueError):
            prompt_max_length = None
        if prompt_max_length and len(prompt_value) > prompt_max_length:
            raise ValueError(
                "Replicate prompt too long after proxy metadata injection: "
                f"{len(prompt_value)} characters; model maximum is {prompt_max_length}. "
                f"Shorten the user prompt by at least {len(prompt_value) - prompt_max_length} characters. "
                "The proxy did not truncate the prompt or submit a provider prediction."
            )

    image_property_schema = ((schema or {}).get("properties") or {}).get(current_key) or {}
    force_scalar_image = schema_property_type(image_property_schema) == "string"
    last_error = None
    replicate_geometry_profiles = REPLICATE_GEOMETRY_PROFILES
    geometry_profile_index = 0
    rejected_safety_fields = set()
    prompt_required_retry_used = False
    replicate_size_enum_override = None
    replicate_schema_geometry_fallback = bool(schema)
    saved_dimension_limits = dict(
        (plan.get("provider_runtime_profile") or {}).get("dimension_limits") or {}
    )
    # Provider hard margins are retry evidence, not first-attempt core rules.
    # Keep saved limits visible for diagnostics, but activate limits only when
    # this request receives a concrete provider rejection.
    replicate_dimension_limits = {}
    if saved_dimension_limits:
        logger.info(
            "Replicate saved hard margins retained for diagnostics only; first attempt uses uncapped core geometry model=%s saved_limits=%s",
            plan.get("model"),
            saved_dimension_limits,
        )

    def plan_prompt_fallback():
        planned_prompt = str((plan.get("image_payload") or {}).get("prompt") or "").strip()
        if planned_prompt:
            return planned_prompt
        if plan.get("mode") == "edit":
            return "Process the uploaded image according to the request."
        return "Generate one image according to the request."

    def current_replicate_geometry_payload():
        nonlocal schema, replicate_size_enum_override, replicate_schema_geometry_fallback
        if replicate_size_enum_override:
            payload = {"size": replicate_size_enum_override}
            if str(replicate_size_enum_override).lower() == "custom":
                geometry = plan.get("geometry") or {}
                payload["width"] = geometry.get("width")
                payload["height"] = geometry.get("height")
                payload["aspect_ratio"] = geometry.get("aspect_ratio")
            elif schema:
                properties = schema.get("properties") or {}
                if "aspect_ratio" in properties:
                    payload["aspect_ratio"] = schema_geometry_value(properties.get("aspect_ratio") or {}, "aspect_ratio", plan["geometry"])
            return apply_replicate_dimension_limits(payload)
        if schema and replicate_schema_geometry_fallback and not replicate_force_create_ar_geometry(plan):
            schema_geometry = replicate_schema_geometry_payload(plan, schema)
            return apply_replicate_dimension_limits(schema_geometry or {})
        payload = provider_geometry_payload("replicate", plan, "full")
        _, keys = replicate_geometry_profiles[geometry_profile_index]
        return apply_replicate_dimension_limits({key: value for key, value in payload.items() if key in keys})

    def apply_replicate_dimension_limits(payload):
        payload = dict(payload or {})
        if not replicate_dimension_limits:
            return payload
        geometry = plan.get("geometry") or {}
        width = int(payload.get("width") or geometry.get("width") or 0)
        height = int(payload.get("height") or geometry.get("height") or 0)
        if not width or not height:
            return payload
        limited_width, limited_height, changed = dimensions_within_provider_limits(
            width, height, replicate_dimension_limits
        )
        if not changed:
            return payload
        if "width" in payload:
            payload["width"] = limited_width
        if "height" in payload:
            payload["height"] = limited_height
        if "size" in payload and re.fullmatch(r"\d+\s*[xX*]\s*\d+", str(payload.get("size") or "")):
            delimiter = "*" if "*" in str(payload["size"]) else "x"
            payload["size"] = f"{limited_width}{delimiter}{limited_height}"
        logger.info(
            "Replicate learned hard margin applied model=%s original=%sx%s limited=%sx%s limits=%s",
            plan.get("model"), width, height, limited_width, limited_height, replicate_dimension_limits,
        )
        return payload

    def current_replicate_geometry_profile():
        nonlocal schema, replicate_size_enum_override, replicate_schema_geometry_fallback
        if plan.get("pure_mode"):
            return "pure_prompt_payload"
        if replicate_size_enum_override:
            return "enum_size_retry"
        if replicate_force_create_ar_geometry(plan):
            return f"forced_create_ar:{replicate_geometry_profiles[geometry_profile_index][0]}"
        if schema and replicate_schema_geometry_fallback:
            return "schema_retry"
        return replicate_geometry_profiles[geometry_profile_index][0]

    def current_replicate_safety_payload():
        if plan.get("pure_mode"):
            return {}
        payload = dict(REPLICATE_CRITICAL_FLAGS)
        payload.update(provider_safety_payload("replicate", plan, schema))
        for field_name in rejected_safety_fields:
            payload.pop(field_name, None)
        return payload

    def call_replicate(model_ref, send_payload):
        if transport == "rest":
            return run_replicate_rest(model_ref, send_payload, plan["token"], plan["timeout_seconds"])
        return run_replicate_sdk_poll(model_ref, send_payload, plan["token"], plan["timeout_seconds"])

    def resolve_model_version(model_ref):
        if ":" in str(model_ref):
            return model_ref
        try:
            client = replicate.Client(api_token=plan["token"])
            model = client.models.get(model_ref)
            versions = model.versions.list()
            if versions:
                return f"{model.owner}/{model.name}:{versions[0].id}"
        except Exception as exc:
            logger.warning("Replicate model version resolve failed for %s: %s", model_ref, exc)
        return model_ref

    def replicate_rejected_fields(error_text):
        fields = set()
        fields.update(re.findall(
            r"(?:Unexpected|Unknown|Invalid|Unrecognized)\s+"
            r"(?:field|input|parameter)[s]?[\s:]+['\"]?"
            r"([a-zA-Z_][a-zA-Z0-9_]*)['\"]?",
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

    def replicate_required_fields(error_text):
        fields = provider_error_required_fields(error_text)
        if re.search(r"input[:.]\s*prompt\s+is\s+required|prompt\s+is\s+required", error_text, re.I):
            fields.add("prompt")
        return fields

    def move_image_key(next_key):
        nonlocal current_key, force_scalar_image
        if current_key not in base_payload:
            return False
        logger.info("Replicate: image field '%s' rejected, retrying with '%s'.", current_key, next_key)
        base_payload[next_key] = base_payload.pop(current_key)
        current_key = next_key
        force_scalar_image = False
        return True

    def switch_provider_input_to_proxy_url(reason):
        nonlocal current_key, fallback_keys, force_scalar_image
        if current_key not in base_payload:
            return False
        if not transport_value_has_data_uri(base_payload.get(current_key)):
            return False
        proxy_variant = materialize_provider_proxy_url_variant(
            plan.get("provider"),
            current_key,
            next((variant.get("items") for variant in plan.get("image_variants", []) if variant.get("name") == "proxy_url_lazy"), []),
            next((variant.get("headers") for variant in plan.get("image_variants", []) if variant.get("name") == "proxy_url_lazy"), None),
        )
        if not proxy_variant:
            logger.info("Replicate: provider requested URL-style image input, but no public proxy URL fallback is available.")
            return False
        logger.info("Replicate: image transport '%s' rejected, retrying provider input with proxy URL. reason=%s", current_key, reason)
        base_payload.pop(current_key, None)
        current_key = proxy_variant.get("key") or current_key
        base_payload[current_key] = proxy_variant["value"]
        fallback_keys = [key for key in fallback_keys if key != current_key]
        force_scalar_image = False
        return True

    def remember_successful_replicate_shape(send_payload):
        controls = {}
        if plan.get("mode") == "edit" and current_key in send_payload:
            controls["image_key"] = current_key
            controls["provider_input_mode"] = (
                "b64" if transport_value_has_data_uri(send_payload.get(current_key)) else "url"
            )
        learned = dict(plan.get("learned_provider_profile") or {})
        if controls:
            learned["controls"] = {**dict(learned.get("controls") or {}), **controls}
        if learned:
            plan["learned_provider_profile"] = learned

    logger.info(
        "REPLICATE URI SILO transport=%s model=%s geometry_profile=%s geometry=%s safety=%s param_keys=%s keys=%s",
        transport,
        current_model,
        current_replicate_geometry_profile(),
        current_replicate_geometry_payload(),
        current_replicate_safety_payload(),
        list(provider_direct_param_payload("replicate", plan).keys()),
        list(base_payload.keys()) + list(current_replicate_safety_payload().keys()) + list(current_replicate_geometry_payload().keys()),
    )

    replicate_submission_limit = max(1, min(3, int(plan["provider_retries"])))
    if int(plan["provider_retries"]) > replicate_submission_limit:
        logger.warning(
            "Replicate paid submission attempts capped at %s (requested=%s).",
            replicate_submission_limit,
            plan["provider_retries"],
        )
    for attempt_number in range(1, replicate_submission_limit + 1):
        send_payload = dict(base_payload)
        if not str(send_payload.get("prompt") or "").strip():
            restored_prompt = plan_prompt_fallback()
            send_payload["prompt"] = restored_prompt
            base_payload["prompt"] = restored_prompt
            logger.info("Replicate: prompt was missing before provider attempt; restored prompt. prompt_chars=%s", len(restored_prompt))
        if not plan.get("pure_mode"):
            send_payload.update(current_replicate_safety_payload())
            send_payload.update(current_replicate_geometry_payload())
            send_payload = apply_skill_provider_params("replicate", plan, send_payload, schema=schema)
            send_payload = apply_query_direct_params("replicate", plan, send_payload)
            send_payload = enforce_single_output_default("replicate", plan, send_payload, schema)
            send_payload = apply_provider_output_mode("replicate", plan, send_payload)
            send_payload = apply_prompt_direct_params("replicate", plan, send_payload)
            send_payload = apply_schema_checked_override(plan,send_payload,schema)
            send_payload = enforce_single_output_default("replicate", plan, send_payload, schema)
        if force_scalar_image and current_key in send_payload and isinstance(send_payload[current_key], list) and len(send_payload[current_key]) == 1:
            send_payload[current_key] = send_payload[current_key][0]
        validate_provider_image_submission(
            "replicate", plan, send_payload, current_key, delivery_schema
        )
        logger.info(
            "REPLICATE HOST PARAMS attempt=%s transport=%s model=%s image_key=%s scalar_image=%s safety=%s geometry_profile=%s geometry=%s param_keys=%s final_keys=%s",
            attempt_number,
            transport,
            current_model,
            current_key,
            force_scalar_image,
            current_replicate_safety_payload(),
            current_replicate_geometry_profile(),
            current_replicate_geometry_payload(),
            [key for key in base_payload.keys() if key != "prompt" and key not in IMAGE_KEYS],
            list(send_payload.keys()),
        )
        logger.debug(
            "REPLICATE PROVIDER ATTEMPT PAYLOAD transport=%s model=%s payload=%s",
            transport,
            current_model,
            send_payload,
        )
        try:
            tank_dashboard.record_provider_attempt(
                plan.get("request_id"),
                "replicate",
                current_model,
                send_payload,
                attempt=attempt_number,
                transport=transport,
            )
            result = call_replicate(current_model, send_payload)
            logger.info(
                "REPLICATE ACCEPTED HOST PARAMS attempt=%s model=%s geometry_profile=%s safety=%s final_payload=%s",
                attempt_number,
                current_model,
                current_replicate_geometry_profile(),
                current_replicate_safety_payload(),
                send_payload,
            )
            remember_successful_replicate_shape(send_payload)
            remember_successful_client_image_defaults("replicate", plan, send_payload)
            return result
        except ReplicatePredictionAcceptedError:
            logger.error(
                "Replicate prediction was accepted on attempt=%s; refusing all resubmission.",
                attempt_number,
            )
            raise
        except Exception as exc:
            text = str(exc)
            last_error = text
            if plan.get("pure_mode"):
                raise RuntimeError(
                    f"Replicate rejected exclusive --{{{{...}}}} provider payload without rewrite: {text}"
                ) from exc
            if re.search(
                r"input\.prompt.*(?:string length|too long|max(?:imum)?(?:[_ ]length)?)",
                text,
                re.I | re.S,
            ):
                raise ValueError(
                    "Replicate prompt too long; the provider rejected it and the proxy did not "
                    f"modify or resubmit it. Provider error: {text}"
                ) from exc
            changed = False
            if ("invalid model_version" in text.lower() or "invalid reference to model version" in text.lower()) and ":" not in str(current_model):
                resolved = resolve_model_version(current_model)
                if resolved != current_model:
                    logger.info("Replicate: resolved model version %s -> %s", current_model, resolved)
                    current_model = resolved
                    continue
            if re.search(r"(list|array).*(not|unsupported|invalid)|expected\s+(?:a\s+)?(?:string|str)", text, re.I):
                force_scalar_image = True
                continue
            if error_suggests_input_image_transport(text) and switch_provider_input_to_proxy_url("error_text"):
                continue

            if retry_provider_source_output_format(
                "replicate", plan, base_payload, schema, text
            ):
                continue

            allowed_size_values = provider_error_allowed_values(text, "size")
            if allowed_size_values and current_replicate_geometry_payload().get("size"):
                output_k = math.sqrt(max(1.0, float(plan["geometry"]["width"]) * float(plan["geometry"]["height"]))) / 1024.0
                replacement_size = "custom" if any(str(value).lower() == "custom" for value in allowed_size_values) else nearest_schema_enum_value({"enum": allowed_size_values}, output_k, "k")
                if replacement_size and replacement_size != current_replicate_geometry_payload().get("size"):
                    replicate_size_enum_override = replacement_size
                    logger.info(
                        "Replicate: provider rejected pixel size; retrying with allowed enum size '%s' from %s.",
                        replacement_size,
                        allowed_size_values,
                    )
                    continue

            if error_suggests_size_delimiter_retry(text) and current_replicate_geometry_payload().get("size") and flip_plan_size_delimiter(plan, "replicate_error_text"):
                continue

            dimension_limits = provider_error_dimension_max(text)
            if dimension_limits and any(field in REPLICATE_GEOMETRY_KEYS for field in dimension_limits):
                if prompt_direct_keys(plan) & PROMPT_DIRECT_DIMENSION_KEYS:
                    raise RuntimeError(
                        "Replicate rejected prompt-direct dimensions with limits "
                        f"{dimension_limits}. Direct --{{...}} parameters are absolute and were not rewritten. "
                        f"Provider error: {text}"
                    )
                current_geometry = current_replicate_geometry_payload()
                current_width = int(current_geometry.get("width") or plan["geometry"].get("width") or 0)
                current_height = int(current_geometry.get("height") or plan["geometry"].get("height") or 0)
                _, _, can_reduce = dimensions_within_provider_limits(
                    current_width, current_height, dimension_limits
                )
                if can_reduce:
                    replicate_dimension_limits.update(dimension_limits)
                    learned = dict(plan.get("learned_provider_profile") or {})
                    learned["dimension_limits"] = {
                        **dict(learned.get("dimension_limits") or {}),
                        **replicate_dimension_limits,
                    }
                    plan["learned_provider_profile"] = learned
                    logger.info(
                        "Replicate rejected provider dimensions; retrying within reported hard margins %s.",
                        replicate_dimension_limits,
                    )
                    continue
                raise RuntimeError(
                    "Replicate rejected the calculated client pixel budget with dimension limits "
                    f"{dimension_limits}, but no smaller valid geometry could be derived. Provider error: {text}"
                )

            for required_field in replicate_required_fields(text):
                if required_field == "prompt" and not prompt_required_retry_used:
                    prompt_required_retry_used = True
                    restored_prompt = plan_prompt_fallback()
                    base_payload["prompt"] = restored_prompt
                    logger.info(
                        "Replicate: provider reported required prompt missing; restoring prompt and retrying. prompt_chars=%s",
                        len(restored_prompt),
                    )
                    changed = True
                    break
                if required_field in fallback_keys and current_key in base_payload:
                    fallback_keys.remove(required_field)
                    changed = move_image_key(required_field) or changed
                    break
            if changed:
                continue

            rejected_fields = replicate_rejected_fields(text)
            schema_properties = set(((schema or {}).get("properties") or {}).keys())
            unsupported_geometry = {
                key for key in REPLICATE_GEOMETRY_KEYS
                if key in current_replicate_geometry_payload() and key not in schema_properties
            }
            if (
                schema
                and not plan.get("pure_mode")
                and not replicate_schema_geometry_fallback
                and (
                    rejected_fields & REPLICATE_GEOMETRY_KEYS
                    or (
                        unsupported_geometry
                        and re.search(
                            r"invalid input|validation|unexpected|unknown|unsupported|not allowed|extra (?:field|input)|additional propert",
                            text,
                            re.I,
                        )
                    )
                )
            ):
                replicate_schema_geometry_fallback = True
                logger.info(
                    "Replicate rejected complete core geometry; retrying schema geometry rejected=%s unsupported=%s schema_geometry=%s",
                    sorted(rejected_fields & REPLICATE_GEOMETRY_KEYS),
                    sorted(unsupported_geometry),
                    replicate_schema_geometry_payload(plan, schema),
                )
                continue

            for field_name in rejected_fields:
                if field_name in prompt_direct_keys(plan):
                    logger.info("Replicate: prompt --{} direct param '%s' was rejected by provider; not stripping direct test param.", field_name)
                    raise RuntimeError(f"Replicate API error: {text}")
                if field_name in REPLICATE_GEOMETRY_KEYS:
                    if schema:
                        tank_dashboard.schema_profile_invalidate("replicate", current_model, text)
                        REPLICATE_SCHEMA_CACHE.pop(current_model.split(":", 1)[0], None)
                        schema = None
                        replicate_schema_geometry_fallback = False
                        if geometry_profile_index < len(replicate_geometry_profiles) - 1:
                            geometry_profile_index += 1
                        logger.info(
                            "Replicate: schema retry geometry field '%s' rejected; disabling schema geometry and falling back to adaptive profile=%s.",
                            field_name,
                            current_replicate_geometry_profile(),
                        )
                        changed = True
                        break
                    if geometry_profile_index < len(replicate_geometry_profiles) - 1:
                        geometry_profile_index += 1
                        logger.info(
                            "Replicate: geometry field '%s' rejected, retrying geometry_profile=%s geometry=%s.",
                            field_name,
                            current_replicate_geometry_profile(),
                            current_replicate_geometry_payload(),
                        )
                        changed = True
                        break
                elif field_name in current_replicate_safety_payload():
                    rejected_safety_fields.add(field_name)
                    logger.info(
                        "Replicate: safety field '%s' rejected, retrying without rejected field. safety=%s.",
                        field_name,
                        current_replicate_safety_payload(),
                    )
                    changed = True
                    break
                elif field_name in base_payload:
                    if field_name == current_key:
                        if transport_value_has_data_uri(base_payload.get(current_key)):
                            changed = switch_provider_input_to_proxy_url("rejected_image_field") or changed
                        if not changed and fallback_keys:
                            next_key = fallback_keys.pop(0)
                            changed = move_image_key(next_key) or changed
                    else:
                        logger.info("Replicate: dropping rejected field '%s'", field_name)
                        base_payload.pop(field_name, None)
                        changed = True
            if changed:
                continue

            raise RuntimeError(f"Replicate API error: {text}")
    raise RuntimeError(f"Replicate retries exhausted. Last error: {last_error}")


register_provider_driver("replicate", image_caller=run_replicate_caller)
