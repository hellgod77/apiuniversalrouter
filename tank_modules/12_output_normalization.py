# =============================================================================
# OUTPUT NORMALIZATION
# =============================================================================
# ### TANK OUTPUT NORMALIZER START v10.6 ###
def normalize_output_for_openai(output, policy, provider_slug, request: Optional[Request] = None, plan: Optional[Dict[str, Any]] = None):
    fetch_retries = max(1, int(os.environ.get("TANK_URL_TO_B64_RETRIES", "3")))
    retry_sleep = float(os.environ.get("TANK_URL_TO_B64_RETRY_SLEEP", "0.35"))
    fetch_timeout = max(30, int(os.environ.get("TANK_URL_TO_B64_TIMEOUT_SECONDS", "180")))
    slug = re.sub(r"[^a-zA-Z0-9_-]", "", str(provider_slug or "").lower()) or "generic"
    include_url = bool((policy or {}).get("include_url"))
    include_b64 = bool((policy or {}).get("include_b64", True))
    primary_channel = str((policy or {}).get("primary") or "b64_json").strip().lower()
    if primary_channel not in ("url", "b64_json"):
        primary_channel = "b64_json"
    fit_mode = (plan or {}).get("imb_output_fit","off")
    output_profile = (plan or {}).get("image_output_profile")
    output_fit = not output_profile and fit_mode in {"pillow","endpoint"}
    passthrough = bool((plan or {}).get("return_passthrough")) and not (output_fit or output_profile)
    return_quality = (plan or {}).get("return_quality", RETURN_IMAGE_QUALITY)
    try:
        return_quality = max(1, min(100, int(return_quality)))
    except Exception:
        return_quality = RETURN_IMAGE_QUALITY
    b64_format_order = (plan or {}).get("return_b64_format_order") or RETURN_FORMAT_ORDER
    url_format_order = (plan or {}).get("return_url_format_order") or RETURN_FORMAT_ORDER
    vision_safe_b64_default = not (plan or {}).get("return_b64_format_explicit") and not passthrough
    image_url_re = re.compile(r"https?://[^\s'\"<>\\]+", re.I)

    fetched_urls = {}
    if plan is not None:
        plan["_provider_originals"] = []
        plan["client_media"] = []

    def remember_original(raw, source="provider"):
        if plan is not None and raw:
            plan["_provider_originals"].append((source, raw))

    base64_keys = (
        "b64_json", "base64", "b64", "image_base64", "image_b64",
        "base64_json", "data_base64", "content_base64",
    )
    url_keys = (
        "url", "uri", "href", "image_url", "output_url", "download_url",
        "file_url", "media_url", "src",
    )
    nested_keys = (
        "data", "output", "outputs", "result", "results", "images", "image",
        "files", "file", "artifacts", "predictions",
    )

    def public_base_url() -> str:
        if request is None:
            return ""
        return public_base_url_from_headers(request=request)

    def fetch_url_bytes(url):
        cleaned_url = str(url or "").strip().strip("\"' }]\r\n\t")
        if not cleaned_url.startswith(("http://", "https://")):
            return None
        retained = load_retained_proxy_media(cleaned_url)
        if retained:
            fetched_urls[cleaned_url] = retained
            logger.debug(
                "Resolved Tank output URL from retained media store provider=%s bytes=%s",
                provider_slug,
                len(retained),
            )
            return retained
        canonical_url = canonical_public_proxy_media_url(cleaned_url, request=request)
        if canonical_url:
            cleaned_url = canonical_url
        if cleaned_url in fetched_urls:
            return fetched_urls[cleaned_url]
        last_error = None
        for attempt in range(1, fetch_retries + 1):
            try:
                with requests.get(
                    cleaned_url,
                    timeout=(10, fetch_timeout),
                    headers={"User-Agent": f"TankProxy/{VERSION}"},
                    stream=True,
                ) as resp:
                    resp.raise_for_status()
                    raw = b"".join(chunk for chunk in resp.iter_content(256 * 1024) if chunk)
                if raw:
                    logger.debug(
                        "Fetched provider output URL bytes provider=%s bytes=%s content_type=%s url_host=%s",
                        provider_slug,
                        len(raw),
                        resp.headers.get("content-type", ""),
                        re.sub(r"^(https?://[^/]+).*$", r"\1", cleaned_url),
                    )
                    fetched_urls[cleaned_url] = raw
                    return raw
            except Exception as exc:
                last_error = exc
                if attempt < fetch_retries:
                    time.sleep(retry_sleep)
        logger.warning("Failed URL output fetch after %s attempts url=%s error=%s", fetch_retries, cleaned_url, last_error)
        return None

    def decode_b64_text(value) -> Optional[bytes]:
        text = str(value or "").strip()
        if not text:
            return None
        if text.startswith("data:") and "," in text:
            text = text.split(",", 1)[1]
        text = re.sub(r"\s+", "", text)
        if text.startswith(("http://", "https://")):
            return None
        if len(text) < 32:
            return None
        if not re.fullmatch(r"[A-Za-z0-9+/=_-]+", text):
            return None
        try:
            raw = base64.b64decode(text, validate=False)
            if raw and len(raw) >= 16:
                return raw
        except Exception:
            return None
        return None

    model_name = (plan or {}).get("model")
    proxy_exif = (plan or {}).get("proxy_exif") or {}
    metadata_context = output_metadata_context(provider_slug, model_name, proxy_exif)
    requested_exif = bool(proxy_exif) and MLIMG_METADATA_ENABLED

    def with_exif(data):
        if not data or not requested_exif:
            return data,[]
        try:
            from image_exif import embed_output_exif
            return embed_output_exif(data,proxy_exif)
        except (ValueError,OSError,TypeError) as exc:
            logger.warning("EXIF write failed request_id=%s error=%s",(plan or {}).get("request_id"),type(exc).__name__)
            return data,[]

    def persist_bytes_to_memory(raw: bytes, extension=None, mime=None) -> str:
        return persist_proxy_image_bytes(
            raw,
            slug,
            headers=(request.headers if request is not None else None),
            request=request,
            extension=extension,
            mime=mime,
            model_name=model_name,
        )

    def object_url(value) -> Optional[str]:
        if isinstance(value, dict):
            for key in url_keys:
                if isinstance(value.get(key), str):
                    return value[key]
        for attr in url_keys:
            try:
                attr_value = getattr(value, attr, None)
                if callable(attr_value):
                    attr_value = attr_value()
                if attr_value:
                    return str(attr_value)
            except Exception:
                pass
        try:
            text = str(value).strip()
            if text.startswith(("http://", "https://")):
                return text
            match = image_url_re.search(text)
            if match:
                return match.group(0)
        except Exception:
            pass
        return None

    def object_base64_bytes(value) -> Optional[bytes]:
        for attr in base64_keys:
            try:
                if hasattr(value, attr):
                    decoded = decode_b64_text(getattr(value, attr))
                    if decoded:
                        return decoded
            except Exception:
                continue
        return None

    def original_base64_text(value) -> Optional[str]:
        candidates = []
        if isinstance(value, dict):
            candidates.extend(value.get(key) for key in base64_keys if value.get(key) is not None)
        else:
            for key in base64_keys:
                try:
                    candidate = getattr(value, key, None)
                    if candidate is not None:
                        candidates.append(candidate)
                except Exception:
                    pass
            if isinstance(value, str):
                candidates.append(value)
        for candidate in candidates:
            text = str(candidate or "").strip()
            if text.startswith("data:") and "," in text:
                text = text.split(",", 1)[1]
            text = re.sub(r"\s+", "", text)
            if len(text) >= 32 and re.fullmatch(r"[A-Za-z0-9+/=_-]+", text):
                return text
        return None

    def object_nested_value(value):
        for attr in nested_keys:
            try:
                if hasattr(value, attr):
                    attr_value = getattr(value, attr)
                    if attr_value is not None:
                        return attr_value
            except Exception:
                continue
        return None

    def dict_first_bytes(value: Dict[str, Any]) -> Optional[bytes]:
        for key in base64_keys:
            if value.get(key) is not None:
                decoded = decode_b64_text(value.get(key))
                if decoded:
                    return decoded
        for key in url_keys:
            if value.get(key) is not None:
                raw = fetch_url_bytes(value.get(key))
                if raw:
                    return raw
        for key in nested_keys:
            if key in value:
                raw = output_bytes(value.get(key))
                if raw:
                    return raw
        for item in value.values():
            raw = output_bytes(item)
            if raw:
                return raw
        return None

    def output_bytes(value) -> Optional[bytes]:
        if value is None:
            return None
        if isinstance(value, (bytes, bytearray)):
            return bytes(value)
        if isinstance(value, dict):
            return dict_first_bytes(value)
        if isinstance(value, (list, tuple)):
            for item in value:
                raw = output_bytes(item)
                if raw:
                    return raw
            return None
        if isinstance(value, str):
            text = value.strip()
            if not text:
                return None
            if text.startswith("data:"):
                return decode_b64_text(text)
            if text.startswith(("http://", "https://")):
                return fetch_url_bytes(text)
            if text.startswith("{") or text.startswith("["):
                try:
                    raw = output_bytes(json.loads(text))
                    if raw:
                        return raw
                except Exception:
                    pass
            decoded = decode_b64_text(text)
            if decoded:
                return decoded
            match = image_url_re.search(text)
            if match:
                return fetch_url_bytes(match.group(0))
            return None
        try:
            if hasattr(value, "read"):
                read_value = value.read()
                if read_value:
                    return read_value if isinstance(read_value, bytes) else bytes(read_value)
        except Exception:
            pass
        decoded_object = object_base64_bytes(value)
        if decoded_object:
            return decoded_object
        nested = object_nested_value(value)
        if nested is not None:
            raw = output_bytes(nested)
            if raw:
                return raw
        url = object_url(value)
        if url:
            return fetch_url_bytes(url)
        return None

    def normalize_item(value):
        if passthrough:
            item = {}
            if requested_exif:
                original = output_bytes(value)
                tagged, fields = with_exif(original)
                if fields:
                    remember_original(original)
                    fmt = proxy_image_extension(tagged)
                    mime = detect_image_mime(tagged)
                    item = {"mime_type":mime,"exif_fields":fields}
                    if include_b64:
                        item["b64_json"] = base64.b64encode(tagged).decode("ascii")
                        item["b64_mime_type"] = mime
                    if include_url:
                        item["url"] = persist_bytes_to_memory(tagged,extension=fmt,mime=mime)
                        item["url_filename"] = str(item["url"]).rsplit("/",1)[-1]
                    item["filename"] = item.get("url_filename") or f"tankimage-{(plan or {}).get('request_id') or os.urandom(8).hex()}.{fmt}"
                    if (policy or {}).get("mode") == "quad":
                        if "b64_json" in item: item["image_base64"] = item["b64_json"]
                        if "url" in item: item["image_url"] = item["url"]
                    if plan is not None:
                        plan["client_media"].append({"original":image_bytes_info(original),
                            "base64":image_bytes_info(tagged) if include_b64 else None,
                            "url":image_bytes_info(tagged) if include_url else None,
                            "exif_fields":fields})
                    return item
            source_url = object_url(value)
            source_b64 = original_base64_text(value)
            raw = None
            if include_url and source_url:
                item["url"] = source_url.strip().strip("\"' }]\r\n\t")
            if include_b64 and source_b64:
                item["b64_json"] = source_b64
            if (include_url and "url" not in item) or (include_b64 and "b64_json" not in item):
                raw = output_bytes(value)
            if include_url and "url" not in item and raw:
                raw_ext = proxy_image_extension(raw)
                item["url"] = persist_bytes_to_memory(raw, extension=raw_ext, mime=image_mime_for_format(raw_ext))
            if include_b64 and "b64_json" not in item and raw:
                item["b64_json"] = base64.b64encode(raw).decode("ascii")
            if not item:
                return None
            source_raw = raw or (decode_b64_text(source_b64) if source_b64 else None)
            if source_raw:
                source_ext = proxy_image_extension(source_raw)
                source_mime = detect_image_mime(source_raw)
                item["mime_type"] = source_mime
                info = image_bytes_info(source_raw)
                item["tank_geometry"] = {"provider_output":info, "delivered_output":info}
                target = (plan or {}).get("geometry") or {}
                if target.get("width") and target.get("height"):
                    item["tank_geometry"]["imb_target"] = {"width":target["width"],"height":target["height"]}
                item["filename"] = "tankimage-%s-%s.%s" % (
                    time.strftime("%m%d%y_%H%M%S"), os.urandom(4).hex(), source_ext
                )
                if "b64_json" in item:
                    item["b64_mime_type"] = source_mime
                    item["b64_filename"] = item["filename"]
            if ((plan or {}).get("return_policy") or {}).get("mode") == "quad":
                if "b64_json" in item: item["image_base64"] = item["b64_json"]
                if "url" in item: item["image_url"] = item["url"]
            remember_original(raw or (decode_b64_text(source_b64) if source_b64 else None))
            if plan is not None:
                info = image_bytes_info(raw or decode_b64_text(source_b64) or b"")
                plan["client_media"].append({"original":info,"channels":list(item),
                    "base64":info if "b64_json" in item else None,"url":info if "url" in item else None,
                    "prepared_at":time.time(),"passthrough":True,"client_receipt":"unknown"})
            logger.info(
                "RETURN IMAGE PASSTHROUGH provider=%s source_url=%s source_b64=%s fetched_bytes=%s",
                provider_slug,
                bool(source_url),
                bool(source_b64),
                len(raw or b""),
            )
            return item

        source_url = object_url(value)
        raw = output_bytes(value)
        if not raw:
            # A provider URL is a valid fallback result even when its bytes
            # cannot be fetched by this proxy. Do not discard a completed paid
            # result merely because local base64 conversion failed.
            if include_url and source_url:
                canonical_url = canonical_public_proxy_media_url(source_url, request=request)
                returned_url = canonical_url or source_url.strip().strip("\"' }]\r\n\t")
                logger.warning(
                    "RETURN URL FALLBACK provider=%s primary=%s reason=output_bytes_unavailable canonicalized=%s url_host=%s",
                    provider_slug,
                    primary_channel,
                    bool(canonical_url),
                    re.sub(r"^(https?://[^/]+).*$", r"\1", source_url),
                )
                return {"url": returned_url}
            logger.warning("Provider output item did not contain usable image bytes: %s", type(value).__name__)
            return None
        raw_info = image_bytes_info(raw)
        remember_original(raw)
        target_geometry = (plan or {}).get("geometry") or {}
        target_width = target_geometry.get("width")
        target_height = target_geometry.get("height")
        actual_width = raw_info.get("width")
        actual_height = raw_info.get("height")
        if target_width and target_height and actual_width and actual_height:
            target_ratio = float(target_width) / max(1.0, float(target_height))
            actual_ratio = float(actual_width) / max(1.0, float(actual_height))
            size_mismatch = int(target_width) != int(actual_width) or int(target_height) != int(actual_height)
            ratio_mismatch = abs(target_ratio - actual_ratio) > 0.01
            if size_mismatch or ratio_mismatch:
                logger.warning(
                    "PROVIDER OUTPUT GEOMETRY MISMATCH provider=%s model=%s requested=%sx%s actual=%sx%s requested_mp=%s actual_mp=%s ratio_mismatch=%s",
                    provider_slug,
                    model_name,
                    target_width,
                    target_height,
                    actual_width,
                    actual_height,
                    target_geometry.get("output_megapixels"),
                    round((float(actual_width) * float(actual_height)) / 1000000.0, 4),
                    ratio_mismatch,
                )
        provider_info = raw_info
        fit = None
        if output_profile:
            try:
                from image_output_profiles import process_image
                raw, fit = process_image(raw,(int(target_width or 0),int(target_height or 0)),output_profile)
                raw_info = image_bytes_info(raw)
                fit["preset"] = output_profile["id"]
            except (OSError,ValueError,TypeError) as exc:
                fit = {"preset":output_profile["id"],"processing":"skipped","reason":type(exc).__name__}
        if not output_profile and output_fit and target_width and target_height and actual_width and actual_height and size_mismatch:
            try:
                from PIL import ImageFilter, ImageOps
                width, height = int(target_width), int(target_height)
                if width * height > 16_000_000:
                    raise ValueError("IMB target exceeds the 16 MP local processing limit.")
                working = raw
                endpoint_applied = False
                endpoint_error = None
                if fit_mode == "endpoint" and (width > actual_width or height > actual_height):
                    try:
                        from urllib.parse import urlsplit
                        endpoint = str((plan or {}).get("imb_upscale_endpoint") or "").strip()
                        endpoint_parts = urlsplit(endpoint)
                        if (endpoint_parts.scheme not in {"http","https"} or not endpoint_parts.hostname
                                or endpoint_parts.username or endpoint_parts.password):
                            raise ValueError("A valid upscale endpoint is required.")
                        with requests.post(endpoint, files={"image":("provider-output",raw,raw_info["mime"])},
                                           data={"width":width,"height":height}, stream=True,
                                           allow_redirects=False, timeout=(4,60)) as upstream:
                            if upstream.status_code != 200 or not upstream.headers.get("content-type","").startswith("image/"):
                                raise ValueError(f"Upscale endpoint returned HTTP {upstream.status_code} or a non-image response.")
                            candidate = bytearray()
                            for chunk in upstream.iter_content(65536):
                                candidate.extend(chunk)
                                if len(candidate) > 40_000_000:
                                    raise ValueError("Upscale endpoint returned more than 40 MB.")
                        with Image.open(io.BytesIO(candidate)) as checked:
                            if checked.width * checked.height > 32_000_000:
                                raise ValueError("Upscale endpoint returned more than 32 MP.")
                            checked.verify()
                        working = candidate
                        endpoint_applied = True
                    except (requests.RequestException, OSError, ValueError) as exc:
                        endpoint_error = type(exc).__name__
                        logger.warning("IMB upscale endpoint failed request_id=%s reason=%s; using Pillow",
                                       (plan or {}).get("request_id"),endpoint_error)
                with Image.open(io.BytesIO(working)) as opened:
                    src = ImageOps.exif_transpose(opened)
                    src = src.convert("RGBA" if "A" in src.getbands() or "transparency" in src.info else "RGB")
                    scale = min(width / src.width, height / src.height)
                    fitted = ImageOps.pad(src, (width, height), method=Image.Resampling.LANCZOS,
                                          color=src.getpixel((0, 0)))
                    if scale > 1:
                        fitted = fitted.filter(ImageFilter.UnsharpMask(radius=1.25, percent=65, threshold=3))
                    buffer = io.BytesIO()
                    fitted.save(buffer, format="PNG")
                    raw = buffer.getvalue()
                raw_info = image_bytes_info(raw)
                fit = {"method":"endpoint_then_pillow" if endpoint_applied else "pillow",
                       "status":"applied", "output":raw_info}
                if endpoint_error:
                    fit["endpoint_error"] = endpoint_error
            except (OSError, ValueError) as exc:
                fit = {"method":fit_mode, "status":"skipped", "reason":str(exc)}
                logger.warning("IMB output fit skipped request_id=%s reason=%s", (plan or {}).get("request_id"), exc)
        converted_cache = {}

        def converted_for(channel, format_order):
            if output_profile and fit and fit.get("processing") == "applied" and output_profile["format"] != "inherit":
                return raw, proxy_image_extension(raw)
            cache_key = (channel, tuple(format_order or []), return_quality)
            if cache_key not in converted_cache:
                source_pixels = int(raw_info.get("width") or 0) * int(raw_info.get("height") or 0)
                preserve_lossless_source = (
                    channel == "url"
                    and RETURN_WEBP_LOSSLESS
                    and source_pixels >= 8_000_000
                    and not bool((plan or {}).get("return_url_format_explicit"))
                )
                if preserve_lossless_source:
                    # Preserve large provider bytes instead of an expensive secondary lossless transcode.
                    prepared_ext = proxy_image_extension(raw)
                    converted_cache[cache_key] = (raw, prepared_ext)
                    logger.info(
                        "RETURN IMAGE SOURCE PRESERVED provider=%s channel=url pixels=%s format=%s reason=large_lossless_source",
                        provider_slug, source_pixels, prepared_ext,
                    )
                else:
                    conversion_started = time.monotonic()
                    if channel == "b64" and vision_safe_b64_default:
                        raw_ext = proxy_image_extension(raw)
                        if raw_ext in ("png", "jpg"):
                            converted_cache[cache_key] = (raw, raw_ext)
                        else:
                            converted_cache[cache_key] = normalize_return_image_bytes(
                                raw,
                                metadata=metadata_context,
                                format_order=["png", "jpeg"],
                                quality=return_quality,
                                enabled=True,
                            )
                    else:
                        converted_cache[cache_key] = normalize_return_image_bytes(
                            raw,
                            metadata=metadata_context,
                            format_order=format_order,
                            quality=return_quality,
                            enabled=True,
                        )
                    prepared, prepared_ext = converted_cache[cache_key]
                    logger.info(
                        "RETURN IMAGE CHANNEL READY provider=%s channel=%s source_mp=%s output_bytes=%s format=%s elapsed_ms=%s",
                        provider_slug,
                        channel,
                        round((float(raw_info.get("width") or 0) * float(raw_info.get("height") or 0)) / 1000000.0, 4),
                        len(prepared),
                        prepared_ext,
                        round((time.monotonic() - conversion_started) * 1000, 2),
                    )
            return converted_cache[cache_key]

        item = {}
        channels = (
            ("b64_json", "url") if primary_channel == "b64_json"
            else ("url", "b64_json")
        )
        for channel in channels:
            if channel == "b64_json" and include_b64:
                b64_raw, b64_ext = converted_for("b64", b64_format_order)
                b64_raw, fields = with_exif(b64_raw)
                if fields:
                    item["exif_fields"] = fields
                item["b64_json"] = base64.b64encode(b64_raw).decode("utf-8")
            elif channel == "url" and include_url:
                url_raw, url_ext = converted_for("url", url_format_order)
                url_raw, fields = with_exif(url_raw)
                if fields:
                    item["exif_fields"] = fields
                persist_started = time.monotonic()
                item["url"] = persist_bytes_to_memory(
                    url_raw, extension=url_ext, mime=image_mime_for_format(url_ext)
                )
                logger.info(
                    "RETURN IMAGE PERSIST COMPLETE provider=%s bytes=%s elapsed_ms=%s",
                    provider_slug, len(url_raw), round((time.monotonic() - persist_started) * 1000, 2),
                )
        if not item:
            b64_raw, b64_ext = converted_for("b64", b64_format_order)
            item["b64_json"] = base64.b64encode(b64_raw).decode("utf-8")
        # OpenAI b64_json carries no MIME or filename. Emit explicit metadata
        # so clients save the actual encoded format rather than assuming PNG.
        delivery = (plan or {}).get("return_policy") or {}
        if include_b64:
            item["b64_mime_type"] = detect_image_mime(b64_raw)
            item["b64_filename"] = "tankimage-%s-%s.%s" % (
                time.strftime("%m%d%y_%H%M%S"), os.urandom(4).hex(), b64_ext
            )
        if include_url:
            item["url_mime_type"] = detect_image_mime(url_raw)
            item["url_filename"] = str(item.get("url") or "").split("?", 1)[0].rsplit("/", 1)[-1]
        selected_ext = url_ext if primary_channel == "url" and include_url else b64_ext
        selected_raw = url_raw if primary_channel == "url" and include_url else b64_raw
        item["filename"] = (item.get("url_filename") if primary_channel == "url" and include_url
                            else item.get("b64_filename") or "tankimage-%s-%s.%s" % (
                                time.strftime("%m%d%y_%H%M%S"), os.urandom(4).hex(), selected_ext
                            ))
        item["mime_type"] = detect_image_mime(selected_raw)
        item["tank_geometry"] = {"provider_output":provider_info, "delivered_output":image_bytes_info(selected_raw)}
        if target_width and target_height:
            item["tank_geometry"]["imb_target"] = {"width":target_width, "height":target_height}
        if fit:
            item["tank_geometry"]["output_fit"] = fit
        if delivery.get("mode") == "quad":
            if "b64_json" in item:
                item["image_base64"] = item["b64_json"]
            if "url" in item:
                item["image_url"] = item["url"]
        logger.info(
            "RETURN IMAGE NORMALIZED provider=%s primary=%s raw=%s url=%s b64=%s quality=%s webp_lossless=%s",
            provider_slug,
            primary_channel,
            raw_info,
            image_bytes_info(url_raw) | {"extension": url_ext} if include_url else None,
            image_bytes_info(b64_raw) | {"extension": b64_ext} if include_b64 else None,
            return_quality,
            RETURN_WEBP_LOSSLESS,
        )
        if plan is not None:
            client_channels = [
                channel for channel in ("url", "b64_json", "image_url", "image_base64")
                if channel in item
            ]
            plan["client_media"].append({
                "original": provider_info, "imb_output_fit": fit, "channels": client_channels,
                "base64": image_bytes_info(b64_raw) if "b64_json" in item else None,
                "url": image_bytes_info(url_raw) if "url" in item else None,
                "prepared_at": time.time(), "client_receipt": "unknown",
            })
        return item

    def flatten_outputs(value):
        if value is None:
            return []
        if isinstance(value, dict):
            if any(key in value for key in base64_keys + url_keys):
                return [value]
            image_first_keys = ("output", "outputs", "images", "image", "data", "result", "results", "artifacts", "files", "file")
            items = []
            for key in image_first_keys:
                if key in value:
                    items.extend(flatten_outputs(value.get(key)))
            if items:
                return items
            for key in nested_keys:
                if key in value:
                    items.extend(flatten_outputs(value.get(key)))
            if items:
                return items
            return [value]
        if isinstance(value, (list, tuple)):
            items = []
            for item in value:
                items.extend(flatten_outputs(item))
            return items
        return [value]

    data = [item for item in (normalize_item(value) for value in flatten_outputs(output)) if item]
    if not data:
        raise RuntimeError("Provider returned no usable image data")
    logger.info(
        "OPENAI IMAGE RESPONSE NORMALIZED provider=%s count=%s items=%s",
        provider_slug,
        len(data),
        [
            {
                "url": item.get("url"),
                "b64_json_length": len(item.get("b64_json") or ""),
                "extension": item.get("url", "").rsplit(".", 1)[-1] if item.get("url") else None,
            }
            for item in data
        ],
    )
    return {"created": int(time.time()), "data": data}


# ### TANK OUTPUT NORMALIZER END v10.6 ###
