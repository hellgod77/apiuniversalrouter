# =============================================================================
# ISOLATED CALLERS
# =============================================================================
PROVIDER_IMAGE_CALLERS = {}


def provider_poll_limits(timeout_seconds=None):
    """Return inactivity, absolute, and per-poll HTTP wait budgets in seconds."""
    try:
        inactivity_seconds = max(
            1,
            int(timeout_seconds or DEFAULT_PROVIDER_TIMEOUT_SECONDS),
        )
    except Exception:
        inactivity_seconds = DEFAULT_PROVIDER_TIMEOUT_SECONDS
    try:
        max_wait_seconds = max(
            inactivity_seconds,
            int(os.environ.get("TANK_PROVIDER_MAX_WAIT_SECONDS", DEFAULT_PROVIDER_MAX_WAIT_SECONDS)),
        )
    except Exception:
        max_wait_seconds = max(inactivity_seconds, DEFAULT_PROVIDER_MAX_WAIT_SECONDS)
    try:
        poll_http_timeout_seconds = max(
            30,
            int(os.environ.get(
                "TANK_PROVIDER_POLL_HTTP_TIMEOUT_SECONDS",
                DEFAULT_PROVIDER_POLL_HTTP_TIMEOUT_SECONDS,
            )),
        )
    except Exception:
        poll_http_timeout_seconds = DEFAULT_PROVIDER_POLL_HTTP_TIMEOUT_SECONDS
    return inactivity_seconds, max_wait_seconds, poll_http_timeout_seconds


def provider_poll_timeout_error(provider_slug, task_id, started_at, last_activity_at, timeout_seconds):
    """Return a timeout only after polling goes quiet or exceeds the safety ceiling."""
    inactivity_seconds, max_wait_seconds, _ = provider_poll_limits(timeout_seconds)
    now = time.monotonic()
    elapsed_seconds = now - started_at
    inactive_seconds = now - last_activity_at
    if elapsed_seconds >= max_wait_seconds:
        return TimeoutError(
            f"{provider_slug} task {task_id} exceeded the {max_wait_seconds}-second maximum wait "
            f"after {elapsed_seconds:.1f} seconds; no replacement task was submitted."
        )
    if inactive_seconds >= inactivity_seconds:
        return TimeoutError(
            f"{provider_slug} task {task_id} stopped returning valid poll responses for "
            f"{inactive_seconds:.1f} seconds (inactivity limit {inactivity_seconds}s); "
            "no replacement task was submitted."
        )
    return None


def register_provider_driver(slug, image_caller=None):
    normalized = str(slug or "").strip().lower()
    if not normalized:
        raise ValueError("Provider driver slug is required.")
    if image_caller is not None and not callable(image_caller):
        raise TypeError("Provider image caller must be callable.")
    if image_caller is not None:
        PROVIDER_IMAGE_CALLERS[normalized] = image_caller
    return normalized


def provider_safety_enabled(plan):
    """Safety filtering is opt-in; no query means permissive provider mode."""
    return bool((plan.get("query_controls") or {}).get("safety_enabled", False))


def provider_safety_payload(provider_slug, plan, schema=None):
    enabled = provider_safety_enabled(plan)
    slug = str(provider_slug or "").strip().lower()
    properties = dict((schema or {}).get("properties") or {})

    if slug == "replicate":
        if "enable_safety_checker" in properties and "disable_safety_checker" not in properties:
            return {"enable_safety_checker": enabled}
        return {"disable_safety_checker": not enabled}
    if slug == "wavespeed":
        if "enable_safety_checker" in properties:
            return {"enable_safety_checker": enabled}
        if "disable_safety_checker" in properties:
            return {"disable_safety_checker": not enabled}
        if "safe_mode" in properties:
            return {"safe_mode": enabled}
        return {}
    if slug in ("huggingface", "hf"):
        return {"disable_safety_checker": not enabled}
    if slug == "venice":
        return {"safe_mode": enabled}
    return {}


def provider_param_payload(provider_slug, plan):
    image_key = plan.get("image_key") or "images"
    protected = {"prompt", image_key}
    protected.update(IMAGE_KEYS)
    cleaned = {}
    for key, value in (plan.get("param_payload") or {}).items():
        if value is None or key in protected or key in LOCAL_CONTROL_KEYS:
            continue
        if provider_slug == "wavespeed" and key in WAVESPEED_BLOCKED_PARAMS:
            logger.info("Wavespeed: skipping provider-incompatible param '%s'.", key)
            continue
        if key in GEOMETRY_PARAM_KEYS:
            logger.info("Provider geometry owns '%s'; appending geometry at provider handoff.", key)
            continue
        cleaned[key] = value
    return cleaned


def provider_direct_param_payload(provider_slug, plan):
    direct = {}
    protected = {"prompt", plan.get("image_key") or "images"}
    protected.update(IMAGE_KEYS)
    provider_local_controls = set(LOCAL_CONTROL_KEYS)
    provider_local_controls.discard("response_format")
    for key, value in (plan.get("direct_param_payload") or plan.get("param_payload") or {}).items():
        if value is None:
            continue
        if plan.get("pure_mode"):
            if key in protected or key in provider_local_controls:
                logger.info("Pure --{{}} provider param '%s' is protected/local and will not be sent.", key)
                continue
            direct[key] = value
            continue
        if provider_slug == "replicate" and key == "safety_tolerance":
            logger.info("Replicate: skipping client/additional safety_tolerance; use prompt --{} to test this provider param explicitly.")
            continue
        if key in protected or key in provider_local_controls:
            continue
        if key in GEOMETRY_PARAM_KEYS:
            logger.info("Provider geometry owns direct param '%s'; appending geometry at provider handoff.", key)
            continue
        direct[key] = value
    return direct


def provider_skill_param_payload(provider_slug, plan, schema=None):
    """Return the model-aware data overlay supplied by the active skill.

    Unlike ordinary client extras, skill fields are allowed to include a
    provider's geometry-shaped names (for example ``resolution`` or a
    model-specific megapixel field). The provider schema is the guardrail when
    one is available; prompt ``--{...}`` still has the final word.
    """
    direct = {}
    protected = {"prompt", plan.get("image_key") or "images"}
    protected.update(IMAGE_KEYS)
    provider_local_controls = set(LOCAL_CONTROL_KEYS)
    provider_local_controls.discard("response_format")
    properties = set(((schema or {}).get("properties") or {}).keys()) if schema else None
    for key, value in (plan.get("skill_provider_param_payload") or {}).items():
        cleaned_key = str(key or "").strip()
        if value is None or not cleaned_key:
            continue
        if cleaned_key in protected or cleaned_key in provider_local_controls:
            logger.info("Skill provider param '%s' is protected/local and will not be sent.", cleaned_key)
            continue
        if properties is not None and cleaned_key not in properties and cleaned_key not in WAVESPEED_API_LEVEL_FLAGS:
            logger.info(
                "Skill provider param '%s' dropped by model schema provider=%s model=%s.",
                cleaned_key,
                provider_slug,
                plan.get("model"),
            )
            continue
        if provider_slug == "wavespeed" and cleaned_key in WAVESPEED_BLOCKED_PARAMS:
            logger.info("Wavespeed: skipping skill-incompatible param '%s'.", cleaned_key)
            continue
        direct[cleaned_key] = value
    return direct


def apply_skill_provider_params(provider_slug, plan, payload, schema=None):
    """Apply a bounded skill overlay before explicit prompt JSON is applied."""
    direct = provider_skill_param_payload(provider_slug, plan, schema=schema)
    if not direct:
        return payload
    overwritten = [
        key for key in direct
        if key in payload and payload.get(key) != direct.get(key)
    ]
    payload.update(direct)
    logger.info(
        "SKILL PARAMS MERGED provider=%s keys=%s overwritten=%s final_keys=%s",
        provider_slug,
        list(direct.keys()),
        overwritten,
        list(payload.keys()),
    )
    return payload


def provider_prompt_direct_param_payload(provider_slug, plan):
    direct = {}
    protected = {"prompt", plan.get("image_key") or "images"}
    protected.update(IMAGE_KEYS)
    provider_local_controls = set(LOCAL_CONTROL_KEYS)
    provider_local_controls.discard("response_format")
    for key, value in (plan.get("prompt_direct_param_payload") or {}).items():
        if value is None:
            continue
        if key in protected or key in provider_local_controls:
            logger.info("Prompt --{} direct param '%s' is protected/local and will not be sent.", key)
            continue
        direct[key] = value
    if direct:
        logger.info("PROMPT --{} DIRECT PROVIDER PAYLOAD provider=%s keys=%s", provider_slug, list(direct.keys()))
    return direct


def provider_query_direct_param_payload(provider_slug, plan):
    direct = {}
    protected = {"prompt", "model", plan.get("image_key") or "images"}
    protected.update(IMAGE_KEYS)
    for key, value in (plan.get("query_direct_param_payload") or {}).items():
        if value is None:
            continue
        cleaned_key = str(key or "").strip()
        if (
            not cleaned_key
            or cleaned_key in LOCAL_CONTROL_KEYS
            or cleaned_key in protected
        ):
            if cleaned_key:
                logger.info(
                    "Query provider param '%s' is protected/local and will not be sent.",
                    cleaned_key,
                )
            continue
        direct[cleaned_key] = value
    if provider_slug in ("huggingface", "hf") and "safety" in direct:
        safety_enabled = parse_boolish(direct.pop("safety"), True)
        direct["disable_safety_checker"] = not safety_enabled
    if direct:
        logger.info(
            "QUERY DIRECT PROVIDER PAYLOAD provider=%s keys=%s",
            provider_slug,
            list(direct.keys()),
        )
    return direct


def apply_query_direct_params(provider_slug, plan, payload):
    query_direct = provider_query_direct_param_payload(provider_slug, plan)
    if not query_direct:
        return payload
    size_set = dict((plan.get("query_controls") or {}).get("provider_size_set") or {})
    removed_geometry = []
    if size_set:
        selected_key = str(size_set.get("key") or "")
        for conflict_key in (
            "size", "width", "height", "resolution",
            "megapixels", "mp", "num_megapixels", "megapixel_count",
            "output_megapixels",
        ):
            if conflict_key != selected_key and conflict_key in payload:
                payload.pop(conflict_key, None)
                removed_geometry.append(conflict_key)
    overwritten = [
        key for key in query_direct
        if key in payload and payload.get(key) != query_direct.get(key)
    ]
    payload.update(query_direct)
    logger.info(
        "QUERY PARAMS MERGED AT FINAL PROVIDER HANDOFF provider=%s keys=%s overwritten=%s removed_geometry=%s",
        provider_slug,
        list(query_direct.keys()),
        overwritten,
        removed_geometry,
    )
    return payload


def image_transport_value_present(value):
    if value is None:
        return False
    if isinstance(value, (list, tuple, set)):
        return any(image_transport_value_present(item) for item in value)
    if isinstance(value, (bytes, bytearray, memoryview)):
        return len(value) > 0
    return bool(str(value).strip())


def validate_provider_image_submission(provider_slug, plan, payload, image_key, schema=None):
    if plan.get("mode") != "edit" or not plan.get("source_image_count"):
        return
    ack_mode = str(plan.get("image_ack_mode") or "required").strip().lower()
    if ack_mode == "off":
        return
    if image_key not in payload or not image_transport_value_present(payload.get(image_key)):
        raise ValueError(
            f"Image delivery stopped before provider submission: outgoing field '{image_key}' is missing or empty."
        )

    properties = (schema or {}).get("properties") or {}
    schema_candidates = [key for key in IMAGE_KEYS if key in properties]
    schema_confirmed = bool(properties and image_key in properties)
    if ack_mode == "strict" and provider_slug in ("replicate","wavespeed"):
        from image_repair import ImagePreflightError
        remembered = plan.get("verified_image_contract") or {}
        if (not properties and (plan.get("repair_image_contract") or plan.get("remember_image_contract"))
                and remembered.get("image_key") == image_key):
            schema_confirmed = True
        if not schema_confirmed:
            if not properties:
                message = (f"{provider_slug} did not provide a schema to verify image field '{image_key}'. "
                           "Tank has no verified mapping for this edit. Refresh the model schema or try later.")
                code, wait = "image_schema_unavailable", 15
            else:
                message = (f"'{image_key}' is not an image input in the {provider_slug} schema. "
                           f"Available image fields: {', '.join(schema_candidates) or 'none'}.")
                code, wait = "invalid_image_field", 0
            if plan.get("provider_submit_attempted"):
                raise ValueError(message)
            raise ImagePreflightError(code,message,retry_after=wait)

    value = payload.get(image_key)
    values = value if isinstance(value, (list, tuple)) else [value]
    transport = "b64" if any(
        isinstance(item, str) and (item.startswith("data:") or re.fullmatch(r"[A-Za-z0-9+/=_-]{64,}", item.strip()))
        for item in values if item is not None
    ) else "url_or_binary"
    plan["image_delivery"] = {
        "provider": provider_slug,
        "image_key": image_key,
        "image_count": len([item for item in values if image_transport_value_present(item)]),
        "transport": transport,
        "schema_confirmed": schema_confirmed,
        "ack_mode": ack_mode,
    }
    logger.info(
        "IMAGE DELIVERY PREFLIGHT provider=%s key=%s count=%s transport=%s schema_confirmed=%s ack_mode=%s",
        provider_slug, image_key, plan["image_delivery"]["image_count"], transport, schema_confirmed, ack_mode,
    )


def verify_provider_image_result(provider_slug, plan, raw_output):
    if plan.get("mode") != "edit" or not plan.get("source_image_count"):
        return
    delivery = dict(plan.get("image_delivery") or {})
    if str(plan.get("image_ack_mode") or "required").lower() == "off":
        return
    if not delivery:
        raise RuntimeError("Provider returned output without a recorded image-delivery preflight.")

    if provider_slug == "replicate" and isinstance(raw_output, dict):
        echoed_input = raw_output.get("input")
        if isinstance(echoed_input, dict):
            echoed_key = next(
                (key for key in [delivery.get("image_key"), *IMAGE_KEYS]
                 if key and image_transport_value_present(echoed_input.get(key))),
                None,
            )
            if not echoed_key:
                raise RuntimeError(
                    "Replicate completed a prediction but its accepted input contains no source image. "
                    "The proxy rejected the ungrounded result."
                )
            delivery["provider_echo_key"] = echoed_key
        metrics = raw_output.get("metrics") or {}
        if isinstance(metrics, dict):
            image_counts = []
            for key, value in metrics.items():
                if "image_input" in str(key).lower() and "count" in str(key).lower():
                    try:
                        image_counts.append(float(value))
                    except Exception:
                        pass
            if image_counts and max(image_counts) <= 0:
                raise RuntimeError(
                    "Replicate reported zero input images after completion. The proxy rejected the ungrounded result."
                )
            if image_counts:
                delivery["provider_metric_image_count"] = max(image_counts)

    delivery["provider_completed"] = True
    plan["image_delivery"] = delivery
    logger.info("IMAGE DELIVERY ACKNOWLEDGED provider=%s evidence=%s", provider_slug, delivery)


def apply_provider_output_mode(provider_slug, plan, payload):
    mode = str(plan.get("provider_output_mode") or "auto").strip().lower()
    if mode == "url":
        if provider_slug == "wavespeed":
            payload["enable_base64_output"] = False
        if str(payload.get("response_format") or "").lower() in ("b64", "base64", "b64_json"):
            payload.pop("response_format", None)
        if provider_slug == "venice":
            payload["return_binary"] = False
    elif mode == "b64" and provider_slug == "wavespeed":
        payload["enable_base64_output"] = True
    return payload


def apply_prompt_direct_params(provider_slug, plan, payload):
    prompt_direct = provider_prompt_direct_param_payload(provider_slug, plan)
    if not prompt_direct:
        return payload
    overwritten = [key for key in prompt_direct if key in payload and payload.get(key) != prompt_direct.get(key)]
    payload.update(prompt_direct)
    logger.info(
        "PROMPT --{} MERGED AS ABSOLUTE FINAL PROVIDER OVERLAY provider=%s keys=%s overwritten=%s final_keys=%s",
        provider_slug,
        list(prompt_direct.keys()),
        overwritten,
        list(payload.keys()),
    )
    return payload


def remember_successful_client_image_defaults(provider_slug, plan, accepted_payload):
    """Learn reusable OWUI/provider defaults only after a successful creation."""
    if plan.get("mode") not in ("create", "generation"):
        return {}
    accepted_payload = dict(accepted_payload or {})
    controls = {}

    reusable_params = {}
    for key, value in dict(plan.get("client_model_default_params") or {}).items():
        if key in accepted_payload and accepted_payload.get(key) == value:
            reusable_params[key] = value
    if reusable_params:
        controls["provider_params"] = reusable_params

    size_set = dict(plan.get("client_provider_size_set") or {})
    size_key = str(size_set.get("key") or "")
    if size_key and accepted_payload.get(size_key) == size_set.get("value"):
        controls["provider_size_set"] = size_set

    if not controls:
        return {}
    learned = dict(plan.get("learned_provider_common_profile") or {})
    learned_controls = merge_query_controls(
        dict(learned.get("controls") or {}), controls
    )
    learned["controls"] = learned_controls
    plan["learned_provider_common_profile"] = learned
    logger.info(
        "CLIENT MODEL DEFAULTS CONFIRMED provider=%s model=%s keys=%s symbolic_size=%s",
        provider_slug,
        plan.get("model"),
        sorted(reusable_params),
        size_set if size_key and "provider_size_set" in controls else {},
    )
    return learned


def enforce_single_output_default(provider_slug, plan, payload, schema=None):
    """Preserve provider/client count unless the route explicitly locks to one."""
    prompt_direct = plan.get("prompt_direct_param_payload") or {}
    explicit_keys = {
        str(key).strip() for key in prompt_direct
        if str(key).strip() in OUTPUT_COUNT_KEYS
    }
    present_keys = [key for key in OUTPUT_COUNT_KEY_ORDER if key in payload]

    if explicit_keys:
        removed = []
        for key in present_keys:
            if key not in explicit_keys:
                payload.pop(key, None)
                removed.append(key)
        logger.info(
            "EXPLICIT MULTI-OUTPUT provider=%s keys=%s values=%s removed_conflicts=%s",
            provider_slug,
            sorted(explicit_keys),
            {key: payload.get(key) for key in sorted(explicit_keys)},
            removed,
        )
        return payload

    single_output = bool((plan.get("query_controls") or {}).get("single_output"))
    if not single_output:
        if present_keys:
            logger.info(
                "MULTI-OUTPUT PASSTHROUGH provider=%s values=%s reason=no_single_output_query_lock",
                provider_slug,
                {key: payload.get(key) for key in present_keys},
            )
        return payload

    changed = {}
    for key in present_keys:
        if payload.get(key) != 1:
            changed[key] = payload.get(key)
        payload[key] = 1

    if not present_keys and schema:
        properties = schema.get("properties") or {}
        required = set(schema.get("required") or [])
        for key in OUTPUT_COUNT_KEY_ORDER:
            property_schema = properties.get(key)
            if not isinstance(property_schema, dict):
                continue
            property_type = schema_property_type(property_schema)
            default_value = property_schema.get("default")
            should_send = key in required
            try:
                should_send = should_send or float(default_value) > 1
            except (TypeError, ValueError):
                pass
            if not should_send or property_type not in ("integer", "number"):
                continue
            minimum = schema_numeric_limit(property_schema, "minimum")
            allowed = schema_allowed_values(property_schema)
            numeric_allowed = []
            for value in allowed:
                try:
                    numeric_allowed.append(float(value))
                except (TypeError, ValueError):
                    pass
            if (minimum is not None and minimum > 1) or (numeric_allowed and 1.0 not in numeric_allowed):
                raise ValueError(
                    f"{provider_slug.title()} model '{plan.get('model')}' cannot produce a single image; "
                    f"schema field '{key}' does not allow value 1. No paid provider task was submitted."
                )
            payload[key] = 1
            changed[key] = default_value
            break

    if changed:
        logger.warning(
            "SINGLE OUTPUT LOCK provider=%s forced=%s reason=query_route_lock",
            provider_slug,
            changed,
        )
    return payload


def prompt_direct_keys(plan):
    if plan.get("pure_mode"):
        return set((plan.get("param_payload") or {}).keys())
    return set((plan.get("prompt_direct_param_payload") or {}).keys())


def apply_schema_checked_override(plan, payload, schema):
    override = plan.get("provider_payload")
    if override is None:
        return payload
    properties = (schema or {}).get("properties") or {}
    rejected = []
    for key,value in override.items():
        field = properties.get(key)
        if field is None or key in {*IMAGE_KEYS, plan.get("image_key"), "model", "token", "api_key"}:
            rejected.append(key)
            continue
        allowed = schema_allowed_values(field)
        field_type = schema_property_type(field)
        expected = {"integer":(int,), "number":(int,float), "boolean":(bool,),
                    "string":(str,), "array":(list,), "object":(dict,)}.get(field_type)
        if (allowed and value not in allowed) or (expected and type(value) not in expected):
            rejected.append(key)
    if rejected:
        plan["provider_override_result"] = {"status":"saved_rules_used","rejected_fields":sorted(rejected),
                                            "reason":"Schema preflight failed before submission."}
        logger.info("PROVIDER PAYLOAD PREFLIGHT FALLBACK request_id=%s fields=%s",plan.get("request_id"),rejected)
        return payload
    plan["provider_override_result"] = {"status":"applied"}
    return {**payload,**override}


def provider_geometry_payload(provider_slug, plan, mode_name="full"):
    if plan.get("pure_mode"):
        return {}
    if not plan.get("provider_geometry_enabled", True):
        return {}
    aspect_payload = {"aspect_ratio": plan["geometry"]["aspect_ratio"]}
    if not plan.get("provider_dimensions_enabled", True):
        return aspect_payload if plan["geometry"].get("aspect_ratio") else {}
    geometry_payload = plan["geometry_payload"]
    base = {key: geometry_payload[key] for key in GEOMETRY_PROVIDER_KEYS}

    if provider_slug == "wavespeed":
        full = dict(base)
        full["size"] = format_geometry_size(base["width"], base["height"], "*")
        full.update(aspect_payload)
        return full

    if provider_slug == "replicate":
        base["size"] = format_geometry_size(base["width"], base["height"], "x")
        if mode_name == "aspect":
            return aspect_payload
        if mode_name == "size":
            return {"size": base["size"]}
        if mode_name == "dimensions":
            return {"height": base["height"], "width": base["width"]}
        full = dict(base)
        full.update(aspect_payload)
        return full

    full = dict(base)
    full.update(aspect_payload)
    return full


def flip_plan_size_delimiter(plan, reason):
    if plan.get("provider") in ("wavespeed", "replicate"):
        return False
    if plan.get("_size_delimiter_retry_used"):
        return False
    current = ((plan.get("math_extra") or {}).get("size_delimiter") or "*")
    next_delimiter = "x" if current == "*" else "*"
    geometry = plan.get("geometry") or {}
    if not geometry.get("width") or not geometry.get("height"):
        return False
    new_size = format_geometry_size(geometry["width"], geometry["height"], next_delimiter)
    if not new_size or new_size == geometry.get("size"):
        return False
    plan.setdefault("math_extra", {})["size_delimiter"] = next_delimiter
    geometry["size"] = new_size
    plan.setdefault("geometry_payload", {})["size"] = new_size
    plan["_size_delimiter_retry_used"] = True
    logger.info("Provider size delimiter retry: %s -> %s size=%s reason=%s", current, next_delimiter, new_size, reason)
    return True


def error_suggests_size_delimiter_retry(error_text):
    lowered = str(error_text or "").lower()
    if "size" not in lowered and "resolution" not in lowered:
        return False
    return bool(re.search(r"format|invalid|expected|must|pattern|delimiter|parse|syntax", lowered, re.I))


def provider_error_allowed_values(error_text, field_name):
    text = str(error_text or "").replace('\\"', '"')
    field_pattern = re.escape(str(field_name or ""))
    patterns = [
        field_pattern + r".*?one of the following:\s*((?:\"[^\"]+\"(?:\s*,\s*)?)+)",
        r"field\s+['\"]" + field_pattern + r"['\"]\s+must\s+be\s+one\s+of\s+\[([^\]]+)\]",
    ]
    for pattern in patterns:
        match = re.search(pattern, text, re.I | re.S)
        if not match:
            continue
        values = re.findall(r"['\"]([^'\"]+)['\"]", match.group(1))
        if values:
            return values
    return []


def provider_error_required_fields(error_text):
    """Extract provider-required field names from common API error formats."""
    text = str(error_text or "").replace('\\"', '"')
    field_name = r"([a-zA-Z_][a-zA-Z0-9_]*)"
    patterns = [
        r"['\"]loc['\"]\s*:\s*\[\s*['\"]body['\"]\s*,\s*['\"]input['\"]\s*,\s*['\"]"
        + field_name + r"['\"]",
        r"['\"]loc['\"]\s*:\s*\[\s*['\"]input['\"]\s*,\s*['\"]"
        + field_name + r"['\"]",
        r"\bfield\s+['\"]" + field_name + r"['\"]\s+is\s+required\b",
        r"['\"]" + field_name + r"['\"]\s+(?:field\s+)?is\s+required\b",
        r"\binput[.:]" + field_name + r"[^\n\r]{0,120}?\brequired\b",
        r"\bmissing\s+(?:required\s+)?(?:field|input|parameter)\s*[:=]?\s*['\"]?"
        + field_name + r"['\"]?",
        r"['\"]?" + field_name + r"['\"]?\s*:\s*field\s+required\b",
    ]
    fields = set()
    for pattern in patterns:
        fields.update(re.findall(pattern, text, re.I))
    return fields


def provider_error_dimension_max(error_text):
    text = str(error_text or "")
    matches = list(re.findall(
        r"input[.:]([a-zA-Z_][a-zA-Z0-9_]*)[^\n\r]*?(?:less than or equal to|<=|maximum(?: allowed)?(?: is)?|must be at most)\s+(\d+(?:\.\d+)?)",
        text, re.I,
    ))
    matches.extend(re.findall(
        r"(?:['\"])?(width|height)(?:['\"])?[^\n\r]{0,240}?(?:less than or equal to|<=|maximum(?: allowed)?(?: is)?|must be at most)\s+(\d+(?:\.\d+)?)",
        text, re.I,
    ))
    # WaveSpeed commonly reports a shared bound on a `size` value instead of
    # separate width/height validation errors, e.g. `size 2880*5120 is out of
    # range: each side must be between 272 and 4096`. Treat this as a cap on
    # both sides so the existing proportional scaler preserves the requested
    # aspect ratio on the one safe pre-acceptance retry.
    side_bounds = re.findall(
        r"(?:each\s+side|both\s+sides|width\s+and\s+height)[^\n\r]{0,160}?"
        r"(?:between|from)\s+(\d+(?:\.\d+)?)\s+(?:and|to)\s+(\d+(?:\.\d+)?)",
        text, re.I,
    )
    for _minimum, maximum in side_bounds:
        matches.extend((field, maximum) for field in ("width", "height"))
    limits = {}
    for field_name, limit in matches:
        try:
            limits[str(field_name).lower()] = float(limit)
        except Exception:
            pass
    return limits


def dimensions_within_provider_limits(width, height, limits, multiple=8):
    width = max(1, int(width or 1))
    height = max(1, int(height or 1))
    limits = {str(key).lower(): float(value) for key, value in dict(limits or {}).items() if value}
    scales = [1.0]
    if limits.get("width") and width > limits["width"]:
        scales.append(limits["width"] / float(width))
    if limits.get("height") and height > limits["height"]:
        scales.append(limits["height"] / float(height))
    scale = min(scales)
    if scale >= 1.0:
        return width, height, False
    step = max(1, int(multiple or 1))
    scaled_width = max(step, int(math.floor((width * scale) / step) * step))
    scaled_height = max(step, int(math.floor((height * scale) / step) * step))
    return scaled_width, scaled_height, True


def schema_allowed_values(property_schema):
    if not isinstance(property_schema, dict):
        return []
    values = []
    if isinstance(property_schema.get("enum"), list):
        values.extend(property_schema["enum"])
    if "const" in property_schema:
        values.append(property_schema["const"])
    for branch_key in ("oneOf", "anyOf", "allOf"):
        for branch in property_schema.get(branch_key) or []:
            values.extend(schema_allowed_values(branch))
    seen = set()
    unique = []
    for value in values:
        marker = json.dumps(value, sort_keys=True, default=str)
        if marker not in seen:
            unique.append(value)
            seen.add(marker)
    return unique


def schema_property_type(property_schema):
    if not isinstance(property_schema, dict):
        return ""
    if property_schema.get("type"):
        return str(property_schema.get("type"))
    for branch_key in ("oneOf", "anyOf", "allOf"):
        for branch in property_schema.get(branch_key) or []:
            branch_type = schema_property_type(branch)
            if branch_type:
                return branch_type
    return ""


def normalized_schema_profile(schema):
    properties = (schema or {}).get("properties") or {}
    required = list((schema or {}).get("required") or [])
    image_candidates = []
    for key, property_schema in properties.items():
        lowered = str(key).lower()
        if any(marker in lowered for marker in ("image", "mask", "reference", "control", "source")):
            prop_type = schema_property_type(property_schema)
            image_candidates.append({
                "key": key,
                "shape": "array" if prop_type == "array" else "string" if prop_type == "string" else prop_type or "unknown",
                "format": property_schema.get("format") if isinstance(property_schema, dict) else None,
                "required": key in required,
            })
    geometry = {}
    for key in (
        "size", "width", "height", "aspect_ratio", "resolution",
        "megapixels", "mp", "num_megapixels", "megapixel_count", "output_megapixels",
    ):
        if key in properties:
            property_schema = properties.get(key) or {}
            geometry[key] = {
                "type": schema_property_type(property_schema),
                "default": property_schema.get("default"),
                "enum": schema_allowed_values(property_schema),
                "minimum": property_schema.get("minimum"),
                "maximum": property_schema.get("maximum"),
                "multiple_of": property_schema.get("multipleOf"),
            }
    output = {}
    for key in ("output_format", "format", "output_quality", "quality", "enable_base64_output", "enable_sync_mode"):
        if key in properties:
            property_schema = properties.get(key) or {}
            output[key] = {
                "type": schema_property_type(property_schema),
                "default": property_schema.get("default"),
                "enum": schema_allowed_values(property_schema),
            }
    return {
        "required": required,
        "image": image_candidates,
        "geometry": geometry,
        "output": output,
        "api_path": (schema or {}).get("api_path"),
        "result_path": (schema or {}).get("result_path"),
    }


PROVIDER_SOURCE_FORMAT_ORDER = ("png", "jpeg", "jpg", "webp")


def preferred_provider_source_format(allowed_values):
    allowed = [str(value).strip().lower() for value in (allowed_values or [])]
    if not allowed:
        return "png"
    for candidate in PROVIDER_SOURCE_FORMAT_ORDER:
        if candidate in allowed:
            return candidate
    return None


def apply_provider_source_output_defaults(payload, schema, provider_slug, known_format_key=None):
    """Prefer a lossless provider result before proxy-side WebP conversion."""
    properties = (schema or {}).get("properties") or {}
    format_keys = [key for key in ("output_format", "format") if key in properties]
    if known_format_key and known_format_key not in format_keys:
        format_keys.insert(0, known_format_key)
    selected_format_key = next((key for key in format_keys if key not in payload), None)
    if selected_format_key:
        property_schema = properties.get(selected_format_key) or {}
        selected_format = preferred_provider_source_format(
            schema_allowed_values(property_schema)
        )
        if selected_format:
            payload[selected_format_key] = selected_format

    for quality_key in ("output_quality", "quality"):
        if quality_key in properties and quality_key not in payload:
            maximum = schema_numeric_limit(properties.get(quality_key) or {}, "maximum")
            payload[quality_key] = int(maximum) if maximum is not None else 100
            break

    logger.info(
        "PROVIDER SOURCE FORMAT provider=%s format=%s quality=%s",
        provider_slug,
        payload.get("output_format", payload.get("format", "provider-default")),
        payload.get("output_quality", payload.get("quality", "provider-default")),
    )
    return payload


def retry_provider_source_output_format(provider_slug, plan, payload, schema, error_text):
    """Apply one validation-only PNG -> JPEG/JPG -> WebP fallback."""
    prompt_direct = set((plan.get("prompt_direct_param_payload") or {}).keys())
    query_direct = set((plan.get("query_direct_param_payload") or {}).keys())
    properties = (schema or {}).get("properties") or {}
    for format_key in ("output_format", "format"):
        if format_key not in payload or format_key in prompt_direct or format_key in query_direct:
            continue
        provider_allowed = provider_error_allowed_values(error_text, format_key)
        schema_allowed = schema_allowed_values(properties.get(format_key) or {})
        allowed = provider_allowed or schema_allowed
        normalized_allowed = [str(value).strip().lower() for value in allowed]
        current = str(payload.get(format_key) or "").strip().lower()
        if re.search(
            rf"(?:unexpected|unknown|unrecognized|not allowed|unsupported)\s+"
            rf"(?:field|parameter|key).*{re.escape(format_key)}",
            str(error_text or ""),
            re.I | re.S,
        ):
            continue
        candidates = [
            value for value in PROVIDER_SOURCE_FORMAT_ORDER
            if value != current and (not normalized_allowed or value in normalized_allowed)
        ]
        if not candidates:
            continue
        # Without a provider value-list, only retry when the error identifies a
        # format value problem rather than rejecting the entire field name.
        if not provider_allowed and not re.search(
            rf"{re.escape(format_key)}.*(?:value|enum|one of|allowed|support|format|invalid)",
            str(error_text or ""),
            re.I | re.S,
        ):
            continue
        replacement = candidates[0]
        payload[format_key] = replacement
        logger.info(
            "PROVIDER SOURCE FORMAT RETRY provider=%s field=%s old=%s new=%s allowed=%s",
            provider_slug,
            format_key,
            current,
            replacement,
            normalized_allowed,
        )
        return True
    return False


def schema_numeric_limit(property_schema, key):
    if not isinstance(property_schema, dict):
        return None
    value = property_schema.get(key)
    if value is None or isinstance(value, bool):
        return None
    try:
        return float(value)
    except Exception:
        return None


def schema_number_from_value(value):
    if isinstance(value, bool) or value is None:
        return None, None
    if isinstance(value, (int, float)):
        return float(value), "number"
    text = str(value).strip()
    if not text:
        return None, None
    match = re.search(r"(\d+(?:\.\d+)?)\s*([kKmM][pP]?|mega(?:pixel)?s?)?", text)
    if not match:
        return None, None
    number = float(match.group(1))
    suffix = (match.group(2) or "").lower()
    if suffix.startswith("k"):
        return number, "k"
    if suffix.startswith("m") or suffix.startswith("mega"):
        return number, "mp"
    return number, "number"


def schema_ratio_from_value(value):
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, (int, float)):
        return float(value)
    return ratio_float_from_string(str(value))


def nearest_schema_enum_value(property_schema, target_value, prefer_kind=None):
    allowed = schema_allowed_values(property_schema)
    if not allowed:
        return target_value
    parsed = []
    for value in allowed:
        number, kind = schema_number_from_value(value)
        if number is not None:
            parsed.append((value, number, kind))
    if not parsed:
        return allowed[0]
    candidates = [item for item in parsed if prefer_kind is None or item[2] == prefer_kind]
    if not candidates:
        candidates = parsed
    best = min(candidates, key=lambda item: abs(float(target_value) - item[1]))
    return best[0]


def nearest_schema_ratio_enum_value(property_schema, target_ratio):
    allowed = schema_allowed_values(property_schema)
    if not allowed:
        return target_ratio
    parsed = []
    for value in allowed:
        ratio_value = schema_ratio_from_value(value)
        if ratio_value is not None:
            parsed.append((value, ratio_value))
    if not parsed:
        return allowed[0]
    best = min(parsed, key=lambda item: abs(math.log(float(target_ratio) / item[1])))
    return best[0]


def schema_geometry_value(property_schema, key, geometry):
    key_lower = str(key or "").lower()

    if key_lower == "aspect_ratio":
        value = geometry["aspect_ratio"]
        if schema_allowed_values(property_schema):
            return nearest_schema_ratio_enum_value(property_schema, ratio_float_from_string(value) or 1.0)
        return value

    output_mp = float(geometry.get("output_megapixels") or 0)
    output_k = math.sqrt(
        max(1.0, float(geometry.get("width") or 0) * float(geometry.get("height") or 0))
    ) / 1024.0

    if key_lower in ("size", "resolution"):
        allowed = schema_allowed_values(property_schema)
        if not allowed:
            return geometry["size"]
        canvases = [(value, *parse_resolution_value(value)) for value in allowed]
        canvases = [(value,w,h) for value,w,h in canvases if w and h]
        if canvases:
            ratio = ratio_float_from_string(geometry.get("aspect_ratio")) or 1.0
            return min(canvases, key=lambda item: (
                abs(math.log(ratio / (item[1] / item[2]))), -item[1] * item[2]
            ))[0]
        tiers = [(value, schema_number_from_value(value)[0]) for value in allowed
                 if schema_number_from_value(value)[1] == "k"]
        if tiers and geometry.get("prefer_highest_tier"):
            return max(tiers, key=lambda item: item[1])[0]
        return nearest_schema_enum_value(property_schema, output_k, "k")

    if key_lower in ("megapixels", "mp", "num_megapixels", "megapixel_count", "output_megapixels"):
        allowed = schema_allowed_values(property_schema)
        if allowed:
            if geometry.get("prefer_highest_tier"):
                numeric = [(value, schema_number_from_value(value)[0]) for value in allowed]
                numeric = [(value, number) for value, number in numeric if number is not None]
                if numeric:
                    return max(numeric, key=lambda item: item[1])[0]
            parsed_k = [
                value for value in allowed
                if schema_number_from_value(value)[1] == "k"
            ]
            if parsed_k:
                return nearest_schema_enum_value(property_schema, output_k, "k")
            return nearest_schema_enum_value(property_schema, output_mp, "mp")
        prop_type = property_schema.get("type") if isinstance(property_schema, dict) else None
        minimum = schema_numeric_limit(property_schema, "minimum")
        maximum = schema_numeric_limit(property_schema, "maximum")
        value = maximum if maximum is not None and geometry.get("prefer_highest_tier") else output_mp
        if minimum is not None:
            value = max(float(minimum), value)
        if maximum is not None:
            value = min(float(maximum), value)
        if prop_type == "integer":
            return int(round(value))
        return value

    return None


def complete_schema_geometry_payload(plan, schema, include_aspect=True):
    if not plan.get("provider_geometry_enabled", True):
        return None
    if not schema:
        return None
    properties = schema.get("properties") or {}
    geometry = {**plan["geometry"], "prefer_highest_tier": not plan.get("explicit_pixel_budget")}
    geometry_width = geometry["width"]
    geometry_height = geometry["height"]
    dimensions_enabled = plan.get("provider_dimensions_enabled", True)
    if not geometry_width or not geometry_height:
        payload = {}
        if include_aspect and geometry.get("aspect_ratio") and "aspect_ratio" in properties:
            payload["aspect_ratio"] = schema_geometry_value(properties["aspect_ratio"],"aspect_ratio",geometry)
        if payload and not plan.get("explicit_pixel_budget"):
            for key in ("size","resolution","output_megapixels","megapixels","mp","num_megapixels","megapixel_count"):
                values = schema_allowed_values(properties.get(key) or {})
                if any(schema_number_from_value(value)[0] is not None for value in values):
                    payload[key] = schema_geometry_value(properties[key],key,geometry)
                    break
        return payload or None
    payload = {}
    has_width_height = dimensions_enabled and "width" in properties and "height" in properties
    if dimensions_enabled and "size" in properties:
        size_schema = properties.get("size") or {}
        allowed_sizes = schema_allowed_values(size_schema)
        if allowed_sizes:
            custom = next((value for value in allowed_sizes if str(value).casefold() == "custom"), None)
            payload["size"] = custom if custom and has_width_height and plan.get("explicit_pixel_budget") else schema_geometry_value(size_schema, "size", geometry)
        else:
            payload["size"] = format_geometry_size(geometry_width, geometry_height, "x")
    if has_width_height and ("size" not in payload or str(payload["size"]).casefold() == "custom"
                             or {"width", "height"}.intersection(schema.get("required") or [])):
        sw, sh = properties["width"], properties["height"]
        width_max = schema_numeric_limit(sw, "maximum") or geometry_width
        height_max = schema_numeric_limit(sh, "maximum") or geometry_height
        scale = min(1, width_max / geometry_width, height_max / geometry_height)
        for name, dimension, spec in (("width", geometry_width, sw), ("height", geometry_height, sh)):
            step = int(spec.get("multipleOf") or 1)
            minimum = schema_numeric_limit(spec, "minimum") or step
            payload[name] = max(math.ceil(minimum / step) * step, int(dimension * scale / step) * step)
    if include_aspect and geometry.get("aspect_ratio"):
        if "aspect_ratio" in properties:
            payload["aspect_ratio"] = schema_geometry_value(
                properties.get("aspect_ratio") or {}, "aspect_ratio", geometry
            )
    if dimensions_enabled and "resolution" in properties and ("size" not in payload or "resolution" in (schema.get("required") or [])):
        payload["resolution"] = schema_geometry_value(properties.get("resolution") or {}, "resolution", geometry)
    if dimensions_enabled:
        for mp_key in ("megapixels", "mp", "num_megapixels", "megapixel_count", "output_megapixels"):
            if mp_key in properties and (
                not {"size","resolution","width","height"}.intersection(payload)
                or mp_key in (schema.get("required") or [])
            ):
                payload[mp_key] = schema_geometry_value(properties.get(mp_key) or {}, mp_key, geometry)
    has_mp = any(key in payload for key in ("megapixels", "mp", "num_megapixels", "megapixel_count", "output_megapixels"))
    if payload and ("size" in payload or has_width_height or "resolution" in payload or (include_aspect and "aspect_ratio" in payload) or has_mp):
        return payload
    return None


def selected_transport(provider_slug):
    if provider_slug in ("replicate", "wavespeed"):
        return "sdk"
    transport = PROVIDER_TRANSPORT.get(provider_slug, "sdk")
    return transport if transport in ("sdk", "rest") else "sdk"



def first_image_bytes_from_plan(plan):
    for item in plan.get("image_variants") or []:
        for candidate in item.get("items") or []:
            raw = image_item_to_bytes(candidate)
            if raw:
                return raw
    return None
