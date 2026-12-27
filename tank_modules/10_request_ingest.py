# =============================================================================
# OPENAI REQUEST INGEST
# =============================================================================
async def parse_request_fastapi(request: Request):
    content_type = request.headers.get("content-type", "").lower()
    json_data, form_data, files_data = {}, {}, {}
    body_bytes = None

    if RAW_V1_CAPTURE_ENABLED:
        body_bytes = await request.body()
        if not getattr(request.state, "tank_raw_v1_captured", False):
            write_raw_v1_capture(request, body_bytes, route_hint="parse_request_fastapi")

    if "application/json" in content_type:
        if body_bytes is None:
            body_bytes = await request.body()
        if body_bytes:
            parsed = safe_json(body_bytes.decode("utf-8", errors="replace"))
            if isinstance(parsed, dict):
                json_data = parsed
    elif "multipart/form-data" in content_type or "application/x-www-form-urlencoded" in content_type:
        form = await request.form()
        for key, value in form.multi_items():
            if getattr(value, "filename", None) is not None:
                try:
                    b = await value.read()
                finally:
                    await value.seek(0)
                if b:
                    files_data.setdefault(key, []).append(b)
                    names = getattr(request.state, "tank_source_filenames", {})
                    names[hashlib.sha256(b).digest()] = str(value.filename)
                    request.state.tank_source_filenames = names
            else:
                form_data[key] = value

    if not json_data and not form_data and not files_data:
        if body_bytes is None:
            body_bytes = await request.body()
        if body_bytes:
            parsed = safe_json(body_bytes.decode("utf-8", errors="replace"))
            if isinstance(parsed, dict):
                json_data = parsed

    file_summary = {
        key: [len(item) for item in values]
        for key, values in (files_data or {}).items()
    }
    logger.debug(
        "INGEST PARSED content_type=%s json_payload=%s form_payload=%s file_bytes=%s",
        content_type,
        tank_dashboard.redact(json_data),
        tank_dashboard.redact(form_data),
        file_summary,
    )
    return json_data, form_data, files_data


def payload_value(key, json_data, form_data, default=None):
    if key in form_data:
        return form_data[key]
    if key in json_data:
        return json_data[key]
    return default


MODE_GEOMETRY_INPUT_KEYS = {
    "create": {
        "width": (
            "generation_width", "generations_width", "create_width", "creation_width",
            "image_generation_width", "txt2img_width", "width",
        ),
        "height": (
            "generation_height", "generations_height", "create_height", "creation_height",
            "image_generation_height", "txt2img_height", "height",
        ),
        "size": (
            "generation_size", "generations_size", "create_size", "creation_size",
            "image_generation_size", "txt2img_size", "size",
        ),
        "resolution": (
            "generation_resolution", "generations_resolution", "create_resolution", "creation_resolution",
            "image_generation_resolution", "txt2img_resolution", "resolution",
        ),
    },
    "edit": {
        "width": (
            "edit_width", "edits_width", "image_edit_width", "img2img_width",
            "inpaint_width", "width",
        ),
        "height": (
            "edit_height", "edits_height", "image_edit_height", "img2img_height",
            "inpaint_height", "height",
        ),
        "size": (
            "edit_size", "edits_size", "image_edit_size", "img2img_size",
            "inpaint_size", "size",
        ),
        "resolution": (
            "edit_resolution", "edits_resolution", "image_edit_resolution", "img2img_resolution",
            "inpaint_resolution", "resolution",
        ),
    },
}


def mode_geometry_payload_value(mode, canonical_key, json_data, form_data):
    mode_keys = MODE_GEOMETRY_INPUT_KEYS.get(mode) or MODE_GEOMETRY_INPUT_KEYS["create"]
    for key in mode_keys.get(canonical_key, (canonical_key,)):
        value = payload_value(key, json_data, form_data, None)
        if value is not None:
            return key, value
    return None, None


def extract_token(provider_slug, headers, json_data, form_data):
    auth = headers.get("authorization") or headers.get("Authorization") or ""
    if auth.lower().startswith("bearer "):
        return auth.split(None, 1)[1].strip()
    if provider_slug == "wavespeed":
        return (
            payload_value("wavespeed_api_token", json_data, form_data)
            or payload_value("api_token", json_data, form_data)
            or payload_value("token", json_data, form_data)
        )
    if provider_slug == "replicate":
        return (
            payload_value("replicate_api_token", json_data, form_data)
            or payload_value("api_token", json_data, form_data)
            or payload_value("api_key", json_data, form_data)
            or payload_value("token", json_data, form_data)
        )
    if provider_slug == "openai":
        return (
            payload_value("openai_api_token", json_data, form_data)
            or payload_value("openai_api_key", json_data, form_data)
            or payload_value("api_token", json_data, form_data)
            or payload_value("api_key", json_data, form_data)
            or payload_value("token", json_data, form_data)
        )
    if provider_slug == "venice":
        return (
            payload_value("venice_api_token", json_data, form_data)
            or payload_value("venice_api_key", json_data, form_data)
            or payload_value("api_token", json_data, form_data)
            or payload_value("api_key", json_data, form_data)
            or payload_value("token", json_data, form_data)
        )
    if provider_slug in ("huggingface", "hf"):
        return (
            payload_value("huggingface_api_token", json_data, form_data)
            or payload_value("huggingface_api_key", json_data, form_data)
            or payload_value("hf_token", json_data, form_data)
            or payload_value("api_token", json_data, form_data)
            or payload_value("api_key", json_data, form_data)
            or payload_value("token", json_data, form_data)
        )
    return (
        payload_value("api_token", json_data, form_data)
        or payload_value("api_key", json_data, form_data)
        or payload_value("token", json_data, form_data)
    )


def parse_model_and_image_key(provider_slug, model, explicit_image_key=None):
    if not model:
        raise ValueError("No model specified")
    s = str(model).strip()
    if provider_slug == "wavespeed" and s.lower().startswith("wavespeed/"):
        s = s[len("wavespeed/"):]
    if provider_slug == "replicate" and s.lower().startswith("replicate/"):
        s = s[len("replicate/"):]
    if provider_slug == "openai" and s.lower().startswith("openai/"):
        s = s[len("openai/"):]
    if provider_slug == "venice" and s.lower().startswith("venice/"):
        s = s[len("venice/"):]
    if provider_slug in ("huggingface", "hf"):
        if s.lower().startswith("huggingface/"):
            s = s[len("huggingface/"):]
        elif s.lower().startswith("hf/"):
            s = s[len("hf/"):]

    image_key = explicit_image_key

    # Client-controlled image tag syntax:
    #   input_images/provider/model
    #   input_images/provider/model:version
    # Normal Replicate owner/model remains untouched because it only has one slash.
    # Normal Wavespeed provider/model/name remains untouched unless the first segment is a known image key.
    if s.count("/") >= 2:
        first, rest = s.split("/", 1)
        if first and first.lower() in IMAGE_KEYS:
            if not image_key:
                image_key = first
            if rest.count("/") >= 2:
                provider_name, provider_rest = rest.split("/", 1)
                if provider_name.lower() in ("replicate", "wavespeed", "openai", "venice", "huggingface", "hf"):
                    rest = provider_rest
            s = rest

    if provider_slug == "wavespeed":
        return s, (image_key or "images")

    return s, (image_key or "images")


def model_has_image_key_prefix(model):
    s = str(model or "").strip()
    if s.count("/") < 2:
        return False
    first = s.split("/", 1)[0]
    return bool(first and first.lower() in IMAGE_KEYS)


def collect_route_params(json_data, form_data):
    params = {}
    merged = {}
    merged.update(json_data or {})
    merged.update(form_data or {})
    for key, value in merged.items():
        if key not in CORE_KEYS and key not in LOCAL_CONTROL_KEYS and value is not None:
            params[key] = value
    for key in ("extra_params", "extras", "openwebui_extra_params", "json"):
        if key in merged:
            params.update(merge_extra(merged[key]))
    for key in LOCAL_CONTROL_KEYS:
        params.pop(key, None)
    return params


SKILL_PARAMS_MAX_BYTES = 24000
SKILL_PARAMS_BLOCKED_KEYS = {
    "api_key", "api_token", "token", "access_token", "refresh_token",
    "authorization", "cookie", "password", "secret", "private_key",
    "code", "source", "shell", "command", "executable", "import",
}


def _skill_params_contains_blocked_key(value):
    if isinstance(value, dict):
        for key, child in value.items():
            normalized = str(key or "").strip().lower().replace("-", "_")
            if normalized in SKILL_PARAMS_BLOCKED_KEYS:
                return normalized
            if any(fragment in normalized for fragment in ("api_key", "api_token", "access_token", "authorization", "password", "secret", "private_key")):
                return normalized
            found = _skill_params_contains_blocked_key(child)
            if found:
                return found
    elif isinstance(value, list):
        for child in value:
            found = _skill_params_contains_blocked_key(child)
            if found:
                return found
    return None


def collect_skill_params(json_data, form_data):
    """Read a bounded, credential-free skill overlay from the request.

    Skills can supply provider-specific fields without teaching the shared
    proxy every model's odd parameter names. This is deliberately data-only:
    it cannot carry credentials or Python/shell source, and the final prompt
    ``--{...}`` overlay remains the caller's explicit highest-priority control.
    """
    merged = {}
    merged.update(json_data or {})
    merged.update(form_data or {})
    raw = merged.get("skill_params")
    if raw is None:
        raw = merged.get("tank_skill")
    if raw is None:
        for key in ("extra_params", "extras", "openwebui_extra_params", "json"):
            if key not in merged:
                continue
            extra = merge_extra(merged[key])
            raw = extra.get("skill_params")
            if raw is None:
                raw = extra.get("tank_skill")
            if raw is not None:
                break
    if raw is None or raw == "":
        return {}
    if isinstance(raw, str):
        raw = safe_json(raw)
    if not isinstance(raw, dict):
        raise ValueError("skill_params must be a JSON object.")
    try:
        encoded_size = len(json.dumps(raw, ensure_ascii=False, separators=(",", ":")).encode("utf-8"))
    except Exception as exc:
        raise ValueError("skill_params must contain JSON-serializable values.") from exc
    if encoded_size > SKILL_PARAMS_MAX_BYTES:
        raise ValueError(f"skill_params is too large; maximum is {SKILL_PARAMS_MAX_BYTES} bytes.")
    blocked_key = _skill_params_contains_blocked_key(raw)
    if blocked_key:
        raise ValueError(f"skill_params cannot contain credential or executable field: {blocked_key}.")

    provider_params = raw.get("provider_params")
    if provider_params is None:
        provider_params = raw.get("params")
    if provider_params is None:
        provider_params = {}
    if not isinstance(provider_params, dict):
        raise ValueError("skill_params.provider_params must be a JSON object.")

    aspect_ratio = raw.get("aspect_ratio")
    if aspect_ratio is None:
        aspect_ratio = raw.get("aspect")
    if aspect_ratio is None:
        aspect_ratio = raw.get("ar")
    if aspect_ratio is not None:
        if not ratio_pair(aspect_ratio):
            raise ValueError("skill_params aspect_ratio must use W:H format, such as 16:9.")
        aspect_ratio = str(aspect_ratio).strip()

    imb_mode = raw.get("imb_mode")
    if imb_mode is None:
        imb_mode = raw.get("imb")
    if imb_mode is not None:
        imb_mode = str(imb_mode).strip().lower()
        if imb_mode not in {"auto", "on", "off"}:
            raise ValueError("skill_params.imb_mode must be auto, on, or off.")

    version = raw.get("version")
    return {
        "version": str(version).strip() if version is not None else "",
        "provider_params": dict(provider_params),
        "aspect_ratio": aspect_ratio,
        "imb_mode": imb_mode,
    }


def collect_local_controls(json_data, form_data):
    controls = {}
    merged = {}
    merged.update(json_data or {})
    merged.update(form_data or {})
    for key in LOCAL_CONTROL_KEYS:
        if key in merged and merged.get(key) is not None:
            controls[key] = merged.get(key)
    for key in ("extra_params", "extras", "openwebui_extra_params", "json"):
        if key in merged:
            extra = merge_extra(merged[key])
            for control_key in LOCAL_CONTROL_KEYS:
                if control_key in extra and extra.get(control_key) is not None:
                    controls[control_key] = extra.get(control_key)
    return controls


def collect_client_geometry_controls(json_data, form_data):
    controls = {}
    merged = {}
    merged.update(json_data or {})
    merged.update(form_data or {})
    for key in ("aspect_ratio", "aspect", "ar"):
        value = merged.get(key)
        if value and ratio_pair(value):
            controls["aspect_ratio"] = str(value).strip()
            break
    for key in ("mp_override", "mp"):
        value = merged.get(key)
        if value is not None:
            try:
                if float(value) >= 0:
                    controls["mp_override"] = str(value).strip()
                    if float(value) == 0:
                        controls["_disable_provider_geometry"] = True
                    break
            except Exception:
                pass
    for key in ("extra_params", "extras", "openwebui_extra_params", "json"):
        if key not in merged:
            continue
        extra = merge_extra(merged[key])
        if "aspect_ratio" not in controls:
            for extra_key in ("aspect_ratio", "aspect", "ar"):
                value = extra.get(extra_key)
                if value and ratio_pair(value):
                    controls["aspect_ratio"] = str(value).strip()
                    break
        if "mp_override" not in controls:
            for extra_key in ("mp_override", "mp"):
                value = extra.get(extra_key)
                if value is not None:
                    try:
                        if float(value) >= 0:
                            controls["mp_override"] = str(value).strip()
                            if float(value) == 0:
                                controls["_disable_provider_geometry"] = True
                            break
                    except Exception:
                        pass
    return controls


def get_retry_limit(params, key, default_value):
    try:
        return max(1, int(params.get(key, default_value)))
    except Exception:
        return default_value


def parse_boolish(value, default=None):
    if value is None:
        return default
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return bool(value)
    if isinstance(value, str):
        lowered = value.strip().lower()
        if lowered in ("1", "true", "yes", "on"):
            return True
        if lowered in ("0", "false", "no", "off"):
            return False
    return default


def first_present(*values):
    for value in values:
        if value is not None:
            return value
    return None


QUERY_PROXY_KEYS = {
    "imgkey", "image_key", "imagekey", "params",
    "ret", "return", "return_mode", "url", "return_url", "b64", "return_b64",
    "fmt", "format", "return_format", "b64fmt", "b64_format", "base64_format",
    "urlfmt", "url_format", "link_format", "q", "quality", "return_quality",
    "passthrough", "pass_through", "raw", "original", "normalize", "normalizer",
    "recompress", "geom", "geometry",
    "sizeset", "size_set", "provider_size", "provider_size_set",
    "edge_lock", "hard_edge", "hardedge", "lock_edge",
    "single", "single_output", "multi", "multiple", "allow_multiple",
    "repeat_edit", "allow_repeat_edit", "new_paid_edit",
    "provider_input", "provider_image_input", "input_transport", "provider_b64", "provider_base64",
    "provider_output", "provider_image_output", "output_transport",
    "image_ack", "image_delivery", "require_image_ack", "strict_image",
    "safety", "moderation", "safe_mode", "nsfw", "allow_nsfw", "imb", "image_metadata",
    "enhance", "prompt_enhance", "prompt_enhancement", "rewrite_prompt",
    "auto_edit_route", "image_contract_repair", "image_route_fallback", "image_route_attempts", "image_prompt_vision",
}


def expand_query_control_reference():
    """The public query grammar has exactly two entry points: imgkey and params.

    Legacy direct controls and scoped parameter names remain accepted by the
    parser below so previously saved client URLs remain usable. They are not
    documented or emitted by the proxy anymore.
    """
    return None


expand_query_control_reference()


def parse_typed_query_value(value):
    if not isinstance(value, str):
        return value
    text = value.strip()
    if not text:
        return ""
    try:
        return json.loads(text)
    except Exception:
        lowered = text.lower()
        if lowered in ("true", "yes", "on"):
            return True
        if lowered in ("false", "no", "off"):
            return False
        if lowered in ("none", "null"):
            return None
        if re.fullmatch(r"-?\d+", text):
            try:
                return int(text)
            except Exception:
                pass
        if re.fullmatch(r"-?(?:\d+\.\d*|\d*\.\d+)(?:e[+-]?\d+)?", text, re.I):
            try:
                return float(text)
            except Exception:
                pass
        return text


def parse_provider_size_set(value):
    """Parse sizeset JSON or compact field:value syntax."""
    parsed = parse_typed_query_value(value)
    if isinstance(parsed, dict):
        if len(parsed) != 1:
            raise ValueError("sizeset JSON must contain exactly one provider field and value")
        field_name, field_value = next(iter(parsed.items()))
    else:
        text = str(value or "").strip()
        separator = ":" if ":" in text else "=" if "=" in text else ""
        if not separator:
            raise ValueError(
                "sizeset must use field:value, field=value, or one-field JSON; "
                "example: sizeset=resolution:1k"
            )
        field_name, field_value = text.split(separator, 1)
        field_value = parse_typed_query_value(field_value)
    field_name = str(field_name or "").strip()
    if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", field_name):
        raise ValueError("sizeset provider field must be a valid JSON parameter name")
    return {
        "key": field_name,
        "value": field_value,
        "edge": size_tier_edge(field_value),
    }


def parse_query_controls(query_params=None):
    # Client width/height are strict per-edge ceilings by default.
    # edge_lock=0 explicitly restores legacy area-budget behavior.
    controls = {"hard_edge_lock": True}
    if not query_params:
        return controls
    raw_query = dict(query_params)
    params_value = raw_query.get("params")
    if params_value is not None and str(params_value).strip():
        try:
            params = json.loads(params_value) if isinstance(params_value, str) else params_value
        except (TypeError, ValueError, json.JSONDecodeError) as exc:
            raise ValueError("params must be one JSON object; example: params={\"output_format\":\"png\"}") from exc
        if not isinstance(params, dict):
            raise ValueError("params must be a JSON object")
        for key, value in params.items():
            key_text = str(key).strip()
            if not key_text:
                raise ValueError("params cannot contain an empty parameter name")
            if key_text.lower() in ("imgkey", "image_key", "imagekey"):
                raise ValueError("use imgkey=<provider image field> outside params")
            # Explicit URL controls retain priority for existing callers.
            raw_query.setdefault(key_text, value)
    query = {str(k).lower(): v for k, v in raw_query.items()}

    # IMB is on by default in the router UI. The URI is a deliberate
    # disable-only override for clients that cannot use that UI setting.
    imb_value = first_present(query.get("imb"), query.get("image_metadata"))
    if imb_value is not None:
        controls["disable_metadata_block"] = not bool(parse_boolish(imb_value, True))

    prompt_enhancement = first_present(
        query.get("enhance"), query.get("prompt_enhance"),
        query.get("prompt_enhancement"), query.get("rewrite_prompt"),
    )
    if prompt_enhancement is not None:
        controls["prompt_enhancement_enabled"] = bool(parse_boolish(prompt_enhancement, False))

    for setting in ("auto_edit_route","image_contract_repair","image_route_fallback","image_prompt_vision"):
        if setting in query:
            controls[setting] = bool(parse_boolish(query[setting],False))
    if "image_route_attempts" in query:
        try:
            controls["image_route_attempts"] = max(1,min(6,int(query["image_route_attempts"])))
        except (TypeError,ValueError) as exc:
            raise ValueError("image_route_attempts must be an integer from 1 to 6.") from exc

    image_key = first_present(query.get("imgkey"), query.get("image_key"), query.get("imagekey"))
    if image_key:
        controls["image_key"] = str(image_key).strip()

    ret = str(first_present(query.get("ret"), query.get("return"), query.get("return_mode"), "") or "").strip().lower()
    if ret in ("url", "link"):
        controls["return_url"] = True
        controls["return_b64"] = False
    elif ret in ("b64", "base64", "b64_json"):
        controls["return_url"] = False
        controls["return_b64"] = True
    elif ret in ("both", "all"):
        controls["return_url"] = True
        controls["return_b64"] = True

    for query_key, control_key in (("url", "return_url"), ("return_url", "return_url"), ("b64", "return_b64"), ("return_b64", "return_b64")):
        if query_key in query:
            controls[control_key] = parse_boolish(query.get(query_key), controls.get(control_key))

    fmt = first_present(query.get("fmt"), query.get("format"), query.get("return_format"))
    if fmt:
        controls["return_format"] = normalize_image_format_name(fmt)
    b64fmt = first_present(query.get("b64fmt"), query.get("b64_format"), query.get("base64_format"))
    if b64fmt:
        controls["return_b64_format"] = normalize_image_format_name(b64fmt)
    urlfmt = first_present(query.get("urlfmt"), query.get("url_format"), query.get("link_format"))
    if urlfmt:
        controls["return_url_format"] = normalize_image_format_name(urlfmt)
    if fmt or b64fmt or urlfmt:
        # An explicit query format overrides a saved model's passthrough mode.
        controls["return_passthrough"] = False

    quality = first_present(query.get("q"), query.get("quality"), query.get("return_quality"))
    if quality is not None:
        try:
            controls["return_quality"] = max(1, min(100, int(float(quality))))
        except Exception:
            pass

    passthrough = first_present(
        query.get("passthrough"),
        query.get("pass_through"),
        query.get("raw"),
        query.get("original"),
        query.get("return_passthrough"),
    )
    normalize = first_present(query.get("normalize"), query.get("normalizer"), query.get("recompress"))
    if passthrough is not None or normalize is not None:
        controls["return_passthrough"] = bool(parse_boolish(passthrough, False)) if passthrough is not None else not parse_boolish(normalize, True)
        if controls["return_passthrough"]:
            controls["return_format"] = "provider"

    geom = str(first_present(query.get("geom"), query.get("geometry"), "") or "").strip().lower()
    if geom in ("none", "off", "0", "false", "no"):
        controls["disable_provider_geometry"] = True

    size_set = first_present(
        query.get("sizeset"), query.get("size_set"),
        query.get("provider_size"), query.get("provider_size_set"),
    )
    if size_set is not None and str(size_set).strip():
        controls["provider_size_set"] = parse_provider_size_set(size_set)

    hard_edge = first_present(
        query.get("edge_lock"), query.get("hard_edge"),
        query.get("hardedge"), query.get("lock_edge"),
    )
    if hard_edge is not None:
        controls["hard_edge_lock"] = bool(parse_boolish(hard_edge, False))

    single_output = first_present(query.get("single"), query.get("single_output"))
    allow_multiple = first_present(
        query.get("multi"), query.get("multiple"), query.get("allow_multiple")
    )
    if single_output is not None:
        controls["single_output"] = bool(parse_boolish(single_output, False))
    elif allow_multiple is not None:
        controls["single_output"] = not bool(parse_boolish(allow_multiple, True))

    repeat_edit = first_present(
        query.get("repeat_edit"), query.get("allow_repeat_edit"), query.get("new_paid_edit")
    )
    if repeat_edit is not None:
        controls["allow_repeat_edit"] = bool(parse_boolish(repeat_edit, False))

    provider_input = str(first_present(
        query.get("provider_input"), query.get("provider_image_input"), query.get("input_transport"), ""
    ) or "").strip().lower()
    provider_b64 = first_present(query.get("provider_b64"), query.get("provider_base64"))
    if provider_b64 is not None:
        provider_input = "b64" if parse_boolish(provider_b64, True) else "url"
    if provider_input in ("auto", "b64", "base64", "data", "data_uri", "url", "link"):
        controls["provider_input_mode"] = {
            "base64": "b64", "data": "b64", "data_uri": "b64", "link": "url"
        }.get(provider_input, provider_input)

    provider_output = str(first_present(
        query.get("provider_output"), query.get("provider_image_output"), query.get("output_transport"), ""
    ) or "").strip().lower()
    if provider_output in ("auto", "b64", "base64", "url", "link"):
        controls["provider_output_mode"] = {
            "base64": "b64", "link": "url"
        }.get(provider_output, provider_output)

    image_ack = str(first_present(
        query.get("image_ack"), query.get("image_delivery"), ""
    ) or "").strip().lower()
    require_image_ack = first_present(query.get("require_image_ack"), query.get("strict_image"))
    if require_image_ack is not None:
        image_ack = "strict" if parse_boolish(require_image_ack, True) else "off"
    if image_ack in ("required", "strict", "off", "none", "0", "false"):
        controls["image_ack_mode"] = "off" if image_ack in ("none", "0", "false") else image_ack

    safety = first_present(
        query.get("safety"), query.get("moderation"), query.get("safe_mode")
    )
    nsfw = first_present(query.get("nsfw"), query.get("allow_nsfw"))
    if safety is not None:
        controls["safety_enabled"] = bool(parse_boolish(safety, False))
    elif nsfw is not None:
        controls["safety_enabled"] = not bool(parse_boolish(nsfw, True))

    provider_params = {}
    for original_key, value in raw_query.items():
        key = str(original_key).strip()
        lowered = key.lower()
        if not key or lowered in QUERY_PROXY_KEYS:
            continue
        if lowered.startswith("provider."):
            key = key.split(".", 1)[1].strip()
        elif lowered.startswith("p."):
            key = key.split(".", 1)[1].strip()
        if key:
            provider_params[key] = parse_typed_query_value(value)
    if provider_params:
        controls["provider_params"] = provider_params

    return controls


def scope_query_controls_for_mode(controls, mode):
    scoped = dict(controls or {})
    mode_name = str(mode or "").strip().lower()
    if mode_name != "edit":
        scoped.pop("image_key", None)

    provider_params = dict(scoped.get("provider_params") or {})
    filtered = {}
    for original_key, value in provider_params.items():
        key = str(original_key or "").strip()
        lowered = key.lower()
        target_mode = ""
        for prefix, prefix_mode in (
            ("edit.", "edit"), ("edits.", "edit"),
            ("create.", "create"), ("generation.", "create"), ("generations.", "create"),
            ("speech.", "speech"),
            ("transcription.", "transcription"), ("transcribe.", "transcription"),
            ("translation.", "translation"), ("translate.", "translation"),
            ("audio.", "audio"),
            ("common.", "common"),
        ):
            if lowered.startswith(prefix):
                key = key[len(prefix):].strip()
                lowered = key.lower()
                target_mode = prefix_mode
                break
        if target_mode and target_mode not in (
            "common",
            mode_name,
            "audio" if mode_name in ("speech", "transcription", "translation") else "",
        ):
            logger.info("QUERY PARAM OMITTED mode=%s parameter=%s reason=endpoint_scope_%s", mode_name, original_key, target_mode)
            continue
        if mode_name != "edit" and lowered in EDIT_ONLY_PROVIDER_PARAMS:
            logger.info("QUERY PARAM OMITTED mode=%s parameter=%s reason=edit_endpoint_only", mode_name, original_key)
            continue
        if key:
            filtered[key] = value
    if filtered:
        scoped["provider_params"] = filtered
    else:
        scoped.pop("provider_params", None)
    return scoped


def parse_provider_slug_controls(provider_slug):
    text = str(provider_slug or "").strip()
    if ";" not in text:
        return text, {}
    parts = [part.strip() for part in text.split(";") if part.strip()]
    if not parts:
        return text, {}
    provider = parts[0]
    query_style = {}
    for token in parts[1:]:
        if "=" in token:
            key, value = token.split("=", 1)
            query_style[key.strip()] = value.strip()
            continue
        lowered = token.strip().lower()
        if lowered in ("url", "link", "b64", "base64", "b64_json", "both", "all"):
            query_style["ret"] = lowered
        elif lowered in ("webp", "png", "jpg", "jpeg", "provider", "raw", "default"):
            query_style["fmt"] = lowered
        elif lowered in ("nogeom", "no_geometry", "nosize"):
            query_style["geom"] = "off"
        elif lowered in ("nob64", "no_b64"):
            query_style["b64"] = "0"
        elif lowered in ("nourl", "no_url"):
            query_style["url"] = "0"
    return provider, parse_query_controls(query_style)


def merge_query_controls(*control_sets):
    merged = {}
    for controls in control_sets:
        controls = dict(controls or {})
        provider_params = dict(merged.get("provider_params") or {})
        provider_params.update(dict(controls.pop("provider_params", {}) or {}))
        merged.update(controls)
        if provider_params:
            merged["provider_params"] = provider_params
    return merged


def capability_for_mode(mode: str) -> str:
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
    }.get(str(mode or "").lower(), str(mode or "unknown"))


def apply_saved_route_profile(provider_slug, mode, json_data, form_data, explicit_controls):
    incoming_model = payload_value("model", json_data, form_data) or payload_value("modelId", json_data, form_data)
    profile = tank_dashboard.resolve_route_profile(
        provider_slug,
        incoming_model,
        capability_for_mode(mode),
    )
    if not profile:
        wrong_capability = tank_dashboard.resolve_route_profile(provider_slug, incoming_model)
        if wrong_capability:
            raise ValueError(
                f"Saved model alias '{incoming_model}' supports {wrong_capability.get('capability')}, "
                f"not {capability_for_mode(mode)}. Select an alias for this endpoint capability."
            )
        return explicit_controls, None
    actual_model = profile.get("model")
    if "model" in json_data or not form_data:
        json_data["model"] = actual_model
    else:
        form_data["model"] = actual_model
    stored_controls = dict(profile.get("controls") or {})
    stored_provider_params = dict(profile.get("provider_params") or {})
    if stored_provider_params:
        stored_controls["provider_params"] = stored_provider_params
    if profile.get("capability") == "images.edit" and profile.get("image_key"):
        stored_controls.setdefault("image_key", profile["image_key"])
    merged = merge_query_controls(stored_controls, explicit_controls)
    logger.info(
        "SAVED ROUTE PROFILE RESOLVED provider=%s alias=%s actual_model=%s capability=%s profile_id=%s",
        provider_slug,
        incoming_model,
        actual_model,
        profile.get("capability"),
        profile.get("profile_id"),
    )
    return merged, profile


def apply_provider_runtime_profile(provider_slug, mode, json_data, form_data, explicit_controls):
    incoming_model = payload_value("model", json_data, form_data) or payload_value("modelId", json_data, form_data)
    try:
        model, _image_key = parse_model_and_image_key(provider_slug, incoming_model)
    except Exception:
        model = incoming_model
    capability = capability_for_mode(mode)

    common_profile = {}
    common_controls = {}
    if capability.startswith("images."):
        common_runtime = tank_dashboard.provider_runtime_profile_get(
            provider_slug, model, "images.common"
        )
        common_profile = dict(common_runtime.get("profile") or {})
        common_controls = dict(common_profile.get("controls") or {})

        # A value supplied by the current client request is newer than a learned
        # model default. URI/query controls are merged later and remain absolute.
        incoming = {}
        incoming.update(json_data or {})
        incoming.update(form_data or {})
        incoming_parameter_keys = set(incoming)
        for container_key in ("extra_params", "extras", "openwebui_extra_params", "json"):
            if container_key in incoming:
                incoming_parameter_keys.update(merge_extra(incoming[container_key]))
        common_provider_params = dict(common_controls.get("provider_params") or {})
        for key in incoming_parameter_keys:
            common_provider_params.pop(str(key), None)
        if common_provider_params:
            common_controls["provider_params"] = common_provider_params
        else:
            common_controls.pop("provider_params", None)

    runtime = tank_dashboard.provider_runtime_profile_get(
        provider_slug, model, capability
    )
    profile = dict(runtime.get("profile") or {})
    capability_controls = dict(profile.get("controls") or {})
    learned_controls = merge_query_controls(common_controls, capability_controls)
    if str(provider_slug or "").strip().lower() == "wavespeed":
        # Older 15.x builds learned sync=true from the former default. Keep
        # those historical rows for auditability, but never let them silently
        # turn synchronous mode back on. Explicit request/profile controls are
        # merged below and remain the only normal override.
        learned_provider_params = dict(learned_controls.get("provider_params") or {})
        if "enable_sync_mode" in learned_provider_params:
            learned_provider_params.pop("enable_sync_mode", None)
            if learned_provider_params:
                learned_controls["provider_params"] = learned_provider_params
            else:
                learned_controls.pop("provider_params", None)
            logger.info(
                "WAVESPEED LEARNED SYNC OVERRIDE IGNORED provider=%s model=%s capability=%s",
                provider_slug,
                model,
                capability,
            )
    if learned_controls:
        logger.info(
            "LEARNED PROVIDER PROFILE APPLIED provider=%s model=%s capability=%s common=%s controls=%s",
            provider_slug, model, capability, bool(common_controls), learned_controls,
        )
    combined_profile = dict(common_profile)
    for key, value in profile.items():
        if isinstance(value, dict) and isinstance(combined_profile.get(key), dict):
            combined_profile[key] = {**combined_profile[key], **value}
        else:
            combined_profile[key] = value
    return merge_query_controls(learned_controls, explicit_controls), combined_profile


def format_order_from_value(value, fallback):
    fmt = normalize_image_format_name(value)
    if fmt in ("jpeg", "png", "webp"):
        return [fmt]
    if fmt in ("provider", "default", "raw"):
        return ["provider"]
    return list(fallback)


def build_return_policy(json_data, form_data, params, headers=None, query_controls=None):
    merged = {}
    merged.update(json_data or {})
    merged.update(form_data or {})
    merged.update(params or {})
    merged.update(query_controls or {})
    headers = headers or {}

    response_format = str(first_present(
        headers.get("x-tank-response-format"),
        headers.get("x-openai-response-format"),
        merged.get("response_format"),
        merged.get("return_mode"),
        "",
    )).strip().lower()

    # A saved model profile can carry its own return behavior. The global UI
    # setting is the fallback; URI/body controls still override for one call.
    delivery_mode = str(
        (query_controls or {}).get("client_return_mode")
        or (query_controls or {}).get("response_delivery")
        or CLIENT_IMAGE_RETURN_MODE
    ).strip().lower()
    delivery_order = str(
        (query_controls or {}).get("client_return_order")
        or CLIENT_IMAGE_RETURN_ORDER
    ).strip().lower()
    include_b64 = delivery_mode not in ("url", "url_only", "provider", "passthrough")
    include_url = delivery_mode not in ("base64", "b64", "b64_only", "provider", "passthrough")
    primary = "url" if delivery_order == "url_first" else "b64_json"
    if delivery_mode in ("provider", "passthrough"):
        include_b64 = include_url = True
    if delivery_mode in ("url", "url_only"):
        include_url, include_b64 = True, False
        primary = "url"
    elif delivery_mode in ("base64", "b64", "b64_only"):
        include_url, include_b64 = False, True
        primary = "b64_json"

    explicit_url = first_present(
        headers.get("x-tank-return-url"),
        merged.get("return_url"),
        merged.get("include_url"),
    )
    explicit_b64 = first_present(
        headers.get("x-tank-return-b64"),
        merged.get("return_b64"),
        merged.get("include_b64"),
    )
    include_url = parse_boolish(explicit_url, include_url)
    include_b64 = parse_boolish(explicit_b64, include_b64)

    explicit_return_control = explicit_url is not None or explicit_b64 is not None
    if response_format in ("url", "link"):
        primary = "url"
    elif response_format in ("b64_json", "base64", "b64"):
        primary = "b64_json"

    # Keep the alternate representation as an in-band fallback unless a caller
    # explicitly selected one return channel. Some OpenAI clients consume the
    # first recognized field, so output normalization emits ``primary`` first.
    if explicit_return_control:
        if include_url and not include_b64:
            primary = "url"
        elif include_b64 and not include_url:
            primary = "b64_json"

    uri_mode = str(first_present(
        (query_controls or {}).get("ret"), (query_controls or {}).get("return"),
        (query_controls or {}).get("return_mode"),
    ) or "").strip().lower()
    if uri_mode in ("both", "all"):
        include_url = include_b64 = True
        delivery_mode = "both"
    elif uri_mode in ("url", "link"):
        include_url, include_b64, primary = True, False, "url"
        delivery_mode = "url"
    elif uri_mode in ("b64", "base64", "b64_json"):
        include_url, include_b64, primary = False, True, "b64_json"
        delivery_mode = "base64"
    elif uri_mode in ("provider", "passthrough", "raw"):
        # The normalizer uses this marker to retain provider bytes/format.
        include_url = include_b64 = True
        delivery_mode = "provider"

    if not include_url and not include_b64:
        include_b64 = True
        primary = "b64_json"
    if primary == "url" and not include_url:
        primary = "b64_json"
    if primary == "b64_json" and not include_b64:
        primary = "url"
    return {
        "include_url": include_url,
        "include_b64": include_b64,
        "primary": primary,
        "response_format": response_format,
        "mode": delivery_mode,
        "order": delivery_order,
    }


