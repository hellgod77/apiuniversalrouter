# =============================================================================
# PROMPT OVERRIDES AND GOD MODE PARAMS
# =============================================================================
from provider_json import parse_provider_object
def dash_brace_trigger_len(text, index):
    if text.startswith("--{", index):
        return 2
    return 0


def dash_double_brace_trigger_len(text, index):
    if text.startswith("--{{", index):
        return 2
    return 0


def find_matching_brace(text, open_index):
    depth = 0
    quote = None
    escaped = False
    for pos in range(open_index, len(text)):
        ch = text[pos]
        if quote:
            if escaped:
                escaped = False
            elif ch == "\\":
                escaped = True
            elif ch == quote:
                quote = None
            continue
        if ch in ("'", '"', "\u201c", "\u2018"):
            quote = {"\u201c": "\u201d", "\u2018": "\u2019"}.get(ch, ch)
        elif ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                return pos
    return -1


def split_top_level(text, separators=",;"):
    parts = []
    start = 0
    depth = 0
    quote = None
    escaped = False
    for pos, ch in enumerate(text):
        if quote:
            if escaped:
                escaped = False
            elif ch == "\\":
                escaped = True
            elif ch == quote:
                quote = None
            continue
        if ch in ("'", '"'):
            quote = ch
        elif ch in "{[(":
            depth += 1
        elif ch in "}])" and depth > 0:
            depth -= 1
        elif ch in separators and depth == 0:
            parts.append(text[start:pos].strip())
            start = pos + 1
    parts.append(text[start:].strip())
    return [part for part in parts if part]


def find_top_level_assignment(text):
    depth = 0
    quote = None
    escaped = False
    for pos, ch in enumerate(text):
        if quote:
            if escaped:
                escaped = False
            elif ch == "\\":
                escaped = True
            elif ch == quote:
                quote = None
            continue
        if ch in ("'", '"'):
            quote = ch
        elif ch in "{[(":
            depth += 1
        elif ch in "}])" and depth > 0:
            depth -= 1
        elif ch in ("=", ":") and depth == 0:
            return pos
    return -1


def parse_loose_scalar(value):
    text = str(value).strip()
    if len(text) >= 2 and text[0] == text[-1] and text[0] in ("'", '"'):
        return text[1:-1]
    lowered = text.lower()
    if lowered in ("true", "yes", "on"):
        return True
    if lowered in ("false", "no", "off"):
        return False
    if lowered in ("none", "null"):
        return None
    parsed = safe_json(text)
    if parsed is not None:
        return parsed
    try:
        return int(text)
    except Exception:
        pass
    try:
        return float(text)
    except Exception:
        return text


def parse_loose_prompt_params(content):
    params = {}
    content = str(content or "").strip()
    if not content:
        return params
    lowered = content.lower()
    if re.fullmatch(r"[a-zA-Z_][a-zA-Z0-9_]*", content):
        params[lowered] = True
        return params
    for part in split_top_level(content):
        assign_pos = find_top_level_assignment(part)
        if assign_pos >= 0:
            key = part[:assign_pos].strip().strip("'\"")
            value = part[assign_pos + 1:].strip()
        else:
            m = re.match(r"^([a-zA-Z_][a-zA-Z0-9_]*)\s+(.+)$", part)
            if not m:
                params[part.strip().lower()] = True
                continue
            key, value = m.group(1), m.group(2)
        if key:
            params[key] = parse_loose_scalar(value)
    return params


def parse_prompt_param_content(content):
    text = str(content or "").strip()
    if not text:
        return {}
    if text.startswith("{") and text.endswith("}"):
        try:
            obj = json.loads(text)
            return obj if isinstance(obj, dict) else {}
        except Exception:
            pass
    try:
        obj = json.loads("{" + text + "}")
        return obj if isinstance(obj, dict) else {}
    except Exception:
        return parse_loose_prompt_params(text)


def parse_prompt_json_params(prompt: str) -> Tuple[str, Dict[str, Any], Dict[str, Any]]:
    text = str(prompt or "")
    cleaned = []
    params = {}
    pure_params = {}
    i = 0
    while i < len(text):
        pure_trigger_len = dash_double_brace_trigger_len(text, i)
        if pure_trigger_len:
            open_index = i + pure_trigger_len
            close_index = find_matching_brace(text, open_index)
            if close_index == -1 or text[open_index:open_index + 2] != "{{" or text[close_index - 1:close_index + 1] != "}}":
                raise ValueError("Malformed --{{...}} pure provider payload: braces are not balanced.")
            content = text[open_index + 2:close_index - 1]
            try:
                parsed_params = parse_provider_object("{" + content + "}")
            except json.JSONDecodeError as exc:
                raise ValueError(
                    f"Malformed --{{{{...}}}} pure provider JSON at character {exc.pos}: {exc.msg}"
                ) from exc
            if not isinstance(parsed_params, dict) or not parsed_params:
                raise ValueError("--{{...}} pure provider payload must contain a non-empty JSON object.")
            pure_params.update(parsed_params)
            logger.info("Prompt --{{}} pure params extracted keys=%s", list(parsed_params.keys()))
            i = close_index + 1
            continue

        trigger_len = dash_brace_trigger_len(text, i)
        if trigger_len:
            open_index = i + trigger_len
            close_index = find_matching_brace(text, open_index)
            if close_index == -1:
                raise ValueError("Malformed --{...} provider payload: braces are not balanced.")
            block_text = text[open_index:close_index + 1]
            try:
                parsed_params = parse_provider_object(block_text)
            except json.JSONDecodeError as exc:
                raise ValueError(
                    f"Malformed --{{...}} provider JSON at character {exc.pos}: {exc.msg}"
                ) from exc
            if not isinstance(parsed_params, dict) or not parsed_params:
                raise ValueError("--{...} provider payload must contain a non-empty JSON object.")
            params.update(parsed_params)
            logger.info("Prompt --{} params extracted keys=%s", list(parsed_params.keys()))
            i = close_index + 1
            continue
        cleaned.append(text[i])
        i += 1
    if params and pure_params:
        raise ValueError("Use only one provider payload block: --{...} and --{{...}} cannot be combined.")
    return "".join(cleaned), params, pure_params


def strip_legacy_image_metadata(prompt_text):
    text = str(prompt_text or "")
    original = text
    text = re.sub(r"<imgdata\b[^>]*>.*?</imgdata>", " ", text, flags=re.I | re.S)
    text = re.sub(r"```(?:image_metadata|imgdata)\s*.*?```", " ", text, flags=re.I | re.S)
    text = re.sub(
        r"#\s*IMAGE_GEOMETRY_VALUES\b.*?(?=\n\s*\n|Photorealistic|Cinematic|[A-Z][a-z]{3,}\s)",
        " ",
        text,
        flags=re.I | re.S,
    )
    if text != original:
        logger.info("LEGACY IMAGE METADATA STRIPPED from incoming prompt before plain source/target metadata append.")

    # A client skill may have appended a stale factual IMB block before the
    # request reached the proxy. That block can describe a prior attachment
    # order or old dimensions, so retaining it beside the proxy's authoritative
    # block creates contradictory source tags. Strip only the structured form
    # that contains both factual sections; a creative mention of "IMB" alone is
    # preserved. The proxy rebuilds one current block later from the real bytes.
    imb_marker = re.compile(
        r"(?<!\w)(?:```(?:markdown|text)?\s*)?#\s*IMB\b",
        flags=re.I,
    )
    while True:
        marker = imb_marker.search(text)
        if not marker:
            break
        candidate = text[marker.start():]
        if not (
            re.search(r"##\s*Uploaded\s+Images\b", candidate, flags=re.I)
            and re.search(r"##\s*Target\b", candidate, flags=re.I)
        ):
            break
        text = (text[:marker.start()] + " ").strip()
        logger.info("STALE IMB METADATA STRIPPED from incoming prompt before authoritative proxy block append.")
    # Remove a client-copied stale JSON envelope so the proxy can rebuild
    # measurements and attachment order from the current uploaded bytes.
    text = re.sub(
        r"#\s*IMB\b\s*```json\s*\{.*?\"imb_version\"\s*:\s*1.*?```",
        " ",
        text,
        flags=re.I | re.S,
    )
    # Older clients may still send the prior XML form.
    text = re.sub(r"<imb\b[^>]*>.*?</imb\s*>", " ", text, flags=re.I | re.S)
    return text


def extract_client_imb_instructions(prompt_text):
    """Read only the client skill's instructions field from a supplied IMB JSON block."""
    text = str(prompt_text or "")
    pattern = re.compile(
        r"(?m)^\s*#\s*IMB\s*\n\s*```json\s*(\{.*?\})\s*```",
        flags=re.I | re.S,
    )
    result = ""
    for match in pattern.finditer(text):
        try:
            metadata = json.loads(match.group(1))
        except (TypeError, ValueError, json.JSONDecodeError):
            continue
        if not isinstance(metadata, dict) or metadata.get("imb_version") != 1:
            continue
        candidate = metadata.get("instructions")
        if isinstance(candidate, str):
            result = candidate.strip()[:6000]
    return result


def normalize_explicit_prompt_control_dashes(prompt):
    text = str(prompt or "")
    for hidden in ("\u200b", "\u200c", "\u200d", "\ufeff"):
        text = text.replace(hidden, "")
    control_name = r"(?:ar|aspect|aspect_ratio|mp|megapixels|res|resolution|size|match|upscale|scale|standard|exif)"
    dash_character = r"(?:-|[\u2013\u2014\u2212])"
    # Chat clients and speech-to-text layers commonly insert whitespace
    # between the two dashes, or between the dashes and the JSON object. The
    # canonical parser below intentionally accepts only ``--{...}``; normalize
    # these transport variations before it scans for balanced braces.
    text = re.sub(
        rf"(?<!\w){dash_character}\s+{dash_character}\s*(?=(?:{control_name}\b|\{{))",
        "--",
        text,
        flags=re.I,
    )
    text = re.sub(
        r"(?<!\w)--\s+(?=\{\{|\{)",
        "--",
        text,
    )
    text = re.sub(
        rf"(?<!\w)--\s+(?={control_name}\b)",
        "--",
        text,
        flags=re.I,
    )
    text = re.sub(
        rf"(?<!\w)\\-\s*\\-(?=\s*(?:{control_name}\b|\{{))",
        "--",
        text,
        flags=re.I,
    )
    text = re.sub(
        rf"(?<!\w)(?:[\u2013\u2014\u2212]){{1,2}}(?=\s*(?:{control_name}\b|\{{))",
        "--",
        text,
        flags=re.I,
    )
    return text


def infer_natural_prompt_aspect(prompt):
    """Return a geometry ratio requested in ordinary language, if present.

    This is deliberately a semantic hint, not a prompt rewrite.  The original
    words remain in the provider prompt so the geometry control cannot shorten
    or discard creative detail.  Explicit ``--ar`` is parsed separately and
    always wins over this fallback.
    """
    text = str(prompt or "")
    if not text:
        return None, None

    requested=re.search(r"\b(?:aspect(?:[ -]ratio)?|ratio)\s*(?:is|of|to|=|:)?\s*(\d{1,3})\s*[:xX/]\s*(\d{1,3})\b",text,re.I)
    if requested and int(requested.group(1))>0 and int(requested.group(2))>0:return requested.group(1)+':'+requested.group(2),'natural_ratio'
    requested=re.search(r"\b(?:make|render|create|generate|output|set|change|switch|turn)\b(?:\s+\w+){0,5}\s+(vertical|portrait|horizontal|landscape|square)\b",text,re.I)
    if requested:return {'vertical':'9:16','portrait':'9:16','horizontal':'16:9','landscape':'16:9','square':'1:1'}[requested.group(1).lower()],'requested_orientation'

    ratio_token = r"(\d{1,3})\s*(?::|[xX]|\bby\b)\s*(\d{1,3})"
    descriptor_ratio_patterns = (
        (r"\b(?:widescreen|wide[ -]?screen)\b", "16:9", "widescreen"),
        (r"\b(?:landscape|horizontal)\b", "16:9", "landscape"),
        (r"\b(?:vertical|portrait)\b", "9:16", "portrait"),
        (r"\bsquare\b", "1:1", "square"),
    )

    # A numeric ratio is a geometry control when it is adjacent to a geometry
    # descriptor. This covers both ``Widescreen 16:9`` and ``16:9 landscape``
    # without treating arbitrary prose such as a date as an aspect command.
    for descriptor_pattern, _default_ratio, descriptor in descriptor_ratio_patterns:
        before = re.search(
            rf"{descriptor_pattern}[^.!?\n]{{0,36}}?\b{ratio_token}\b",
            text,
            flags=re.I,
        )
        if before:
            return f"{int(before.group(1))}:{int(before.group(2))}", "natural_ratio"
        after = re.search(
            rf"\b{ratio_token}\b[^.!?\n]{{0,36}}?{descriptor_pattern}",
            text,
            flags=re.I,
        )
        if after:
            return f"{int(after.group(1))}:{int(after.group(2))}", "natural_ratio"

    # Named geometry words are useful on their own. Keep the more ambiguous
    # ``landscape``/``horizontal`` forms tied to an orientation noun so a
    # sentence like "landscape photography" does not unexpectedly change the
    # output canvas; ``widescreen`` and ``square`` are unambiguous.
    named_patterns = (
        (r"\b(?:widescreen|wide[ -]?screen)\b", "16:9", "widescreen"),
        (r"\b(?:landscape|horizontal)\s+(?:orientation|frame|format|canvas|image|output|composition)\b", "16:9", "landscape"),
        (r"\b(?:vertical|portrait)\s+(?:orientation|frame|format|canvas|image|output|composition)\b", "9:16", "portrait"),
        (r"\bsquare\s+(?:orientation|frame|format|canvas|image|output|composition)\b", "1:1", "square"),
    )
    for pattern, ratio, descriptor in named_patterns:
        if re.search(pattern, text, flags=re.I):
            return ratio, descriptor
    return None, None


def parse_prompt_overrides(prompt, extraction_variables=None, extraction_rules=None):
    original_prompt = str(prompt or "")
    if extraction_variables is None:
        extraction_fields = {"aspect_ratio", "megapixels", "resolution", "match", "imb", "metadata", "exif"}
    else:
        try:
            parsed_fields = json.loads(extraction_variables) if isinstance(extraction_variables, str) else extraction_variables
            extraction_fields = {str(item).strip().lower() for item in parsed_fields if str(item).strip()}
        except (TypeError, ValueError):
            extraction_fields = {"aspect_ratio"}
    normalized_prompt = normalize_explicit_prompt_control_dashes(original_prompt)
    if normalized_prompt != original_prompt:
        logger.info("PROMPT CONTROL DASH NORMALIZED before explicit -- command parsing.")
    p, param_overrides, pure_overrides = parse_prompt_json_params(normalized_prompt)
    client_imb_instructions = extract_client_imb_instructions(p)
    p = strip_legacy_image_metadata(p)
    math_extra = {
        "_imb_mode": "auto",
        "_imb_client_instructions": client_imb_instructions,
    }
    if extraction_rules:
        from prompt_rules import extract_rules
        p,rule_params,matches=extract_rules(p,extraction_rules)
        if rule_params.get('aspect_ratio'):
            math_extra['aspect_ratio']=rule_params.pop('aspect_ratio')
            math_extra['_aspect_ratio_prompt_source']='custom_rule'
        # Explicit --{...} provider fields take priority over reusable rules.
        param_overrides={**rule_params,**param_overrides}
        if matches:math_extra['_extraction_matches']=matches
    command_prefix = r"(?<!\w)--"
    exif_match = re.search(command_prefix + r"exif\s*(\{.*?\})", p, flags=re.I | re.S)
    if exif_match:
        exif_block = exif_match.group(1)
        exif_payload = parse_prompt_param_content(exif_block)
        if len(exif_payload) == 1 and next(iter(exif_payload)).strip().startswith("{"):
            exif_payload = parse_prompt_param_content(exif_block[1:-1])
        if exif_payload:
            param_overrides["_proxy_exif"] = exif_payload
            logger.info("Prompt --exif proxy metadata extracted keys=%s", list(exif_payload.keys()))
        p = (p[:exif_match.start()] + " " + p[exif_match.end():]).strip()

    for removed_control in ("upscale", "scale", "standard"):
        param_overrides.pop(removed_control, None)

    p = re.sub(command_prefix + r"(?:upscale|scale|standard)\b", "", p, flags=re.I)

    # IMB is a proxy setting, enabled by default for edits. Caller/skill input
    # may only disable it; it cannot re-enable a block disabled by the UI.
    imb_control = re.search(
        command_prefix + r"(?:imb|image-metadata)\b(?:\s*(?:=|\s)\s*(auto|on|off|true|false|1|0))?",
        p,
        flags=re.I,
    ) if "imb" in extraction_fields else None
    if imb_control:
        value = str(imb_control.group(1) or "off").lower()
        mode = "off" if value in {"off", "false", "0"} else "auto"
        math_extra["_imb_mode"] = mode
        math_extra["_imb_mode_explicit"] = True
        math_extra["_imb_requested"] = False
        if mode == "off":
            math_extra["_disable_metadata_block"] = True
        logger.info("PROMPT IMB CONTROL mode=%s", mode)
        p = (p[:imb_control.start()] + " " + p[imb_control.end():]).strip()

    imb_language = re.search(
        r"\b(?:follow|use|apply)\s+(?:the\s+)?(?:imb(?:\s+data)?|image\s+metadata(?:\s+block)?)(?:\s+data)?\b",
        p,
        flags=re.I,
    )
    if imb_language:
        logger.info("PROMPT IMB LANGUAGE CONTROL noted; proxy setting remains authoritative")
        p = (p[:imb_language.start()] + " " + p[imb_language.end():]).strip()

    # `--tag` is an explicit per-request escape hatch for the proxy-generated
    # IMB markdown only. It does not disable geometry, aspect handling, or
    # provider payload construction.
    tag_disable = re.search(
        command_prefix + r"(?:no-tag|tag|metadata)\s*(?:=\s*|\s+)?(?:off|false|0|disable|disabled)?\b",
        p,
        flags=re.I,
    ) if "metadata" in extraction_fields else None
    if tag_disable:
        math_extra["_disable_metadata_block"] = True
        math_extra["_imb_mode"] = "off"
        math_extra["_imb_mode_explicit"] = True
        math_extra["_imb_requested"] = False
        logger.info("PROMPT TAG CONTROL disabled proxy IMB metadata block only")
        p = (p[:tag_disable.start()] + " " + p[tag_disable.end():]).strip()

    if "match" in extraction_fields and re.search(command_prefix + r"match\b", p, flags=re.I):
        math_extra["_disable_provider_geometry"] = True
        math_extra["_match_input"] = True
        p = re.sub(command_prefix + r"match\b", "", p, flags=re.I)

    m_ref = re.search(command_prefix + r"(?:ar|aspect|aspect_ratio)\s*=?\s*@image([1-9]|10)\b", p, flags=re.I) if "aspect_ratio" in extraction_fields else None
    if m_ref:
        math_extra["aspect_image_ref"] = int(m_ref.group(1))
        logger.info("PROMPT ASPECT CONTROL source=explicit_command image_ref=@image%s", m_ref.group(1))
        p = re.sub(command_prefix + r"(?:ar|aspect|aspect_ratio)\s*=?\s*@image(?:[1-9]|10)\b", "", p, flags=re.I)

    m = re.search(command_prefix + r"(?:ar|aspect|aspect_ratio)\s*=?\s*(\d+\s*[:xX/]\s*\d+)", p, flags=re.I) if "aspect_ratio" in extraction_fields else None
    if m:
        math_extra["aspect_ratio"] = re.sub(r"\s*[:xX/]\s*",":",m.group(1))
        logger.info("PROMPT ASPECT CONTROL source=explicit_command aspect_ratio=%s", m.group(1))
        p = re.sub(command_prefix + r"(?:ar|aspect|aspect_ratio)\s*=?\s*\d+\s*[:xX/]\s*\d+\s*[.,;]?", "", p, flags=re.I)

    # Natural-language geometry is a first-class prompt override. It is
    # intentionally kept in ``p`` so the full user prompt reaches the model;
    # this only promotes the requested ratio into the locked geometry math.
    if "aspect_ratio" in extraction_fields and not math_extra.get("aspect_ratio") and not math_extra.get("aspect_image_ref"):
        natural_aspect, natural_source = infer_natural_prompt_aspect(p)
        if natural_aspect and ratio_pair(natural_aspect):
            math_extra["aspect_ratio"] = natural_aspect
            math_extra["_aspect_ratio_inferred_from_prompt"] = True
            math_extra["_aspect_ratio_prompt_source"] = natural_source
            logger.info(
                "PROMPT NATURAL ASPECT CONTROL source=%s aspect_ratio=%s",
                natural_source,
                natural_aspect,
            )

    # Mentions such as "leave --ar and --mp unchanged" are prose, not a bad request.
    if "aspect_ratio" in extraction_fields and re.search(command_prefix+r"(?:ar|aspect|aspect_ratio)\b",p,re.I):
        logger.warning("Unconsumed aspect token left as prose; valid aspect or source geometry remains authoritative.")

    m = re.search(command_prefix + r"(?:mp|megapixels)\s*=?\s*([\w.\-]+)", p, flags=re.I) if "megapixels" in extraction_fields else None
    if m:
        math_extra["mp_override"] = m.group(1)
        try:
            if float(math_extra["mp_override"]) == 0:
                math_extra["_disable_provider_geometry"] = True
        except Exception:
            pass
        p = re.sub(command_prefix + r"(?:mp|megapixels)\s*=?\s*[\w.\-]+", "", p, flags=re.I)

    m = re.search(command_prefix + r"(?:res|resolution|size)\s*=?\s*(\d+\s*[xX*]\s*\d+)", p, flags=re.I) if "resolution" in extraction_fields else None
    if m:
        math_extra["resolution"] = m.group(1)
        delimiter = parse_resolution_delimiter(m.group(1))
        if delimiter:
            math_extra["size_delimiter"] = delimiter
        p = re.sub(command_prefix + r"(?:res|resolution|size)\s*=?\s*\d+\s*[xX*]\s*\d+", "", p, flags=re.I)

    return re.sub(r"\s+", " ", p).strip(), math_extra, param_overrides, pure_overrides
