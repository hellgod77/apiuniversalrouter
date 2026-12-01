def coerce_audio_input(value):
    if value is None:
        return None
    if isinstance(value, (bytes, bytearray, memoryview)):
        return bytes(value)
    if not isinstance(value, str):
        return None
    text = value.strip()
    if not text:
        return None
    if text.startswith(("http://", "https://")):
        return text
    if text.startswith("data:") and "," in text:
        try:
            return base64.b64decode(text.split(",", 1)[1], validate=False)
        except Exception:
            return None
    try:
        return base64.b64decode(text, validate=False)
    except Exception:
        return None


def collect_audio_input(json_data, form_data, files_data):
    for key in ("file", "audio", "input_audio", "input"):
        values = (files_data or {}).get(key) or []
        if values:
            return bytes(values[0])
    for key in ("file", "audio", "input_audio", "input"):
        value = payload_value(key, json_data, form_data, None)
        audio = coerce_audio_input(value)
        if audio is not None:
            return audio
    return None



class NamedAudioBytesIO(io.BytesIO):
    def __init__(self, data: bytes, name: str):
        super().__init__(data)
        self.name = name


def audio_filename(data: bytes) -> str:
    media_type = detect_audio_media_type(data)
    extension = {
        "audio/flac": "flac",
        "audio/ogg": "ogg",
        "audio/wav": "wav",
        "audio/mpeg": "mp3",
    }.get(media_type, "bin")
    return f"audio.{extension}"


def provider_audio_model(provider_slug, model):
    value = str(model or "").strip()
    prefixes = {
        "replicate": ("replicate/",),
        "wavespeed": ("wavespeed/",),
        "venice": ("venice/",),
        "huggingface": ("huggingface/", "hf/"),
    }.get(provider_slug, ())
    for prefix in prefixes:
        if value.lower().startswith(prefix):
            return value[len(prefix):]
    return value


def build_provider_audio_plan(provider_slug, mode, headers, json_data, form_data, files_data, query_controls):
    model = provider_audio_model(
        provider_slug,
        payload_value("model", json_data, form_data) or payload_value("modelId", json_data, form_data),
    )
    if not model:
        raise ValueError(f"{provider_slug.title()} audio model is required.")
    token = extract_token(provider_slug, headers, json_data, form_data)
    if not token:
        raise ValueError(f"No {provider_slug.title()} token provided; send it in the Authorization header.")

    params = collect_route_params(json_data, form_data)
    for key in ("input", "file", "audio", "audio_file", "input_audio", "model", "modelId"):
        params.pop(key, None)
    query_direct = dict((query_controls or {}).get("provider_params") or {})
    params.update(query_direct)
    response_default = "mp3" if mode == "speech" else "json"
    response_format = str(
        query_direct.get("response_format")
        or payload_value("response_format", json_data, form_data, response_default)
        or response_default
    ).strip().lower()
    speech_input = ""
    audio_input = None
    if mode == "speech":
        speech_input = str(payload_value("input", json_data, form_data, "") or "")
        if not speech_input:
            raise ValueError("OpenAI audio speech requires the input text field.")
    else:
        audio_input = collect_audio_input(json_data, form_data, files_data)
        if audio_input is None:
            raise ValueError("OpenAI audio transcription/translation requires a file upload or audio input.")

    return {
        "provider": provider_slug,
        "mode": mode,
        "model": model,
        "token": token,
        "query_controls": query_controls or {},
        "image_key": "",
        "image_variants": [],
        "image_payload": {"prompt": speech_input or str(payload_value("prompt", json_data, form_data, "") or "")},
        "geometry": {},
        "param_payload": dict(params),
        "direct_param_payload": dict(params),
        "query_direct_param_payload": query_direct,
        "prompt_direct_param_payload": {},
        "audio_input": audio_input,
        "speech_input": speech_input,
        "response_format": response_format,
        "timeout_seconds": get_retry_limit(
            collect_local_controls(json_data, form_data),
            "provider_timeout",
            DEFAULT_PROVIDER_TIMEOUT_SECONDS,
        ),
        "selected_transport": "sdk",
    }


def schema_property_key(properties, candidates):
    lowered = {str(key).lower(): key for key in properties}
    for candidate in candidates:
        if candidate.lower() in lowered:
            return lowered[candidate.lower()]
    return None


def schema_audio_input_key(properties):
    key = schema_property_key(
        properties,
        ("file", "audio", "audio_file", "input_audio", "audio_url", "file_url", "input_file", "audio_input"),
    )
    if key:
        return key
    for property_key, property_schema in properties.items():
        description = " ".join((
            str(property_key),
            str((property_schema or {}).get("title") or ""),
            str((property_schema or {}).get("description") or ""),
        )).lower()
        if "audio" in description and any(marker in description for marker in ("file", "url", "input", "upload")):
            return property_key
    return None


def schema_audio_text_key(properties):
    key = schema_property_key(properties, ("input", "text", "prompt", "script", "content", "transcript", "lyrics"))
    if key:
        return key
    for property_key, property_schema in properties.items():
        description = " ".join((
            str(property_key),
            str((property_schema or {}).get("title") or ""),
            str((property_schema or {}).get("description") or ""),
        )).lower()
        if any(marker in description for marker in ("text to speak", "text to synthesize", "speech text", "input text")):
            return property_key
    return None


def schema_alias_value(params, properties, source_key, candidates):
    if source_key not in params:
        return None, None
    target = schema_property_key(properties, candidates)
    return target, params[source_key] if target else None


def coerce_audio_schema_value(key, value, property_schema, provider, model):
    allowed = schema_allowed_values(property_schema)
    if allowed:
        match = next(
            (item for item in allowed if str(item).lower() == str(value).lower()),
            None,
        )
        if match is None:
            raise ValueError(
                f"{provider.title()} schema for '{model}' rejects {key}={value!r}; "
                f"allowed values are: {', '.join(str(item) for item in allowed)}"
            )
        return match
    property_type = schema_property_type(property_schema)
    if isinstance(value, str):
        parsed = parse_typed_query_value(value)
        if property_type == "string":
            return value
        value = parsed
    if property_type == "integer" and not isinstance(value, bool):
        try:
            return int(value)
        except Exception as exc:
            raise ValueError(f"{provider.title()} schema field '{key}' requires an integer.") from exc
    if property_type == "number" and not isinstance(value, bool):
        try:
            return float(value)
        except Exception as exc:
            raise ValueError(f"{provider.title()} schema field '{key}' requires a number.") from exc
    if property_type == "boolean" and not isinstance(value, bool):
        parsed_bool = parse_boolish(value, None)
        if parsed_bool is None:
            raise ValueError(f"{provider.title()} schema field '{key}' requires true or false.")
        return parsed_bool
    if property_type == "array" and not isinstance(value, list):
        raise ValueError(f"{provider.title()} schema field '{key}' requires a JSON array.")
    if property_type == "object" and not isinstance(value, dict):
        raise ValueError(f"{provider.title()} schema field '{key}' requires a JSON object.")
    return value


def build_schema_audio_payload(plan, schema):
    properties = dict((schema or {}).get("properties") or {})
    if not properties:
        raise ValueError(
            f"{plan['provider'].title()} model schema is unavailable for '{plan['model']}'. "
            "Audio submission stopped before the paid provider call because its fields cannot be verified."
        )

    params = dict(plan.get("direct_param_payload") or {})
    query_direct = dict(plan.get("query_direct_param_payload") or {})
    unknown_query = sorted(key for key in query_direct if key not in properties)
    if unknown_query:
        raise ValueError(
            f"{plan['provider'].title()} schema for '{plan['model']}' does not contain query parameter(s): "
            f"{', '.join(unknown_query)}. Available fields: {', '.join(properties)}"
        )

    payload = {key: value for key, value in params.items() if key in properties and value is not None}
    alias_groups = {
        "voice": ("voice", "voice_id", "speaker", "speaker_id", "voice_name"),
        "speed": ("speed", "speaking_rate", "speech_rate", "rate"),
        "language": ("language", "language_code", "lang"),
        "prompt": ("prompt", "initial_prompt", "instructions"),
        "temperature": ("temperature",),
        "seed": ("seed",),
        "response_format": ("response_format", "output_format", "audio_format", "format", "codec"),
        "timestamp_granularities": ("timestamp_granularities", "return_timestamps", "timestamps"),
    }
    for source_key, candidates in alias_groups.items():
        source_value = plan.get("response_format") if source_key == "response_format" else params.get(source_key)
        if source_value is None:
            continue
        target_key = schema_property_key(properties, candidates)
        if target_key and target_key not in payload:
            payload[target_key] = source_value

    audio_key = None
    if plan["mode"] == "speech":
        text_key = schema_audio_text_key(properties)
        if not text_key:
            raise ValueError(
                f"{plan['provider'].title()} schema for '{plan['model']}' has no identifiable text input field. "
                f"Available fields: {', '.join(properties)}"
            )
        payload[text_key] = plan["speech_input"]
    else:
        audio_key = schema_audio_input_key(properties)
        if not audio_key:
            raise ValueError(
                f"{plan['provider'].title()} schema for '{plan['model']}' has no identifiable audio input field. "
                f"Available fields: {', '.join(properties)}"
            )
        if plan["mode"] == "translation":
            translate_key = schema_property_key(properties, ("translate", "translate_to_english"))
            task_key = schema_property_key(properties, ("task", "mode", "operation"))
            if translate_key:
                payload[translate_key] = True
            elif task_key:
                allowed = [str(value).lower() for value in schema_allowed_values(properties.get(task_key) or {})]
                translation_value = next((value for value in allowed if value in ("translate", "translation")), None)
                if not translation_value:
                    raise ValueError(
                        f"{plan['provider'].title()} schema for '{plan['model']}' does not advertise a translation task."
                    )
                payload[task_key] = translation_value
            else:
                raise ValueError(
                    f"{plan['provider'].title()} schema for '{plan['model']}' does not advertise audio translation."
                )

    logical_fields = set(payload)
    if audio_key:
        logical_fields.add(audio_key)
    missing = []
    for key in schema.get("required") or []:
        if key in logical_fields:
            continue
        property_schema = properties.get(key) or {}
        if "default" in property_schema:
            payload[key] = property_schema["default"]
        else:
            missing.append(key)
    if missing:
        raise ValueError(
            f"{plan['provider'].title()} schema for '{plan['model']}' requires parameter(s): {', '.join(missing)}. "
            "Supply them in the request body or query URI before retrying."
        )
    for key in list(payload):
        payload[key] = coerce_audio_schema_value(
            key, payload[key], properties.get(key) or {}, plan["provider"], plan["model"]
        )
    return payload, audio_key


def provider_plain_value(value):
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    if isinstance(value, (bytes, bytearray, memoryview)):
        return bytes(value)
    if isinstance(value, dict):
        return {str(key): provider_plain_value(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [provider_plain_value(item) for item in value]
    if hasattr(value, "model_dump"):
        return provider_plain_value(value.model_dump())
    if hasattr(value, "dict") and callable(value.dict):
        return provider_plain_value(value.dict())
    if hasattr(value, "read") and callable(value.read):
        return value
    if hasattr(value, "__dict__"):
        return provider_plain_value(vars(value))
    return str(value)


def fetch_provider_result_url(url, timeout_seconds):
    response = requests.get(
        str(url),
        timeout=(10, int(timeout_seconds or DEFAULT_PROVIDER_TIMEOUT_SECONDS)),
        headers={"User-Agent": f"TankProxy/{VERSION}"},
    )
    response.raise_for_status()
    return response


def provider_audio_bytes(value, timeout_seconds):
    if isinstance(value, (bytes, bytearray, memoryview)):
        return bytes(value)
    if hasattr(value, "read") and callable(value.read):
        raw = value.read()
        if isinstance(raw, (bytes, bytearray, memoryview)):
            return bytes(raw)
    if isinstance(value, str):
        text = value.strip()
        if text.startswith(("http://", "https://")):
            return fetch_provider_result_url(text, timeout_seconds).content
        if text.startswith("data:") and "," in text:
            return base64.b64decode(text.split(",", 1)[1], validate=False)
        return None
    if isinstance(value, dict):
        for key in ("audio", "output", "outputs", "url", "uri", "file", "result", "data"):
            if key in value:
                raw = provider_audio_bytes(value[key], timeout_seconds)
                if raw:
                    return raw
    if isinstance(value, (list, tuple)):
        for item in value:
            raw = provider_audio_bytes(item, timeout_seconds)
            if raw:
                return raw
    plain = provider_plain_value(value)
    if plain is not value:
        return provider_audio_bytes(plain, timeout_seconds)
    return None


def provider_asr_result(value, timeout_seconds):
    if hasattr(value, "read") and callable(value.read):
        return provider_asr_result(value.read(), timeout_seconds)
    plain = provider_plain_value(value)
    if isinstance(plain, bytes):
        return {"text": plain.decode("utf-8", errors="replace")}
    if isinstance(plain, str):
        text = plain.strip()
        if text.startswith(("http://", "https://")):
            response = fetch_provider_result_url(text, timeout_seconds)
            try:
                return provider_asr_result(response.json(), timeout_seconds)
            except Exception:
                return {"text": response.text}
        return {"text": plain}
    if isinstance(plain, list):
        if all(isinstance(item, str) for item in plain):
            return {"text": "\n".join(item for item in plain if item)}
        for item in plain:
            result = provider_asr_result(item, timeout_seconds)
            if result.get("text"):
                return result
        return {"text": ""}
    if isinstance(plain, dict):
        for key in ("text", "transcription", "translation", "translated_text"):
            if plain.get(key) is not None:
                result = dict(plain)
                result["text"] = str(plain[key])
                return result
        for key in ("output", "outputs", "result", "results", "data"):
            if key in plain:
                result = provider_asr_result(plain[key], timeout_seconds)
                if result.get("text"):
                    return result
        return {"text": json.dumps(plain, ensure_ascii=True, default=str)}
    return {"text": str(plain or "")}


def run_schema_audio_caller(plan):
    provider = plan["provider"]
    schema = replicate_input_schema(plan["model"], plan["token"]) if provider == "replicate" else wavespeed_input_schema(plan["model"], plan["token"])
    payload, audio_key = build_schema_audio_payload(plan, schema)
    if provider == "replicate":
        if replicate is None:
            raise RuntimeError("Replicate SDK is not installed.")
        audit_payload = dict(payload)
        if audio_key:
            audio_value = plan["audio_input"]
            audit_payload[audio_key] = {
                "source": "uploaded_file" if isinstance(audio_value, (bytes, bytearray, memoryview)) else "reference",
                "filename": audio_filename(bytes(audio_value)) if isinstance(audio_value, (bytes, bytearray, memoryview)) else "",
                "bytes": len(audio_value) if isinstance(audio_value, (bytes, bytearray, memoryview)) else None,
                "content_type": "audio/*",
            }
            payload[audio_key] = (
                NamedAudioBytesIO(bytes(audio_value), audio_filename(bytes(audio_value)))
                if isinstance(audio_value, (bytes, bytearray, memoryview))
                else audio_value
            )
        tank_dashboard.record_provider_attempt(
            plan.get("request_id"), provider, plan["model"], audit_payload,
            attempt=1, transport="sdk:schema",
        )
        client = replicate.Client(api_token=plan["token"])
        result = client.run(plan["model"], input=payload, use_file_output=True)
    else:
        client = wavespeed.Client(api_key=plan["token"])
        if audio_key:
            audio_value = plan["audio_input"]
            if isinstance(audio_value, (bytes, bytearray, memoryview)):
                stream = NamedAudioBytesIO(bytes(audio_value), audio_filename(bytes(audio_value)))
                payload[audio_key] = client.upload(stream, timeout=plan["timeout_seconds"])
            else:
                payload[audio_key] = audio_value
        audit_payload = dict(payload)
        if audio_key:
            audio_value = plan["audio_input"]
            submitted = payload[audio_key]
            if isinstance(submitted, str) and submitted.startswith(("http://", "https://")):
                from urllib.parse import urlsplit
                audit_payload[audio_key] = {
                    "source": "provider_upload_url" if isinstance(audio_value, (bytes, bytearray, memoryview)) else "reference_url",
                    "host": urlsplit(submitted).hostname or "",
                    "filename": audio_filename(bytes(audio_value)) if isinstance(audio_value, (bytes, bytearray, memoryview)) else "",
                    "bytes": len(audio_value) if isinstance(audio_value, (bytes, bytearray, memoryview)) else None,
                }
        tank_dashboard.record_provider_attempt(
            plan.get("request_id"), provider, plan["model"], audit_payload,
            attempt=1, transport="sdk:schema",
        )
        result = client.run(
            plan["model"], payload, timeout=plan["timeout_seconds"],
            enable_sync_mode=False, max_retries=0,
        )

    if plan["mode"] == "speech":
        raw = provider_audio_bytes(result, plan["timeout_seconds"])
        if not raw:
            raise RuntimeError(f"{provider.title()} returned no readable audio output: {provider_plain_value(result)}")
        return raw
    return provider_asr_result(result, plan["timeout_seconds"])


def openai_sdk_method_kwargs(method, standard_values, provider_extras):
    accepted = set(inspect.signature(method).parameters)
    kwargs = {key: value for key, value in standard_values.items() if key in accepted and value is not None}
    extras = {key: value for key, value in provider_extras.items() if key not in kwargs and value is not None}
    if extras and "extra_body" in accepted:
        kwargs["extra_body"] = extras
    return kwargs



def detect_audio_media_type(data: bytes) -> str:
    if data.startswith(b"fLaC"):
        return "audio/flac"
    if data.startswith(b"OggS"):
        return "audio/ogg"
    if data.startswith(b"RIFF") and data[8:12] == b"WAVE":
        return "audio/wav"
    if data.startswith(b"ID3") or data[:2] in (b"\xff\xfb", b"\xff\xf3", b"\xff\xf2"):
        return "audio/mpeg"
    return "application/octet-stream"


def format_asr_response(result, response_format, mode):
    result = result if isinstance(result, dict) else {"text": str(result or "")}
    text = str(result.get("text") or "")
    response_format = str(response_format or "json").lower()
    if response_format == "text":
        return Response(content=text, media_type="text/plain; charset=utf-8")
    if response_format in ("json", "verbose_json"):
        payload = dict(result) if response_format == "verbose_json" else {"text": text}
        if response_format == "verbose_json":
            payload.setdefault("task", "translate" if mode == "translation" else "transcribe")
        return JSONResponse(payload)
    raise ValueError(
        f"Audio response_format '{response_format}' is not normalized yet. "
        "Use json, verbose_json, or text."
    )



