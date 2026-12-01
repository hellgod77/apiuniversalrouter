# =============================================================================
# PROVIDER BLOCK: VENICE
# =============================================================================
VENICE_EDIT_MIN_PIXELS = 65536
VENICE_EDIT_MAX_PIXELS = 33177600
VENICE_EDIT_MAX_BYTES = 25 * 1024 * 1024
VENICE_MULTI_EDIT_ASPECT_RATIOS = ("1:1", "3:2", "16:9", "21:9", "9:16", "2:3", "3:4", "4:5")


def venice_edit_image_bytes(plan):
    source_items = []
    for variant in plan.get("image_variants") or []:
        if variant.get("items"):
            source_items = list(variant["items"])
            break

    if not source_items:
        raise RuntimeError("Venice edit requires at least one input image.")
    if len(source_items) > 3:
        raise RuntimeError("Venice multi-edit accepts a maximum of 3 input images.")

    validated = []
    for index, item in enumerate(source_items, start=1):
        raw = image_item_to_bytes(item)
        if not raw:
            raise RuntimeError(f"Venice edit image {index} could not be normalized to image bytes.")
        if len(raw) > VENICE_EDIT_MAX_BYTES:
            raise RuntimeError(
                f"Venice edit image {index} is {len(raw)} bytes; uploaded files must be 25MB or smaller."
            )
        try:
            with Image.open(io.BytesIO(raw)) as image:
                width, height = image.size
        except Exception as exc:
            raise RuntimeError(f"Venice edit image {index} is not a readable image: {exc}") from exc
        pixels = int(width) * int(height)
        if pixels < VENICE_EDIT_MIN_PIXELS or pixels > VENICE_EDIT_MAX_PIXELS:
            raise RuntimeError(
                f"Venice edit image {index} is {width}x{height} ({pixels} pixels); "
                f"Venice requires {VENICE_EDIT_MIN_PIXELS}-{VENICE_EDIT_MAX_PIXELS} pixels."
            )
        validated.append(raw)
    return validated


def venice_multi_edit_aspect_ratio(value):
    normalized = str(value or "").strip()
    return normalized if normalized in VENICE_MULTI_EDIT_ASPECT_RATIOS else "auto"


def venice_payload(plan):
    geometry = plan["geometry"]
    params = provider_direct_param_payload("venice", plan)
    base = {
        "model": plan["model"],
        "prompt": plan["image_payload"]["prompt"],
    }
    base.update(params)
    base.setdefault("return_binary", False)
    base.update(provider_safety_payload("venice", plan))
    base.update(provider_geometry_payload("venice", plan))
    base = apply_skill_provider_params("venice", plan, base)
    if plan.get("provider_geometry_enabled", True):
        base.setdefault("aspect_ratio", geometry["aspect_ratio"])
    return base


def run_venice_caller(plan):
    direct_params = plan.get("direct_param_payload") or plan.get("param_payload") or {}
    base_url = str(direct_params.get("venice_base_url") or direct_params.get("base_url") or os.environ.get("VENICE_BASE_URL", "https://api.venice.ai")).rstrip("/")
    headers = {"Authorization": f"Bearer {plan['token']}", "Content-Type": "application/json"}
    if plan["mode"] == "edit":
        image_bytes = venice_edit_image_bytes(plan)
        params = provider_direct_param_payload("venice", plan)
        params.pop("response_format", None)
        params.pop("return_binary", None)
        if len(image_bytes) == 1:
            payload = {
                "model": plan["model"],
                "prompt": plan["image_payload"]["prompt"],
            }
            payload.update(params)
            if plan.get("provider_geometry_enabled", True):
                payload.setdefault("aspect_ratio", plan["geometry"]["aspect_ratio"])
            payload = apply_skill_provider_params("venice", plan, payload)
            payload["image"] = base64.b64encode(image_bytes[0]).decode("utf-8")
            endpoint = "/api/v1/image/edit"
        else:
            payload = {
                "modelId": plan["model"],
                "prompt": plan["image_payload"]["prompt"],
            }
            payload.update(params)
            payload.update(provider_safety_payload("venice", plan))
            payload.setdefault(
                "aspect_ratio",
                venice_multi_edit_aspect_ratio(plan["geometry"].get("aspect_ratio")),
            )
            if plan.get("provider_resolution_tier"):
                payload.setdefault("resolution", plan["provider_resolution_tier"])
            if normalize_image_format_name(payload.get("output_format")) == "jpeg":
                payload["output_format"] = "jpeg"
            payload = apply_skill_provider_params("venice", plan, payload)
            payload["images"] = [base64.b64encode(raw).decode("utf-8") for raw in image_bytes]
            endpoint = "/api/v1/image/multi-edit"
    else:
        payload = venice_payload(plan)
        endpoint = "/api/v1/image/generate"
    if plan.get("pure_mode"):
        pure_payload = {"prompt": str((plan.get("image_payload") or {}).get("prompt") or "")}
        for key in IMAGE_KEYS:
            if key in payload and image_transport_value_present(payload.get(key)):
                pure_payload[key] = payload[key]
        pure_payload.update(provider_direct_param_payload("venice", plan))
        payload = pure_payload
        logger.info(
            "PURE --{{}} VENICE PAYLOAD provider_defaults=false geometry=false keys=%s",
            list(payload.keys()),
        )
    payload.pop("base_url", None)
    payload.pop("venice_base_url", None)
    if not plan.get("pure_mode"):
        payload = apply_provider_source_output_defaults(
            payload, None, "venice", known_format_key="output_format"
        )
        payload = apply_query_direct_params("venice", plan, payload)
        payload = enforce_single_output_default("venice", plan, payload)
        payload = apply_provider_output_mode("venice", plan, payload)
        payload = apply_prompt_direct_params("venice", plan, payload)
    validate_provider_image_submission(
        "venice", plan, payload, "image" if int(plan.get("source_image_count") or 0) == 1 else "images"
    )
    tank_dashboard.record_provider_attempt(
        plan.get("request_id"),
        "venice",
        plan["model"],
        payload,
        attempt=1,
        transport="rest",
    )
    logger.info("VENICE URI SILO model=%s mode=%s endpoint=%s keys=%s", plan["model"], plan["mode"], endpoint, list(payload.keys()))
    response = requests.post(f"{base_url}{endpoint}", json=payload, headers=headers, timeout=(10, plan["timeout_seconds"] or 600))
    if response.status_code >= 400:
        raise RuntimeError(f"Venice API error: HTTP {response.status_code}: {response.text}")
    remember_successful_client_image_defaults("venice", plan, payload)
    content_type = response.headers.get("content-type", "")
    if "image/" in content_type and response.content:
        return response.content
    try:
        return response.json()
    except Exception:
        if response.content:
            return response.content
        raise RuntimeError("Venice API returned an empty or unparseable response.")



def run_venice_audio_caller(plan):
    direct = dict(plan.get("direct_param_payload") or {})
    base = str(
        direct.pop("venice_base_url", None)
        or direct.pop("base_url", None)
        or os.environ.get("VENICE_BASE_URL", "https://api.venice.ai")
    ).rstrip("/")
    if not base.endswith("/api/v1"):
        base = f"{base}/api/v1"
    client = OpenAI(api_key=plan["token"], base_url=base, timeout=plan["timeout_seconds"], max_retries=0)
    mode = plan["mode"]
    if mode == "speech":
        voice = direct.pop("voice", None)
        if not voice:
            raise ValueError("Venice audio speech requires the OpenAI voice field.")
        standard = {
            "model": plan["model"],
            "input": plan["speech_input"],
            "voice": voice,
            "response_format": plan["response_format"],
            "speed": direct.pop("speed", None),
            "instructions": direct.pop("instructions", None),
        }
        kwargs = openai_sdk_method_kwargs(client.audio.speech.create, standard, direct)
        tank_dashboard.record_provider_attempt(
            plan.get("request_id"), "venice", plan["model"], kwargs,
            attempt=1, transport="sdk:openai",
        )
        result = client.audio.speech.create(**kwargs)
        raw = provider_audio_bytes(result, plan["timeout_seconds"])
        if not raw:
            raise RuntimeError("Venice audio speech returned no readable audio bytes.")
        return raw

    audio_value = plan["audio_input"]
    if isinstance(audio_value, str) and audio_value.startswith(("http://", "https://")):
        audio_value = fetch_provider_result_url(audio_value, plan["timeout_seconds"]).content
    if not isinstance(audio_value, (bytes, bytearray, memoryview)):
        raise ValueError("Venice transcription/translation requires uploaded audio bytes or a readable audio URL.")
    audio_bytes = bytes(audio_value)
    file_tuple = (audio_filename(audio_bytes), audio_bytes, detect_audio_media_type(audio_bytes))
    standard = {
        "file": file_tuple,
        "model": plan["model"],
        "response_format": plan["response_format"],
        "language": direct.pop("language", None),
        "prompt": direct.pop("prompt", None),
        "temperature": direct.pop("temperature", None),
        "timestamp_granularities": direct.pop("timestamp_granularities", None),
    }
    method = client.audio.translations.create if mode == "translation" else client.audio.transcriptions.create
    kwargs = openai_sdk_method_kwargs(method, standard, direct)
    audit_payload = dict(kwargs)
    audit_payload["file"] = {"name": file_tuple[0], "audio_bytes": len(audio_bytes), "content_type": file_tuple[2]}
    tank_dashboard.record_provider_attempt(
        plan.get("request_id"), "venice", plan["model"], audit_payload,
        attempt=1, transport="sdk:openai",
    )
    return provider_asr_result(method(**kwargs), plan["timeout_seconds"])


register_provider_driver("venice", image_caller=run_venice_caller)
