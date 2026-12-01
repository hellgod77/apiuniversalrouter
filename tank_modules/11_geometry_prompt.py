# =============================================================================
# MATH AND PROMPT INJECTION
# =============================================================================
import json

# ### TANK GEOMETRY MATH START v10.4 ###
def calculate_geometry(width, height, math_extra, image_items, mode):
    rw, rh = parse_resolution_value(math_extra.get("resolution"))
    explicit_resolution = bool(rw and rh)
    size_delimiter = math_extra.get("size_delimiter") or "*"
    if rw and rh:
        width, height = rw, rh

    source_w, source_h = image_dims(image_items)
    if math_extra.get("_native_source_size") and source_w and source_h:
        final_w = max(1, int(round(float(source_w))))
        final_h = max(1, int(round(float(source_h))))
        ratio_string = ratio_string_from_dims(final_w, final_h)
        return {
            "width": int(final_w),
            "height": int(final_h),
            "size": format_geometry_size(final_w, final_h, size_delimiter),
            "aspect_ratio": ratio_string,
            "source_width": source_w,
            "source_height": source_h,
            "source_megapixels": round((float(source_w) * float(source_h)) / 1000000.0, 4),
            "output_megapixels": round((float(final_w) * float(final_h)) / 1000000.0, 4),
        }

    has_source_image = bool(source_w and source_h)
    can_use_mp_area_only = bool(
        math_extra.get("mp_override")
        and math_extra.get("aspect_ratio")
        and width is None
        and height is None
    )
    if (width is None or height is None) and not can_use_mp_area_only:
        raise ValueError("Client must provide width and height or size; no hardcoded default is allowed.")

    ratio_string = ratio_string_from_dims(width, height) if width is not None and height is not None else "1:1"
    ratio_value = (float(width) / max(1.0, float(height))) if width is not None and height is not None else 1.0
    exact_ratio_pair = False
    if has_source_image:
        ratio_string = target_aspect_code_from_source(source_w, source_h)
        ratio_value = ratio_float_from_string(ratio_string) or 1.0
        exact_ratio_pair = True
        if not math_extra.get("aspect_ratio"):
            logger.info(
                "Tank Math classified source image for target aspect only: source=%sx%s target_aspect=%s client_cap=%sx%s",
                source_w,
                source_h,
                ratio_string,
                width,
                height,
            )
    if math_extra.get("aspect_ratio"):
        source_classified_ratio = ratio_string
        ratio_string = math_extra["aspect_ratio"]
        pair = ratio_pair(ratio_string)
        if pair:
            ratio_value = float(pair[0]) / max(1.0, float(pair[1]))
            exact_ratio_pair = True
            if math_extra.get("_aspect_ratio_inferred_from_image"):
                logger.info(
                    "Tank Math using PIL-classified aspect: source=%sx%s target_aspect=%s client_cap=%sx%s",
                    source_w or "", source_h or "", ratio_string, width, height,
                )
            else:
                logger.info(
                    "Tank Math using explicit aspect override: source=%sx%s source_classified_aspect=%s override_target_aspect=%s client_cap=%sx%s",
                    source_w or "",
                    source_h or "",
                    source_classified_ratio if has_source_image else "",
                    ratio_string,
                    width,
                    height,
                )

    client_area = (float(width) * float(height)) if width is not None and height is not None else None
    area = client_area
    if math_extra.get("mp_override"):
        requested_area = mp_override_pixel_budget(math_extra["mp_override"])
        requested_edge = float(size_tier_edge(math_extra["mp_override"]))
        logger.info(
            "Tank Math --mp tier override rewrites client budget: mp=%s budget_pixels=%s equivalent_square=%sx%s",
            math_extra["mp_override"],
            int(requested_area),
            int(requested_edge),
            int(requested_edge),
        )
        width = requested_edge
        height = requested_edge
        client_area = requested_area
        area = requested_area
    if area is None:
        raise ValueError("New generations without client size require both --mp and --ar so geometry can be calculated without hardcoded defaults.")

    if explicit_resolution and not math_extra.get("aspect_ratio"):
        final_w = max(1, int(round(float(width))))
        final_h = max(1, int(round(float(height))))
        ratio_string = ratio_string_from_dims(final_w, final_h)
    elif has_source_image or math_extra.get("aspect_ratio"):
        if client_area is not None and not explicit_resolution:
            if math_extra.get("_provider_size_set") and not math_extra.get("mp_override"):
                # Provider size tiers are explicit long-edge caps (e.g. 2K),
                # not square pixel-area budgets.
                final_w, final_h = fit_exact_ratio_to_limits(
                    area,
                    ratio_string,
                    long_edge_limit=max(float(width), float(height)),
                    max_width=float(width),
                    max_height=float(height),
                )
            else:
                final_w, final_h = fit_ratio_to_client_max(
                    area,
                    ratio_string,
                    ratio_value,
                    width,
                    height,
                    exact_ratio_pair,
                    hard_edge_lock=(
                        bool(math_extra.get("_hard_edge_lock", True))
                        and not math_extra.get("mp_override")
                    ),
                )
        elif exact_ratio_pair:
            final_w, final_h = fit_ratio_to_area(area, ratio_string)
        else:
            final_w, final_h = fit_float_ratio_to_area(area, ratio_value)
            ratio_string = ratio_string_from_dims(final_w, final_h)
    else:
        ratio_string = "1:1"
        final_w, final_h = fit_ratio_to_area(area, ratio_string)

    return {
        "width": int(final_w),
        "height": int(final_h),
        "size": format_geometry_size(final_w, final_h, size_delimiter),
        "aspect_ratio": ratio_string,
        "source_width": source_w,
        "source_height": source_h,
        "source_megapixels": round((float(source_w) * float(source_h)) / 1000000.0, 4) if source_w and source_h else None,
        "output_megapixels": round((float(final_w) * float(final_h)) / 1000000.0, 4),
    }


# ### TANK GEOMETRY MATH END v10.4 ###


# ### TANK PROMPT IMAGE REFERENCE START v10.4 ###
IMAGE_WORD_ALIASES = {
    1: "one",
    2: "two",
    3: "three",
    4: "four",
    5: "five",
    6: "six",
    7: "seven",
    8: "eight",
    9: "nine",
    10: "ten",
}


def image_aliases(index):
    word = IMAGE_WORD_ALIASES.get(index, str(index))
    return [f"@image{index}", f"image {index}", f"image{index}", f"image {word}"]


def prompt_referenced_image_indexes(prompt, max_index=10):
    text = str(prompt or "").lower()
    indexes = set()
    for index in range(1, max_index + 1):
        aliases = [alias.lower() for alias in image_aliases(index)]
        for alias in aliases:
            if alias.startswith("@"):
                pattern = re.escape(alias) + r"\b"
            else:
                pattern = r"\b" + re.escape(alias) + r"\b"
            if re.search(pattern, text):
                indexes.add(index)
                break
    return indexes


def image_reference_records(image_items, target_geometry, filenames=None):
    records = []
    for index, item in enumerate((image_items or [])[:10], start=1):
        raw = image_item_to_bytes(item) or b""
        extension = proxy_image_extension(raw)
        supplied = (filenames or {}).get(hashlib.sha256(raw).digest(), "")
        supplied = supplied.replace(chr(92), "/").rsplit("/", 1)[-1].strip()
        filename = supplied[:255] or (f"image-{index}.{extension}" if extension != "bin" else f"image-{index}")
        img_w, img_h = image_dims([item])
        if not img_w or not img_h:
            records.append({
                "index": index,
                "tag": f"@image{index}",
                "aliases": image_aliases(index),
                "filename": filename,
                "role": "primary_source" if index == 1 else "reference_source",
            })
            continue
        img_ar = nearest_standard_aspect_ratio(img_w, img_h) or ratio_string_from_dims(img_w, img_h)
        img_mp = round((float(img_w) * float(img_h)) / 1000000.0, 4)
        records.append({
            "index": index,
            "tag": f"@image{index}",
            "aliases": image_aliases(index),
            "filename": filename,
            "role": "primary_source" if index == 1 else "reference_source",
            "source_size": f"{img_w}x{img_h}",
            "source_aspect_ratio": img_ar,
            "source_megapixels": img_mp,
        })
    return records


def build_image_metadata_block(
    geometry,
    source_ar,
    target_ar,
    source_mp,
    output_mp,
    image_items=None,
    user_prompt="",
    instructions="",
    internal_instructions="",
):
    records = geometry.get("source_references") or image_reference_records(image_items, geometry)
    uploaded = []
    for record in records:
        image = {
            "index": record["index"],
            "tag": record["tag"],
            "filename": record["filename"],
        }
        for key in ("source_size", "source_aspect_ratio", "source_megapixels"):
            if record.get(key) is not None:
                image[key] = record[key]
        uploaded.append(image)

    metadata = {
        "imb_version": 1,
        "uploaded_images": uploaded,
        "instructions": str(instructions or "").strip()[:6000],
        "internal_instructions": str(internal_instructions or "").strip()[:6000],
    }
    target = {}
    if geometry.get("width") and geometry.get("height"):
        target["size"] = f"{geometry['width']}x{geometry['height']}"
    if target_ar:
        target["aspect_ratio"] = target_ar
    if output_mp is not None:
        target["megapixels"] = output_mp
    if target:
        metadata["target"] = target
    return "# IMB\n\n```json\n" + json.dumps(metadata, ensure_ascii=False, indent=2) + "\n```"


def build_payload_block(
    geometry,
    source_ar,
    target_ar,
    source_mp,
    output_mp,
    image_items=None,
    user_prompt="",
    instructions="",
    internal_instructions="",
):
    return build_image_metadata_block(
        geometry,
        source_ar,
        target_ar,
        source_mp,
        output_mp,
        image_items=image_items,
        user_prompt=user_prompt,
        instructions=instructions,
        internal_instructions=internal_instructions,
    )


def internal_instruction(
    geometry,
    mode,
    image_items=None,
    user_prompt="",
    instructions="",
    internal_instructions="",
):
    if not geometry.get("source_width") or not geometry.get("source_height"):
        return ""
    source_ar = nearest_standard_aspect_ratio(geometry["source_width"], geometry["source_height"]) or ratio_string_from_dims(
        geometry["source_width"],
        geometry["source_height"],
    )
    target_ar = geometry["aspect_ratio"]
    source_mp = geometry.get("source_megapixels")
    output_mp = geometry.get("output_megapixels")
    payload_block = build_payload_block(
        geometry,
        source_ar,
        target_ar,
        source_mp,
        output_mp,
        image_items=image_items,
        user_prompt=user_prompt,
        instructions=instructions,
        internal_instructions=internal_instructions,
    )
    return payload_block


# ### TANK PROMPT IMAGE REFERENCE END v10.4 ###


