# =============================================================================
# PROVIDER BLOCK: HUGGING FACE INFERENCE PROVIDERS
# =============================================================================
HUGGINGFACE_CATALOG_TTL_SECONDS = max(300, int(os.environ.get("TANK_HF_CATALOG_TTL", "21600")))
HUGGINGFACE_CATALOG_LIMIT_PER_TASK = max(1, int(os.environ.get("TANK_HF_CATALOG_LIMIT_PER_TASK", "200")))
HUGGINGFACE_CATALOG_LOCK = asyncio.Lock()

HUGGINGFACE_TASK_CAPABILITIES = {
    "text-to-image": ("images.generate",),
    "image-to-image": ("images.edit",),
    "text-to-speech": ("audio.speech",),
    "automatic-speech-recognition": ("audio.transcribe", "audio.translate"),
}


def huggingface_request_token(request: Request) -> str:
    auth = str(request.headers.get("authorization") or "").strip()
    if auth.lower().startswith("bearer "):
        return auth.split(None, 1)[1].strip()
    return str(request.headers.get("x-api-key") or "").strip()


def huggingface_mapping_dict(mapping) -> Dict[str, Any]:
    if isinstance(mapping, dict):
        return dict(mapping)
    return {
        key: getattr(mapping, key, None)
        for key in (
            "provider", "hf_model_id", "provider_id", "status", "task",
            "adapter", "adapter_weights_path", "type",
        )
        if getattr(mapping, key, None) is not None
    }


def refresh_huggingface_catalog(token: str = "") -> int:
    api = HfApi(token=token or False)
    entries = []
    task_errors = []
    for task, capabilities in HUGGINGFACE_TASK_CAPABILITIES.items():
        try:
            models = api.list_models(
                pipeline_tag=task,
                inference_provider="all",
                limit=HUGGINGFACE_CATALOG_LIMIT_PER_TASK,
                expand=["pipeline_tag", "inferenceProviderMapping", "createdAt"],
            )
            for info in models:
                mappings = [
                    huggingface_mapping_dict(mapping)
                    for mapping in (getattr(info, "inference_provider_mapping", None) or [])
                ]
                live_mappings = [
                    mapping for mapping in mappings
                    if str(mapping.get("status") or "live").lower() == "live"
                ]
                if not live_mappings:
                    continue
                created = getattr(info, "created_at", None)
                created_at = created.timestamp() if hasattr(created, "timestamp") else None
                for capability in capabilities:
                    entries.append({
                        "model": str(info.id),
                        "capability": capability,
                        "task": task,
                        "status": "live",
                        "provider_mappings": live_mappings,
                        "model_created_at": created_at,
                    })
        except Exception as exc:
            task_errors.append(f"{task}: {exc}")
    if task_errors:
        raise RuntimeError("Hugging Face catalog refresh was incomplete: " + "; ".join(task_errors))
    count = tank_dashboard.replace_provider_catalog("huggingface", entries)
    logger.info(
        "HUGGINGFACE CATALOG REFRESHED models=%s task_limit=%s",
        count,
        HUGGINGFACE_CATALOG_LIMIT_PER_TASK,
    )
    return count


async def ensure_huggingface_catalog(request: Request = None, force: bool = False) -> int:
    cached = tank_dashboard.provider_catalog(provider="huggingface")
    newest = max((float(row.get("fetched_at") or 0) for row in cached), default=0.0)
    if cached and not force and time.time() - newest < HUGGINGFACE_CATALOG_TTL_SECONDS:
        return len(cached)
    async with HUGGINGFACE_CATALOG_LOCK:
        cached = tank_dashboard.provider_catalog(provider="huggingface")
        newest = max((float(row.get("fetched_at") or 0) for row in cached), default=0.0)
        if cached and not force and time.time() - newest < HUGGINGFACE_CATALOG_TTL_SECONDS:
            return len(cached)
        token = huggingface_request_token(request) if request is not None else ""
        loop = asyncio.get_running_loop()
        try:
            return await loop.run_in_executor(PROVIDER_EXECUTOR, refresh_huggingface_catalog, token)
        except Exception as exc:
            if cached:
                logger.warning("Hugging Face catalog refresh failed; serving cached catalog: %s", exc)
                return len(cached)
            raise


def huggingface_input_images(plan):
    items = next(
        (
            variant.get("items") or []
            for variant in (plan.get("image_variants") or [])
            if variant.get("items")
        ),
        [],
    )
    images = [image_item_to_bytes(item) for item in items]
    return [item for item in images if item]


def huggingface_image_bytes(result):
    if isinstance(result, (bytes, bytearray)):
        return bytes(result)
    if isinstance(result, Image.Image):
        output = io.BytesIO()
        result.save(output, format="PNG")
        return output.getvalue()
    if hasattr(result, "read"):
        raw = result.read()
        if raw:
            return raw if isinstance(raw, bytes) else bytes(raw)
    raise RuntimeError(
        f"Hugging Face returned unsupported image type: {type(result).__name__}"
    )


def huggingface_text_to_image_params(params):
    accepted = {
        "negative_prompt", "height", "width", "num_inference_steps",
        "guidance_scale", "scheduler", "seed",
    }
    method_params = {}
    extra_body = {}
    supplied_extra = params.get("extra_body")
    if isinstance(supplied_extra, dict):
        extra_body.update(supplied_extra)
    for key, value in params.items():
        if key == "extra_body":
            continue
        if key == "target_size" and isinstance(value, dict):
            if value.get("width") is not None:
                method_params["width"] = int(value["width"])
            if value.get("height") is not None:
                method_params["height"] = int(value["height"])
        elif key in accepted:
            method_params[key] = value
        else:
            extra_body[key] = value
    if extra_body:
        method_params["extra_body"] = extra_body
    return method_params


def run_huggingface_caller(plan):
    model = str(plan["model"] or "").strip()
    if not model:
        raise RuntimeError("Hugging Face model is required.")
    client = InferenceClient(
        provider="auto",
        api_key=plan["token"],
        timeout=plan["timeout_seconds"],
    )
    params = provider_direct_param_payload("huggingface", plan)
    if not plan.get("pure_mode"):
        params.pop("response_format", None)
        params.update(provider_safety_payload("huggingface", plan))
    if not plan.get("pure_mode") and plan.get("provider_dimensions_enabled", True):
        geometry = plan.get("geometry") or {}
        if geometry.get("width") and geometry.get("height"):
            params.setdefault(
                "target_size",
                {
                    "width": int(geometry["width"]),
                    "height": int(geometry["height"]),
                },
            )
        params = apply_skill_provider_params("huggingface", plan, params)
    if not plan.get("pure_mode"):
        params = apply_query_direct_params("huggingface", plan, params)
        params = enforce_single_output_default("huggingface", plan, params)
        params = apply_prompt_direct_params("huggingface", plan, params)
    else:
        logger.info(
            "PURE --{{}} HUGGINGFACE PAYLOAD provider_defaults=false geometry=false keys=%s",
            list(params.keys()),
        )
    prompt = str((plan.get("image_payload") or {}).get("prompt") or "")
    images = huggingface_input_images(plan)
    if plan["mode"] == "edit":
        if not images:
            raise RuntimeError("Hugging Face image edit requires one input image.")
        if len(images) > 1:
            raise RuntimeError(
                "Hugging Face InferenceClient image_to_image accepts one input image. "
                "Send one image or use a provider/model-specific direct endpoint."
            )
        audit_payload = {
            "task": "image_to_image",
            "model": model,
            "prompt": prompt,
            "image": images[0],
            **params,
        }
        validate_provider_image_submission("huggingface", plan, audit_payload, "image")
        tank_dashboard.record_provider_attempt(
            plan.get("request_id"),
            "huggingface",
            model,
            audit_payload,
            attempt=1,
            transport="sdk:auto",
        )
        logger.info(
            "HUGGINGFACE SDK AUTO model=%s task=image_to_image keys=%s",
            model,
            list(audit_payload.keys()),
        )
        result = client.image_to_image(
            images[0],
            prompt=prompt,
            model=model,
            **params,
        )
    else:
        params = huggingface_text_to_image_params(params)
        audit_payload = {
            "task": "text_to_image",
            "model": model,
            "prompt": prompt,
            **params,
        }
        tank_dashboard.record_provider_attempt(
            plan.get("request_id"),
            "huggingface",
            model,
            audit_payload,
            attempt=1,
            transport="sdk:auto",
        )
        logger.info(
            "HUGGINGFACE SDK AUTO model=%s task=text_to_image keys=%s",
            model,
            list(audit_payload.keys()),
        )
        result = client.text_to_image(
            prompt,
            model=model,
            **params,
        )
    remember_successful_client_image_defaults("huggingface", plan, params)
    return huggingface_image_bytes(result)



def build_huggingface_audio_plan(mode, headers, json_data, form_data, files_data, query_controls):
    model = payload_value("model", json_data, form_data) or payload_value("modelId", json_data, form_data)
    model = str(model or "").strip()
    if model.lower().startswith("huggingface/"):
        model = model[len("huggingface/"):]
    if not model:
        raise ValueError("Hugging Face audio model is required.")
    token = extract_token("huggingface", headers, json_data, form_data)
    if not token:
        raise ValueError("No Hugging Face token provided; send it in the Authorization header.")

    merged = dict(json_data or {})
    merged.update(form_data or {})
    params = collect_route_params(json_data, form_data)
    for key in ("input", "file", "audio", "input_audio", "model", "modelId"):
        params.pop(key, None)
    query_direct = dict((query_controls or {}).get("provider_params") or {})
    sdk_provider = str(
        query_direct.pop("hf_provider", None)
        or query_direct.pop("inference_provider", None)
        or "auto"
    ).strip() or "auto"
    params.update(query_direct)
    response_default = "mp3" if mode == "speech" else "json"
    response_format = str(
        query_direct.get("response_format")
        or payload_value("response_format", json_data, form_data, response_default)
        or response_default
    ).strip().lower()
    if mode == "speech":
        params.setdefault("response_format", response_format)

    text = ""
    audio = None
    if mode == "speech":
        text = str(payload_value("input", json_data, form_data, "") or "")
        if not text:
            raise ValueError("OpenAI audio speech requires the input text field.")
    else:
        audio = collect_audio_input(json_data, form_data, files_data)
        if audio is None:
            raise ValueError("OpenAI audio transcription/translation requires a file upload or audio input.")

    return {
        "provider": "huggingface",
        "mode": mode,
        "model": model,
        "token": token,
        "sdk_provider": sdk_provider,
        "query_controls": query_controls or {},
        "image_key": "",
        "image_variants": [],
        "image_payload": {"prompt": text or str(payload_value("prompt", json_data, form_data, "") or "")},
        "geometry": {},
        "param_payload": params,
        "direct_param_payload": dict(params),
        "query_direct_param_payload": query_direct,
        "prompt_direct_param_payload": {},
        "audio_input": audio,
        "speech_input": text,
        "response_format": response_format,
        "timeout_seconds": get_retry_limit(
            collect_local_controls(json_data, form_data),
            "provider_timeout",
            DEFAULT_PROVIDER_TIMEOUT_SECONDS,
        ),
        "selected_transport": f"sdk:{sdk_provider}",
    }


def huggingface_text_to_speech_params(params):
    accepted = {
        "do_sample", "early_stopping", "epsilon_cutoff", "eta_cutoff",
        "max_length", "max_new_tokens", "min_length", "min_new_tokens",
        "num_beam_groups", "num_beams", "penalty_alpha", "temperature",
        "top_k", "top_p", "typical_p", "use_cache",
    }
    method_params = {}
    extra_body = {}
    supplied_extra = params.get("extra_body")
    if isinstance(supplied_extra, dict):
        extra_body.update(supplied_extra)
    for key, value in params.items():
        if key == "extra_body":
            continue
        if key in accepted:
            method_params[key] = value
        else:
            extra_body[key] = value
    if extra_body:
        method_params["extra_body"] = extra_body
    return method_params


def huggingface_asr_extra_body(params, mode):
    extra_body = {}
    supplied_extra = params.get("extra_body")
    if isinstance(supplied_extra, dict):
        extra_body.update(supplied_extra)
    for key, value in params.items():
        if key in ("extra_body", "response_format"):
            continue
        if key == "timestamp_granularities" and value:
            extra_body.setdefault("return_timestamps", True)
        else:
            extra_body[key] = value
    if mode == "translation":
        extra_body.setdefault("task", "translate")
    return extra_body


def plain_huggingface_value(value):
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    if isinstance(value, (bytes, bytearray, memoryview)):
        return {"audio_bytes": len(value)}
    if isinstance(value, dict):
        return {str(key): plain_huggingface_value(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [plain_huggingface_value(item) for item in value]
    if hasattr(value, "text"):
        result = {"text": plain_huggingface_value(getattr(value, "text", ""))}
        chunks = getattr(value, "chunks", None)
        if chunks is not None:
            result["chunks"] = plain_huggingface_value(chunks)
        return result
    if hasattr(value, "model_dump"):
        return plain_huggingface_value(value.model_dump())
    if hasattr(value, "__dict__"):
        return plain_huggingface_value(vars(value))
    return str(value)


def run_huggingface_audio_caller(plan):
    client = InferenceClient(
        provider=plan.get("sdk_provider") or "auto",
        api_key=plan["token"],
        timeout=plan["timeout_seconds"],
    )
    params = dict(plan.get("direct_param_payload") or {})
    mode = plan["mode"]
    if mode == "speech":
        method_params = huggingface_text_to_speech_params(params)
        audit_payload = {
            "task": "text_to_speech",
            "model": plan["model"],
            "input": plan["speech_input"],
            **method_params,
        }
        tank_dashboard.record_provider_attempt(
            plan.get("request_id"), "huggingface", plan["model"], audit_payload,
            attempt=1, transport=plan["selected_transport"],
        )
        result = client.text_to_speech(
            plan["speech_input"], model=plan["model"], **method_params
        )
        if not isinstance(result, (bytes, bytearray)):
            raise RuntimeError(f"Hugging Face text_to_speech returned {type(result).__name__}, not audio bytes.")
        return bytes(result)

    extra_body = huggingface_asr_extra_body(params, mode)
    audit_payload = {
        "task": "automatic_speech_recognition",
        "mode": mode,
        "model": plan["model"],
        "audio_bytes": len(plan["audio_input"]),
        "extra_body": extra_body,
    }
    tank_dashboard.record_provider_attempt(
        plan.get("request_id"), "huggingface", plan["model"], audit_payload,
        attempt=1, transport=plan["selected_transport"],
    )
    result = client.automatic_speech_recognition(
        plan["audio_input"],
        model=plan["model"],
        extra_body=extra_body or None,
    )
    return plain_huggingface_value(result)


register_provider_driver("huggingface", image_caller=run_huggingface_caller)
register_provider_driver("hf", image_caller=run_huggingface_caller)
