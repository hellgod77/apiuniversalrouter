# =============================================================================
# PLAN BUILDER: COMMON STRUCTURE, URI-SILO PROVIDER
# Revision: v15.36-audio-controls
# =============================================================================
def imb_auto_needs_metadata(geometry):
    """Return whether an edit's source and target geometry materially differ."""
    source_width = geometry.get("source_width")
    source_height = geometry.get("source_height")
    target_width = geometry.get("width")
    target_height = geometry.get("height")
    if not source_width or not source_height:
        # Text-to-image has no source geometry for IMB to describe.
        return False

    if target_width and target_height:
        if int(source_width) != int(target_width) or int(source_height) != int(target_height):
            return True

    source_ratio = float(source_width) / max(1.0, float(source_height))
    target_ratio = ratio_float_from_string(geometry.get("aspect_ratio"))
    if target_ratio and abs(source_ratio - target_ratio) > 0.01:
        return True

    source_mp = geometry.get("source_megapixels")
    target_mp = geometry.get("output_megapixels")
    if source_mp and target_mp and abs(float(source_mp) - float(target_mp)) > 0.01:
        return True
    return False


def build_plan(provider_slug, mode, headers, json_data, form_data, files_data, query_controls=None, request=None):
    provider_slug = provider_slug.lower().strip()
    query_controls = dict(query_controls or {})
    prompt = payload_value("prompt", json_data, form_data, "")
    model = payload_value("model", json_data, form_data) or payload_value("modelId", json_data, form_data)
    explicit_image_key = payload_value("image_key", json_data, form_data, None)
    if mode == "edit" and query_controls.get("image_key"):
        explicit_image_key = query_controls["image_key"]
        logger.info("QUERY EDIT IMAGE KEY OVERRIDE provider=%s image_key=%s", provider_slug, explicit_image_key)
    elif mode != "edit" and query_controls.get("image_key"):
        logger.info("QUERY IMAGE KEY IGNORED provider=%s mode=%s image_key=%s reason=edit_endpoint_only", provider_slug, mode, query_controls["image_key"])
    image_key_forced = bool(explicit_image_key) or model_has_image_key_prefix(model)
    model, image_key = parse_model_and_image_key(provider_slug, model, explicit_image_key)
    token = extract_token(provider_slug, headers, json_data, form_data)
    if not token:
        raise ValueError(f"No API token provided for {provider_slug}; token must come from client payload or Authorization header.")

    images = collect_images(image_key, json_data, form_data, files_data, request=request)
    if mode != "edit" and images:
        raise ValueError(
            "Source image data was sent to /images/generations. Use /images/edits for requests with attached images; "
            "the proxy stopped before provider submission to prevent an ungrounded paid generation."
        )
    if mode == "edit" and not images:
        raise ValueError(
            "Image edit request contains no readable source image. The proxy stopped before provider submission."
        )
    extraction_fields = tank_dashboard.operational_settings()["values"].get(
        "prompt_extraction_variables", '["aspect_ratio"]'
    )
    clean_prompt, math_extra, prompt_param_payload, pure_param_payload = parse_prompt_overrides(
        prompt, extraction_variables=extraction_fields,
        extraction_rules=tank_dashboard.operational_settings()["values"].get("prompt_extraction_rules","[]")
    )
    pure_mode = bool(pure_param_payload)
    route_instruction = getattr(getattr(request,"state",None),"tank_routing_instruction","")
    if route_instruction and not pure_mode:
        clean_prompt = route_instruction + "\n\n" + clean_prompt
    skill_controls = collect_skill_params(json_data, form_data)
    skill_provider_param_payload = dict(skill_controls.get("provider_params") or {})
    skill_aspect = skill_controls.get("aspect_ratio")
    skill_imb_mode = skill_controls.get("imb_mode")
    if skill_provider_param_payload or skill_aspect or skill_imb_mode:
        logger.info(
            "SKILL PARAMS RECEIVED provider=%s version=%s keys=%s aspect_ratio=%s imb_mode=%s",
            provider_slug,
            skill_controls.get("version") or "",
            list(skill_provider_param_payload.keys()),
            skill_aspect or "",
            skill_imb_mode or "",
        )
    # An explicit prompt payload is a caller override.  Promote its geometry
    # into the core math state before client/image inference so it cannot be
    # replaced later by the edit image's native aspect.
    prompt_payload_aspect = None
    for aspect_key in ("aspect_ratio", "aspect", "ar"):
        candidate = prompt_param_payload.get(aspect_key)
        if candidate and ratio_pair(candidate):
            prompt_payload_aspect = str(candidate).strip()
            math_extra["aspect_ratio"] = prompt_payload_aspect
            break
    # A skill overlay is an explicit routing hint, but it remains below an
    # aspect command or natural-language geometry already found in the prompt.
    # This lets a model skill carry odd provider geometry without changing the
    # user's original prompt text.
    if (
        skill_aspect
        and not math_extra.get("aspect_ratio")
        and not math_extra.get("aspect_image_ref")
        and not pure_mode
    ):
        math_extra["aspect_ratio"] = skill_aspect
        math_extra["_aspect_ratio_inferred_from_skill"] = True
        math_extra["_aspect_ratio_prompt_source"] = "skill"
        logger.info(
            "SKILL ASPECT CONTROL provider=%s aspect_ratio=%s",
            provider_slug,
            skill_aspect,
        )
    if skill_imb_mode == "off":
        math_extra["_disable_metadata_block"] = True
        logger.info("SKILL IMB CONTROL provider=%s disable=true", provider_slug)
    if pure_mode:
        math_extra["_disable_provider_geometry"] = True
    if query_controls.get("disable_provider_geometry"):
        math_extra["_disable_provider_geometry"] = True
    math_extra["_hard_edge_lock"] = bool(query_controls.get("hard_edge_lock", True))
    provider_size_set = dict(query_controls.get("provider_size_set") or {})
    client_provider_size_set = {}
    prompt_explicit_aspect = bool(
        math_extra.get("aspect_ratio")
        or math_extra.get("aspect_image_ref")
        or prompt_payload_aspect
    )
    if math_extra.get("aspect_image_ref") and not math_extra.get("aspect_ratio"):
        ref_index = int(math_extra["aspect_image_ref"]) - 1
        if 0 <= ref_index < len(images):
            ref_w, ref_h = image_dims([images[ref_index]])
            if ref_w and ref_h:
                math_extra["aspect_ratio"] = target_aspect_code_from_source(ref_w, ref_h)
                logger.info(
                    "ASPECT IMAGE REF provider=%s @image%s %sx%s -> %s",
                    provider_slug,
                    ref_index + 1,
                    ref_w,
                    ref_h,
                    math_extra["aspect_ratio"],
                )
        math_extra.pop("aspect_image_ref", None)
    client_geometry_controls = collect_client_geometry_controls(json_data, form_data)
    for key, value in client_geometry_controls.items():
        if key == "aspect_ratio" and mode == "edit" and images and not prompt_explicit_aspect:
            logger.info(
                "CLIENT ASPECT IGNORED FOR EDIT provider=%s client_aspect=%s reason=source_image_pil_aspect_is_default_without_prompt_ar",
                provider_slug,
                value,
            )
            continue
        math_extra.setdefault(key, value)
    if client_geometry_controls:
        logger.info(
            "CLIENT GEOMETRY CONTROLS provider=%s controls=%s effective_math_extra=%s",
            provider_slug,
            client_geometry_controls,
            math_extra,
        )
    # LOCKED CORE CONTRACT: for edits, the first attached image determines the
    # fallback orientation. An explicit prompt --ar or natural geometry wording
    # is a caller override and must survive the image fallback.
    if images and not prompt_explicit_aspect and not pure_mode:
        inferred_w, inferred_h = image_dims(images)
        if inferred_w and inferred_h:
            inferred_aspect = target_aspect_code_from_source(inferred_w, inferred_h)
            replaced_aspect = math_extra.get("aspect_ratio")
            math_extra["aspect_ratio"] = inferred_aspect
            math_extra["_aspect_ratio_inferred_from_image"] = True
            if replaced_aspect and replaced_aspect != inferred_aspect:
                logger.warning(
                    "CORE ASPECT LOCK replaced non-prompt aspect provider=%s mode=%s old=%s locked=%s source=%sx%s",
                    provider_slug,
                    mode,
                    replaced_aspect,
                    inferred_aspect,
                    inferred_w,
                    inferred_h,
                )
            logger.info(
                "PIL inferred default aspect provider=%s mode=%s source=%sx%s -> %s",
                provider_slug,
                mode,
                inferred_w,
                inferred_h,
                inferred_aspect,
            )
    from image_exif import exif_options
    requested_exif = exif_options(prompt_param_payload.pop("_proxy_exif", None))
    saved_exif = exif_options(query_controls.get("output_exif"))
    declared_exif = exif_options(payload_value("output_exif",json_data,form_data))
    proxy_exif = {**saved_exif,**declared_exif,**requested_exif}
    if query_controls.get("disable_output_exif"):
        proxy_exif = {}
    if isinstance(proxy_exif, dict):
        logger.info("PROXY EXIF METADATA provider=%s keys=%s", provider_slug, list(proxy_exif.keys()))
    else:
        proxy_exif = {}

    width_key, width_raw = mode_geometry_payload_value(mode, "width", json_data, form_data)
    height_key, height_raw = mode_geometry_payload_value(mode, "height", json_data, form_data)
    size_key, size_raw = mode_geometry_payload_value(mode, "size", json_data, form_data)
    resolution_key, resolution_raw = mode_geometry_payload_value(mode, "resolution", json_data, form_data)

    # OpenWebUI merges its Additional Parameters into JSON generations. A
    # symbolic size such as "2K" is a provider enum, not WidthxHeight. Treat it
    # like ?sizeset=size:2K so core aspect math still receives a 2048-square
    # pixel budget while the provider receives the exact enum value.
    for provider_field, raw_value in (("size", size_raw), ("resolution", resolution_raw)):
        if raw_value is None or str(raw_value).strip().lower() in ("", "auto"):
            continue
        parsed_width, parsed_height = parse_resolution_value(raw_value)
        if parsed_width and parsed_height:
            continue
        try:
            candidate_size_set = {
                "key": provider_field,
                "value": parse_typed_query_value(raw_value),
                "edge": size_tier_edge(raw_value),
            }
        except (TypeError, ValueError):
            continue
        client_provider_size_set = candidate_size_set
        provider_size_set = candidate_size_set
        query_controls["provider_size_set"] = dict(candidate_size_set)
        logger.info(
            "CLIENT SYMBOLIC SIZESET provider=%s mode=%s field=%s value=%r internal_budget=%sx%s",
            provider_slug,
            mode,
            provider_field,
            candidate_size_set["value"],
            candidate_size_set["edge"],
            candidate_size_set["edge"],
        )
        break

    width = normalize_dim(width_raw)
    height = normalize_dim(height_raw)
    client_size_value = size_raw or resolution_raw
    provider_resolution_tier = None
    for resolution_candidate in (
        pure_param_payload.get("resolution"),
        prompt_param_payload.get("resolution"),
        resolution_raw,
    ):
        if resolution_candidate is None:
            continue
        candidate_w, candidate_h = parse_resolution_value(resolution_candidate)
        if not candidate_w or not candidate_h:
            provider_resolution_tier = str(resolution_candidate).strip()
            break
    client_size_delimiter = parse_resolution_delimiter(client_size_value)
    if client_size_delimiter:
        math_extra["size_delimiter"] = client_size_delimiter
    logger.debug(
        "CLIENT SIZE INPUT provider=%s mode=%s selected_width=%s:%r selected_height=%s:%r selected_size=%s:%r selected_resolution=%s:%r generic_width=%r generic_height=%r generic_size=%r generic_resolution=%r",
        provider_slug,
        mode,
        width_key,
        width_raw,
        height_key,
        height_raw,
        size_key,
        size_raw,
        resolution_key,
        resolution_raw,
        payload_value("width", json_data, form_data),
        payload_value("height", json_data, form_data),
        payload_value("size", json_data, form_data),
        payload_value("resolution", json_data, form_data),
    )
    if width is None or height is None:
        sw, sh = parse_resolution_value(client_size_value)
        width = width or sw
        height = height or sh
    if width and height and not provider_size_set and not math_extra.get("aspect_ratio") and not images:
        math_extra.setdefault("resolution", f"{width}x{height}")
    if provider_size_set:
        tier_edge = int(provider_size_set["edge"])
        width = tier_edge
        height = tier_edge
        math_extra["_provider_size_set"] = dict(provider_size_set)
        logger.info(
            "QUERY SIZESET provider=%s field=%s value=%r internal_budget=%sx%s automatic_dimension_fields=disabled",
            provider_slug,
            provider_size_set["key"],
            provider_size_set["value"],
            tier_edge,
            tier_edge,
        )
    # Geometry is derived from explicit client/request dimensions and the
    # selected aspect. Source dimensions remain descriptive metadata only.
    client_size_complete = width is not None and height is not None
    missing_client_size_no_geometry = False
    disable_provider_geometry = bool(math_extra.get("_disable_provider_geometry"))
    if disable_provider_geometry:
        missing_client_size_no_geometry = True
        math_extra.pop("mp_override", None)
        logger.info(
            "PROVIDER GEOMETRY DISABLED provider=%s mode=%s reason=%s",
            provider_slug,
            mode,
            "pure_prompt_payload" if pure_mode else "explicit_geometry_disable",
        )
    if width is None or height is None:
        source_w, source_h = image_dims(images)
        if (
            mode == "edit"
            and images
            and source_w
            and source_h
            and math_extra.get("mp_override")
            and not math_extra.get("aspect_ratio")
        ):
            math_extra["aspect_ratio"] = target_aspect_code_from_source(source_w, source_h)
            math_extra["_aspect_ratio_inferred_from_image"] = True
            math_extra["_aspect_ratio_prompt_source"] = "source_image"
            logger.info(
                "EDIT MP CONTROL USING SOURCE ASPECT provider=%s source=%sx%s aspect_ratio=%s mp=%s",
                provider_slug,
                source_w,
                source_h,
                math_extra["aspect_ratio"],
                math_extra["mp_override"],
            )
        if disable_provider_geometry:
            pass
        elif (
            mode == "edit"
            and images
            and source_w
            and source_h
            and math_extra.get("aspect_ratio")
            and not math_extra.get("mp_override")
            and not math_extra.get("resolution")
        ):
            # An edit with no requested output dimensions must keep the first
            # input's orientation. Do not invent a canvas size: send only the
            # inferred aspect ratio and let the provider choose its native
            # dimensions. Previously this fell through to native provider
            # defaults, which commonly meant a square canvas.
            missing_client_size_no_geometry = True
            logger.info(
                "EDIT SOURCE-ASPECT ONLY provider=%s source=%sx%s aspect_ratio=%s reason=no_client_geometry",
                provider_slug,
                source_w,
                source_h,
                math_extra["aspect_ratio"],
            )
        elif not client_size_complete and not math_extra.get("mp_override") and not math_extra.get("resolution"):
            missing_client_size_no_geometry = True
            logger.info(
                "CLIENT SIZE MISSING provider=%s mode=%s image_count=%s: native geometry enabled; no size/width/height/aspect_ratio will be sent.",
                provider_slug,
                mode,
                len(images),
            )
        elif width is None and height is None and math_extra.get("mp_override") and math_extra.get("aspect_ratio"):
            pass
        else:
            raise ValueError("Client must provide width and height/size, or use --mp with --ar/aspect so geometry can be calculated.")

    logger.debug(
        "CLIENT SIZE RESOLVED provider=%s mode=%s width=%s height=%s pure_mode=%s image_key=%s image_count=%s math_extra=%s",
        provider_slug,
        mode,
        width,
        height,
        pure_mode,
        image_key,
        len(images),
        math_extra,
    )

    client_param_payload = collect_route_params(json_data, form_data)
    client_param_payload.pop("output_exif",None)
    direct_response_format = payload_value("response_format", json_data, form_data)
    if direct_response_format is not None:
        client_param_payload["response_format"] = direct_response_format
    client_model_default_params = {
        key: value
        for key, value in client_param_payload.items()
        if key not in LOCAL_CONTROL_KEYS and key not in OUTPUT_COUNT_KEYS
    }
    local_controls = collect_local_controls(json_data, form_data)
    param_payload = {}
    prompt_direct_param_payload = dict(prompt_param_payload)
    if pure_mode:
        prompt_direct_param_payload = {}
        param_payload.update(pure_param_payload)
        logger.info("PURE PROVIDER PARAM PAYLOAD provider=%s keys=%s", provider_slug, list(pure_param_payload.keys()))
        if skill_provider_param_payload:
            logger.info(
                "SKILL PROVIDER PARAMS IGNORED BY PURE -{{}} provider=%s keys=%s",
                provider_slug,
                list(skill_provider_param_payload.keys()),
            )
    else:
        for key in GEOMETRY_PARAM_KEYS:
            client_param_payload.pop(key, None)
            prompt_param_payload.pop(key, None)
        param_payload.update(client_param_payload)
        if skill_provider_param_payload:
            param_payload.update(skill_provider_param_payload)
            logger.info(
                "SKILL PROVIDER PARAM PAYLOAD provider=%s keys=%s",
                provider_slug,
                list(skill_provider_param_payload.keys()),
            )
    if pure_mode and prompt_param_payload:
        logger.info(
            "PROMPT --{} PARAMS IGNORED BY PURE -{{}} provider=%s keys=%s",
            provider_slug,
            list(prompt_param_payload.keys()),
        )
    elif prompt_direct_param_payload:
        logger.info("PROMPT --{} DIRECT PARAMS provider=%s keys=%s", provider_slug, list(prompt_direct_param_payload.keys()))

    geometry_calculation_enabled = not missing_client_size_no_geometry
    if geometry_calculation_enabled:
        geometry = calculate_geometry(width, height, math_extra, images, mode)
    else:
        source_w, source_h = image_dims(images)
        source_ar = math_extra.get("aspect_ratio")
        if not source_ar and source_w and source_h:
            source_ar = target_aspect_code_from_source(source_w, source_h)
        geometry = {
            "width": None,
            "height": None,
            "size": None,
            "aspect_ratio": source_ar,
            "source_width": source_w,
            "source_height": source_h,
            "source_megapixels": round((float(source_w) * float(source_h)) / 1000000.0, 4) if source_w and source_h else None,
            "output_megapixels": None,
        }
    source_filenames = getattr(request.state, "tank_source_filenames", {}) if request else {}
    geometry["source_references"] = image_reference_records(images, geometry, source_filenames)
    # Blank client size remains provider-native for generations. For edits,
    # however, preserve the first source's orientation with an aspect-only
    # provider hint; never synthesize pixel dimensions from source metadata.
    provider_dimensions_enabled = bool(geometry_calculation_enabled and not provider_size_set)
    provider_geometry_enabled = bool(
        geometry_calculation_enabled
        or (prompt_explicit_aspect and geometry.get("aspect_ratio") and not disable_provider_geometry)
        or (
            mode == "edit"
            and images
            and geometry.get("aspect_ratio")
            and not disable_provider_geometry
        )
    )
    geometry_payload = (
        {
            "size": geometry["size"],
            "height": geometry["height"],
            "width": geometry["width"],
            "aspect_ratio": geometry["aspect_ratio"],
        }
        if geometry_calculation_enabled
        else {}
    )
    logger.info(
        "GEOMETRY HANDOFF provider=%s mode=%s client=%sx%s source=%sx%s target_ratio=%s answer=%s",
        provider_slug,
        mode,
        width,
        height,
        geometry.get("source_width") or "",
        geometry.get("source_height") or "",
        geometry["aspect_ratio"],
        geometry_payload,
    )
    logger.info(
        "PROVIDER WAIT BUDGET provider=%s retries=%s timeout_seconds=%s",
        provider_slug,
        get_retry_limit(local_controls, "provider_retries", DEFAULT_PROVIDER_RETRIES),
        get_retry_limit(local_controls, "provider_timeout", DEFAULT_PROVIDER_TIMEOUT_SECONDS),
    )
    try:
        imb_settings = tank_dashboard.operational_settings()["values"]
        imb_ui_enabled = bool(imb_settings.get("image_metadata_block_enabled", True))
    except Exception:
        imb_settings = {}
        imb_ui_enabled = True
        logger.warning("IMB setting lookup failed; keeping the documented default enabled.")
    from image_output_profiles import profile_exif, select_profile
    output_profile = None
    if not pure_mode and mode in ("edit","create","generation"):
        output_profile = select_profile(imb_settings,query_controls.get("image_output_profile"))
        if not query_controls.get("disable_output_exif"):
            proxy_exif = {**profile_exif(output_profile),**proxy_exif}
    suppress_metadata_block = bool(
        math_extra.get("_disable_metadata_block")
        or query_controls.get("disable_metadata_block")
        or getattr(getattr(request, "state", None), "tank_model_imb_disabled", False)
        or not imb_ui_enabled
    )
    imb_mode = "off" if suppress_metadata_block else "on"
    # The factual block is for image edits only. It never adds reconstruction
    # instructions and is not sent on text-to-image generations.
    imb_requested = bool(
        mode == "edit"
        and images
        and geometry_calculation_enabled
        and geometry.get("width")
        and geometry.get("height")
        and not suppress_metadata_block
    )
    logger.info(
        "PROMPT IMB MODE mode=%s enabled=%s ui_enabled=%s uri_disabled=%s source=%sx%s target=%sx%s",
        imb_mode,
        imb_requested,
        imb_ui_enabled,
        bool(query_controls.get("disable_metadata_block")),
        geometry.get("source_width") or "",
        geometry.get("source_height") or "",
        geometry.get("width") or "",
        geometry.get("height") or "",
    )
    geometry_guide = (
        internal_instruction(
            geometry,
            mode,
            images,
            user_prompt=clean_prompt,
            instructions=math_extra.get("_imb_client_instructions", ""),
            internal_instructions="",
        )
        if provider_geometry_enabled and imb_requested
        else ""
    )
    if mode == "edit" and images and provider_dimensions_enabled and imb_requested and not geometry_guide:
        raise ValueError(
            "Image edit stopped before provider submission: the proxy could not read the attached "
            "image dimensions, so required source/target JSON metadata could not be built."
        )
    clean_prompt = (clean_prompt or "").strip()
    if geometry_guide:
        clean_prompt = f"{clean_prompt}\n\n\n{geometry_guide}".strip()
        logger.info("IMAGE SOURCE/TARGET METADATA\n%s", geometry_guide)
    logger.info(
        "PROMPT GEOMETRY INJECTION provider=%s mode=%s version=%s geometry_chars=%s final_prompt_chars=%s marker=%s",
        provider_slug,
        mode,
        VERSION,
        len(geometry_guide or ""),
        len(clean_prompt or ""),
        "image_geometry" if geometry_guide else "none",
    )

    raw_override = payload_value("provider_payload",json_data,form_data)
    if raw_override is not None:
        if not suppress_metadata_block:
            raise ValueError("provider_payload requires IMB to be disabled for this model or system-wide.")
        if isinstance(raw_override,str):
            raw_override = json.loads(raw_override)
        if not isinstance(raw_override,dict):
            raise ValueError("provider_payload must contain a JSON object.")
        param_payload.pop("provider_payload",None)
    image_payload = {"prompt": clean_prompt}
    provider_input_mode = str(query_controls.get("provider_input_mode") or "auto").strip().lower()
    provider_output_mode = str(query_controls.get("provider_output_mode") or "auto").strip().lower()
    image_ack_mode = str(query_controls.get("image_ack_mode") or (
        "strict" if provider_slug in ("replicate", "wavespeed") and mode == "edit" else "required"
    )).strip().lower()
    image_variants = build_provider_image_variants(
        provider_slug, image_key, images, headers, input_mode=provider_input_mode
    )
    if images:
        first_variant = next((variant for variant in image_variants if variant.get("value")), None)
        if first_variant:
            image_payload[first_variant["key"]] = first_variant["value"]

    return {
        "provider": provider_slug,
        "mode": mode,
        "model": model,
        "token": token,
        "query_controls": query_controls,
        "image_key": image_key,
        "image_key_forced": image_key_forced,
        "image_payload": image_payload,
        "provider_payload": raw_override,
        "geometry_guide": geometry_guide,
        "imb_requested": imb_requested,
        "imb_mode": imb_mode,
        "image_output_profile": output_profile,
        "imb_output_fit": imb_settings.get("imb_output_fit","off") if imb_requested else "off",
        "imb_upscale_endpoint": imb_settings.get("imb_upscale_endpoint",""),
        "metadata_block_enabled": bool(geometry_guide),
        "source_image_count": len(images),
        "image_variants": image_variants,
        "provider_input_mode": provider_input_mode,
        "provider_output_mode": provider_output_mode,
        "image_ack_mode": image_ack_mode,
        "param_payload": param_payload,
        "direct_param_payload": dict(param_payload),
        "skill_params": dict(skill_controls),
        "skill_provider_param_payload": dict(skill_provider_param_payload),
        "query_direct_param_payload": {
            **dict(query_controls.get("provider_params") or {}),
            **(
                {provider_size_set["key"]: provider_size_set["value"]}
                if provider_size_set else {}
            ),
        },
        "client_model_default_params": (
            client_model_default_params if mode in ("create", "generation") else {}
        ),
        "client_provider_size_set": (
            dict(client_provider_size_set) if mode in ("create", "generation") else {}
        ),
        "prompt_direct_param_payload": prompt_direct_param_payload,
        "pure_mode": pure_mode,
        "geometry": geometry,
        "geometry_payload": geometry_payload,
        "math_extra": dict(math_extra),
        "provider_geometry_enabled": provider_geometry_enabled,
        "explicit_pixel_budget": bool(width_raw or height_raw or size_raw or resolution_raw or math_extra.get("mp_override") or math_extra.get("resolution")),
        "provider_dimensions_enabled": provider_dimensions_enabled,
        "provider_resolution_tier": provider_resolution_tier,
        "proxy_exif": proxy_exif,
        "provider_retries": get_retry_limit(local_controls, "provider_retries", DEFAULT_PROVIDER_RETRIES),
        "timeout_seconds": get_retry_limit(local_controls, "provider_timeout", DEFAULT_PROVIDER_TIMEOUT_SECONDS),
        "return_policy": build_return_policy(json_data, form_data, param_payload, headers, query_controls=query_controls),
        "return_b64_format_order": format_order_from_value(
            query_controls.get("return_b64_format") or query_controls.get("return_format"),
            RETURN_FORMAT_ORDER,
        ),
        "return_b64_format_explicit": bool(
            query_controls.get("return_b64_format") or query_controls.get("return_format")
        ),
        "return_url_format_order": format_order_from_value(
            query_controls.get("return_url_format") or query_controls.get("return_format"),
            RETURN_FORMAT_ORDER,
        ),
        "return_url_format_explicit": bool(
            query_controls.get("return_url_format") or query_controls.get("return_format")
        ),
        "return_quality": query_controls.get("return_quality", RETURN_IMAGE_QUALITY),
        "return_passthrough": bool(query_controls.get(
            "return_passthrough",
            str(query_controls.get("client_return_mode") or query_controls.get("response_delivery") or "").lower()
            in ("provider", "passthrough")
            or (
                not any(query_controls.get(k) for k in ("return_format", "return_b64_format", "return_url_format"))
                and not RETURN_FORMAT_NORMALIZER_ENABLED
            ),
        )),
    }


def provider_token_fingerprint(plan):
    token = str(plan.get("token") or "").strip()
    if not token:
        return None
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def image_model_family(model):
    value = str(model or "").strip().lower().rstrip("/")
    for suffix in (
        "/image-to-image", "/text-to-image", "/images/edits",
        "/images/generations", "/edits", "/edit", "/generations", "/generation",
    ):
        if value.endswith(suffix):
            return value[:-len(suffix)].rstrip("/")
    return value


def inflight_edit_key(plan):
    """Identify overlapping edits without retaining API keys or source images."""
    if plan.get("mode") != "edit" or not plan.get("source_image_count"):
        return None

    source_items = []
    for variant in plan.get("image_variants") or []:
        if variant.get("items"):
            source_items = list(variant["items"])
            break
    if not source_items:
        return None

    source_hashes = []
    for item in source_items:
        if isinstance(item, memoryview):
            item = item.tobytes()
        if isinstance(item, (bytes, bytearray)):
            raw = bytes(item)
        else:
            raw = str(item).encode("utf-8", errors="replace")
        source_hashes.append(hashlib.sha256(raw).hexdigest())

    identity = {
        # Every inbound request is an independent paid generation. Content
        # equality is not idempotency; only the same server request id can share
        # in-flight/recent state.
        "request_id": str(plan.get("request_id") or ""),
        "provider": str(plan.get("provider") or "").lower(),
        "mode": "edit",
        "model": str(plan.get("model") or ""),
        "token": provider_token_fingerprint(plan),
        "sources": source_hashes,
        # A source-only key incorrectly treated every edit of the same image as
        # the same request. Include the prompt and non-image output controls so
        # a new instruction or target is never served the prior edit result.
        "prompt": hashlib.sha256(
            str((plan.get("image_payload") or {}).get("prompt") or "").encode("utf-8", errors="replace")
        ).hexdigest(),
        "output_controls": {
            key: (plan.get("image_payload") or {}).get(key)
            for key in (
                "size", "width", "height", "aspect_ratio", "megapixels",
                "output_megapixels", "resolution", "output_format",
            )
            if (plan.get("image_payload") or {}).get(key) is not None
        },
        "query_controls": {
            key: value
            for key, value in (plan.get("query_controls") or {}).items()
            if key not in ("allow_repeat_edit", "repeat_edit")
        },
    }
    serialized = json.dumps(identity, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(serialized.encode("utf-8")).hexdigest()


async def claim_inflight_edit(plan, request_id):
    key = inflight_edit_key(plan)
    if not key:
        return None, None, True
    async with IMAGE_INFLIGHT_LOCK:
        now = time.time()
        for expired_key in [
            recent_key
            for recent_key, value in RECENT_EDIT_REQUEST_RESULTS.items()
            if float(value.get("expires_at") or 0) <= now
        ]:
            RECENT_EDIT_REQUEST_RESULTS.pop(expired_key, None)

        existing = IMAGE_INFLIGHT_REQUESTS.get(key)
        if existing:
            return key, existing, False
        if not (plan.get("query_controls") or {}).get("allow_repeat_edit"):
            recent = RECENT_EDIT_REQUEST_RESULTS.get(key)
            if recent:
                result = dict(recent)
                result["recent_edit_guard"] = True
                return key, result, False
        entry = {
            "future": asyncio.get_running_loop().create_future(),
            "owner_request_id": request_id,
            "started_at": time.time(),
            "provider": str(plan.get("provider") or "").lower(),
            "model": str(plan.get("model") or ""),
            "model_family": image_model_family(plan.get("model")),
            "token_fingerprint": provider_token_fingerprint(plan),
            "client_fingerprint": str(plan.get("client_fingerprint") or ""),
        }
        IMAGE_INFLIGHT_REQUESTS[key] = entry
        return key, entry, True


async def release_inflight_edit(key, entry):
    if not key or not entry:
        return
    async with IMAGE_INFLIGHT_LOCK:
        outcome = None
        future = entry.get("future")
        if future is not None and future.done() and not future.cancelled():
            try:
                candidate = future.result()
                if isinstance(candidate, dict):
                    outcome = dict(candidate)
            except Exception as exc:
                outcome = {"ok": False, "error": str(exc)}

        now = time.time()
        if EDIT_REPEAT_GUARD_SECONDS:
            for expired_key in [
                recent_key
                for recent_key, value in RECENT_EDIT_REQUEST_RESULTS.items()
                if float(value.get("expires_at") or 0) <= now
            ]:
                RECENT_EDIT_REQUEST_RESULTS.pop(expired_key, None)
            RECENT_EDIT_REQUEST_RESULTS[key] = {
                "owner_request_id": entry.get("owner_request_id"),
                "provider": entry.get("provider"),
                "model": entry.get("model"),
                "state": "recently_succeeded" if outcome and outcome.get("ok") else "recently_failed",
                "outcome": outcome or {
                    "ok": False,
                    "error": "original request ended before producing a provider result",
                },
                "expires_at": now + EDIT_REPEAT_GUARD_SECONDS,
            }

        if IMAGE_INFLIGHT_REQUESTS.get(key) is entry:
            IMAGE_INFLIGHT_REQUESTS.pop(key, None)
