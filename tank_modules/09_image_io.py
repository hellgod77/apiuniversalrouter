# =============================================================================
# IMAGE HELPERS
# =============================================================================
def detect_image_mime(image_bytes: bytes) -> str:
    try:
        with Image.open(io.BytesIO(image_bytes)) as im:
            return Image.MIME.get(im.format, "image/png")
    except Exception:
        return "image/png"


def proxy_media_url_parts(value):
    """Recognize this router's slug-scoped retained-media URL shape."""
    try:
        parsed = urlsplit(str(value or "").strip().strip("\"' }\r\n\t"))
        parts = [part for part in parsed.path.split("/") if part]
        for index in range(len(parts) - 3, -1, -1):
            slug, route, filename = parts[index:index + 3]
            if (
                route == "images"
                and re.fullmatch(r"[A-Za-z0-9_-]{1,80}", slug)
                and re.fullmatch(r"[A-Za-z0-9_.-]{1,240}", filename)
            ):
                return slug.lower(), filename
    except (TypeError, ValueError):
        pass
    return None


def load_retained_proxy_media(url):
    """Resolve a retained image locally, independent of its embedded hostname."""
    parsed = proxy_media_url_parts(url)
    if not parsed:
        return None
    slug, filename = parsed
    # A hot worker may have bytes in its bounded request cache while the durable
    # encrypted copy is being read from another worker or after a cache reset.
    # Keep the in-memory hit short-lived and fall through to encrypted disk.
    cached = IMAGE_MEMORY_CACHE.get(filename)
    if cached:
        try:
            if (cached.get("provider") in (slug, "generic")
                    and float(cached.get("expires", 0)) > time.time()
                    and cached.get("bytes")):
                return bytes(cached["bytes"])
        except (TypeError, ValueError):
            pass
    metadata_path = IMAGE_URL_CACHE_DIR / slug / f"{filename}.json"
    encrypted_path = IMAGE_URL_CACHE_DIR / slug / f"{filename}.fernet"
    try:
        metadata = json.loads(metadata_path.read_text(encoding="utf-8"))
        if (
            metadata.get("provider") not in (slug, "generic")
            or float(metadata.get("expires", 0)) <= time.time()
            or not encrypted_path.is_file()
        ):
            return None
        secret_box = getattr(getattr(tank_control_plane, "database", None), "secret_box", None)
        if secret_box is None:
            return None
        if metadata.get("issuing_key"):
            from urllib.parse import parse_qs
            ticket=parse_qs(urlsplit(url).query).get("ticket",[""])[0]
            try:
                if not ticket or secret_box.decrypt_bytes(ticket.encode())!=filename.encode():return None
            except Exception:return None
        return secret_box.decrypt_bytes(encrypted_path.read_bytes())
    except (OSError, ValueError, TypeError, json.JSONDecodeError):
        return None


def canonical_public_proxy_media_url(url, headers=None, request: Optional[Request] = None):
    """Rebuild a Tank media link from the trusted reverse-proxy origin and slug."""
    parsed = proxy_media_url_parts(url)
    if not parsed:
        return None
    slug, filename = parsed
    public_base = public_base_url_from_headers(headers=headers, request=request)
    if not public_base:
        return None
    return f"{public_base}/{slug}/images/{filename}"


def coerce_image_item(value, request: Optional[Request] = None):
    if value is None:
        return None
    if isinstance(value, (bytes, bytearray)):
        return bytes(value)
    if not isinstance(value, str):
        return None
    s = value.strip()
    if not s:
        return None
    while s and s[-1] in ("\\", '"', "'", "}", "]"):
        s = s[:-1].rstrip()
    if s.startswith(("http://", "https://")):
        retained = load_retained_proxy_media(s)
        if retained:
            return retained
        canonical_url = canonical_public_proxy_media_url(s, request=request)
        fetch_url = canonical_url or s
        try:
            resp = requests.get(fetch_url, timeout=30)
            resp.raise_for_status()
            return resp.content
        except Exception as exc:
            logger.warning(
                "Failed to fetch input image URL for base64 normalization: %s",
                exc,
            )
            return None
    if s.startswith("data:"):
        try:
            return base64.b64decode(s.split(",", 1)[1]) if "," in s else None
        except Exception:
            return None
    try:
        return base64.b64decode(s, validate=False)
    except Exception:
        return None


def image_to_data_uri(item):
    if isinstance(item, str):
        if item.startswith("data:"):
            return item
        try:
            item = base64.b64decode(item, validate=False)
        except Exception:
            return None
    b = bytes(item)
    return f"data:{detect_image_mime(b)};base64,{base64.b64encode(b).decode('utf-8')}"


def image_item_to_bytes(item):
    if item is None:
        return None
    if isinstance(item, (bytes, bytearray)):
        return bytes(item)
    if isinstance(item, str):
        text = item.strip()
        if text.startswith("data:") and "," in text:
            try:
                return base64.b64decode(text.split(",", 1)[1], validate=False)
            except Exception:
                return None
        try:
            return base64.b64decode(text, validate=False)
        except Exception:
            return None
    return None


def proxy_image_extension(data: bytes) -> str:
    if data.startswith(b"\xFF\xD8\xFF"):
        return "jpg"
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "png"
    if data.startswith(b"GIF87a") or data.startswith(b"GIF89a"):
        return "gif"
    if data.startswith(b"RIFF") and data[8:12] == b"WEBP":
        return "webp"
    return "bin"


def normalize_image_format_name(value) -> str:
    text = str(value or "").strip().lower()
    if text == "jpg":
        return "jpeg"
    return text


def image_extension_for_format(format_name) -> str:
    fmt = normalize_image_format_name(format_name)
    if fmt == "jpeg":
        return "jpg"
    if fmt in ("png", "webp"):
        return fmt
    return "bin"


def image_mime_for_format(format_name) -> str:
    fmt = normalize_image_format_name(format_name)
    if fmt == "jpeg":
        return "image/jpeg"
    if fmt == "png":
        return "image/png"
    if fmt == "webp":
        return "image/webp"
    return "application/octet-stream"


def safe_filename_part(value, default="item", limit=48) -> str:
    text = re.sub(r"[^a-zA-Z0-9_-]+", "-", str(value or "").strip().lower()).strip("-_")
    if not text:
        text = default
    return text[:limit].strip("-_") or default


def output_metadata_context(provider_slug, model_name=None, proxy_exif=None) -> Dict[str, str]:
    proxy_exif = proxy_exif if isinstance(proxy_exif, dict) else {}
    device = str(proxy_exif.get("device") or proxy_exif.get("model") or MLIMG_DEFAULT_DEVICE or "").strip()
    make = str(proxy_exif.get("make") or "Apple").strip()
    software = str(proxy_exif.get("software") or MLIMG_SOFTWARE).strip()
    location = str(proxy_exif.get("location") or MLIMG_DEFAULT_LOCATION or "").strip()
    aperture = str(proxy_exif.get("aperture") or proxy_exif.get("arprature") or proxy_exif.get("f_number") or "").strip()
    captured_at = str(proxy_exif.get("datetime") or time.strftime("%Y:%m:%d %H:%M:%S")).strip()
    description_parts = ["Photo"]
    if aperture:
        description_parts.append(f"aperture={aperture}")
    if location:
        description_parts.append(f"location={location}")
    return {
        "tag": MLIMG_TAG,
        "software": software,
        "description": " ".join(description_parts),
        "make": make,
        "model": device or "iPhone 15",
        "datetime": captured_at,
        "aperture": aperture,
        "location": location,
    }


def png_metadata_info(metadata: Dict[str, str]):
    pnginfo = PngImagePlugin.PngInfo()
    for key, value in {
        "Software": metadata.get("software"),
        "Description": metadata.get("description"),
        "Make": metadata.get("make"),
        "Model": metadata.get("model"),
        "DateTimeOriginal": metadata.get("datetime"),
        "Location": metadata.get("location"),
    }.items():
        if value:
            pnginfo.add_text(key, str(value))
    return pnginfo


def exif_metadata_bytes(metadata: Dict[str, str]) -> Optional[bytes]:
    if not metadata:
        return None
    try:
        exif = Image.Exif()
        if metadata.get("description"):
            exif[270] = metadata["description"]  # ImageDescription
        if metadata.get("make"):
            exif[271] = metadata["make"]         # Make
        if metadata.get("model"):
            exif[272] = metadata["model"]        # Model
        if metadata.get("software"):
            exif[305] = metadata["software"]     # Software
        if metadata.get("datetime"):
            exif[306] = metadata["datetime"]     # DateTime
            exif[36867] = metadata["datetime"]   # DateTimeOriginal
            exif[36868] = metadata["datetime"]   # DateTimeDigitized
        return exif.tobytes()
    except Exception as exc:
        logger.warning("MLIMG EXIF build failed: %s", exc)
        return None


def convert_image_bytes(raw: bytes, format_name, quality=RETURN_IMAGE_QUALITY, metadata=None) -> Optional[bytes]:
    fmt = normalize_image_format_name(format_name)
    if fmt not in ("webp", "png", "jpeg"):
        return None
    try:
        with Image.open(io.BytesIO(raw)) as im:
            metadata = metadata if MLIMG_METADATA_ENABLED and isinstance(metadata, dict) else {}
            if fmt == "png":
                output_image = im.copy()
                save_format = "PNG"
                save_kwargs = {"optimize": True}
                if metadata:
                    save_kwargs["pnginfo"] = png_metadata_info(metadata)
            else:
                output_image = im.convert("RGB") if im.mode not in ("RGB", "L") else im.copy()
                save_format = "WEBP" if fmt == "webp" else "JPEG"
                save_kwargs = {"quality": int(quality)}
                if fmt == "webp":
                    # High-resolution outputs made WebP method 4 spend ~69 seconds
                    # after provider completion. Method 0 keeps the same quality
                    # while avoiding the expensive search for smaller files.
                    save_kwargs["method"] = 0 if im.width * im.height >= 8_000_000 else RETURN_WEBP_METHOD
                    save_kwargs["lossless"] = bool(RETURN_WEBP_LOSSLESS)
                elif fmt == "jpeg":
                    save_kwargs["optimize"] = True
                    save_kwargs["subsampling"] = 0
                exif_bytes = exif_metadata_bytes(metadata)
                if exif_bytes:
                    save_kwargs["exif"] = exif_bytes
            out = io.BytesIO()
            output_image.save(out, format=save_format, **save_kwargs)
            converted = out.getvalue()
            return converted if converted else None
    except Exception as exc:
        logger.warning("Return image conversion failed format=%s error=%s", fmt, exc)
        return None


def image_bytes_info(raw: bytes) -> Dict[str, Any]:
    info = {"bytes": len(raw or b""), "mime": detect_image_mime(raw) if raw else None, "width": None, "height": None}
    if not raw:
        return info
    try:
        with Image.open(io.BytesIO(raw)) as im:
            info["width"], info["height"] = im.size
            info["format"] = im.format
    except Exception:
        pass
    return info


def normalize_return_image_bytes(raw: bytes, metadata=None, format_order=None, quality=None, enabled=None) -> Tuple[bytes, str]:
    if not (RETURN_FORMAT_NORMALIZER_ENABLED if enabled is None else enabled):
        return raw, proxy_image_extension(raw)
    format_order = list(format_order or RETURN_FORMAT_ORDER or ["webp", "png", "jpeg"])
    quality = RETURN_IMAGE_QUALITY if quality is None else max(1, min(100, int(quality)))
    tried = []
    for requested_format in format_order:
        fmt = normalize_image_format_name(requested_format)
        if fmt in ("provider", "default", "raw"):
            return raw, proxy_image_extension(raw)
        if fmt in tried:
            continue
        tried.append(fmt)
        converted = convert_image_bytes(raw, fmt, quality=quality, metadata=metadata)
        if converted:
            return converted, image_extension_for_format(fmt)
    return raw, proxy_image_extension(raw)


def safe_provider_slug(provider_slug) -> str:
    return re.sub(r"[^a-zA-Z0-9_-]", "", str(provider_slug or "").lower()) or "generic"


def public_base_url_from_headers(headers=None, request: Optional[Request] = None) -> str:
    headers = headers or {}
    if request is not None:
        headers = request.headers
    proto = headers.get("x-forwarded-proto") or (request.url.scheme if request is not None else "")
    host = headers.get("x-forwarded-host") or headers.get("host") or (request.url.netloc if request is not None else "")
    from mount_path import public_mount
    scope_prefix = ""
    if request is not None:
        scope_prefix = str(request.scope.get("tank_public_base") or "").strip().rstrip("/")
    forwarded_prefix = str(headers.get("x-forwarded-prefix") or "").strip().rstrip("/")
    prefix = public_mount() or scope_prefix or forwarded_prefix
    if not host:
        return ""
    if not proto:
        proto = "https"
    if prefix and not prefix.startswith("/"):
        prefix = "/" + prefix
    return f"{proto}://{host}{prefix}".rstrip("/")


def prune_image_memory_cache():
    now = time.time()
    expired = [name for name, item in IMAGE_MEMORY_CACHE.items() if item.get("expires", 0) <= now]
    for name in expired:
        IMAGE_MEMORY_CACHE.pop(name, None)
    while len(IMAGE_MEMORY_CACHE) > IMAGE_MEMORY_CACHE_MAX_ITEMS:
        oldest_name = min(IMAGE_MEMORY_CACHE.keys(), key=lambda name: IMAGE_MEMORY_CACHE[name].get("created", 0))
        IMAGE_MEMORY_CACHE.pop(oldest_name, None)


def persist_proxy_image_bytes(raw: bytes, provider_slug, headers=None, request: Optional[Request] = None, extension=None, mime=None, model_name=None) -> str:
    prune_image_memory_cache()
    slug = safe_provider_slug(provider_slug)
    ext = (str(extension or "").strip().lstrip(".").lower() or proxy_image_extension(raw))
    ext = "jpg" if ext == "jpeg" else ext
    stamp = time.strftime("%m%d%y_%H%M%S")
    # URLs are unauthenticated so clients can load them inline. Use a 128-bit
    # random suffix; the old 32-bit suffix was too small for long-lived links.
    name = f"tankimage-{stamp}-{os.urandom(16).hex()}.{ext}"
    created = time.time()
    request_id = getattr(request.state, "tank_request_id", "") if request is not None else ""
    IMAGE_MEMORY_CACHE[name] = {
        "mime": mime or detect_image_mime(raw),
        "created": created,
        "expires": created + max(1, IMAGE_MEMORY_CACHE_TTL_SECONDS),
        "provider": slug,
        "filename": name,
        "request_id": request_id,
    }
    # Persist the URL representation encrypted so reads survive worker eviction,
    # process restarts, and load-balanced requests to another worker.
    secret_box = getattr(getattr(tank_control_plane, "database", None), "secret_box", None)
    if secret_box is None:
        IMAGE_MEMORY_CACHE.pop(name, None)
        raise RuntimeError("Encrypted media delivery storage is not initialized.")
    cache_dir = IMAGE_URL_CACHE_DIR / slug
    cache_dir.mkdir(parents=True, exist_ok=True)
    try:
        os.chmod(IMAGE_URL_CACHE_DIR, 0o700)
        os.chmod(cache_dir, 0o700)
    except OSError:
        pass
    encrypted_path = cache_dir / f"{name}.fernet"
    metadata_path = cache_dir / f"{name}.json"
    encrypted_tmp = encrypted_path.with_suffix(encrypted_path.suffix + ".tmp")
    metadata_tmp = metadata_path.with_suffix(metadata_path.suffix + ".tmp")
    issuing_key=getattr(getattr(request,"state",None),"tank_router_key_id",None)
    expires=created+max(1,IMAGE_MEMORY_CACHE_TTL_SECONDS)
    ticket=""
    if issuing_key:
        expires=min(expires,created+int(tank_dashboard.operational_settings()["values"].get("result_readback_seconds",600)))
        ticket=secret_box.encrypt_bytes(name.encode()).decode("ascii")
    encrypted_tmp.write_bytes(secret_box.encrypt_bytes(raw))
    metadata_tmp.write_text(json.dumps({
        "provider": slug,
        "mime": mime or detect_image_mime(raw),
        "created": created,
        "expires": expires,
        "issuing_key":issuing_key,
        "request_id": request_id,
    }, separators=(",", ":")), encoding="utf-8")
    try:
        os.chmod(encrypted_tmp, 0o600)
        os.chmod(metadata_tmp, 0o600)
    except OSError:
        pass
    encrypted_tmp.replace(encrypted_path)
    metadata_tmp.replace(metadata_path)
    # Expire old files without imposing a small item-count cap on valid links.
    expiry_cutoff = time.time() - max(1, IMAGE_MEMORY_CACHE_TTL_SECONDS)
    for old_metadata in cache_dir.glob("*.json"):
        try:
            item = json.loads(old_metadata.read_text(encoding="utf-8"))
            if float(item.get("expires", 0)) <= time.time() or float(item.get("created", 0)) < expiry_cutoff:
                old_metadata.with_suffix(".fernet").unlink(missing_ok=True)
                old_metadata.unlink(missing_ok=True)
        except (OSError, ValueError, TypeError, json.JSONDecodeError):
            continue
    prune_image_memory_cache()
    path = f"/{slug}/images/{name}"+("?ticket="+ticket if ticket else "")
    base_url = public_base_url_from_headers(headers=headers, request=request)
    return f"{base_url}{path}" if base_url else path


def build_provider_image_variants(provider_slug, image_key, images, headers=None, input_mode="auto"):
    if not images:
        return [{"name": "empty", "key": image_key, "value": None, "items": []}]

    variants = []
    normalized_mode = str(input_mode or "auto").strip().lower()
    if normalized_mode != "url":
        data_uris = [image_to_data_uri(item) for item in images]
        data_uris = [item for item in data_uris if item]
        if data_uris:
            variants.append({"name": "data_uri", "key": image_key, "value": data_uris, "items": images})
    if normalized_mode == "url":
        proxy_variant = materialize_provider_proxy_url_variant(
            provider_slug, image_key, images, headers=headers
        )
        if not proxy_variant:
            raise ValueError(
                "Provider URL image input was requested, but the proxy cannot construct a public image URL. "
                "Forward the public Host and X-Forwarded-Proto headers or use provider_input=auto."
            )
        variants.append({**proxy_variant, "items": images, "headers": headers})
    elif normalized_mode == "auto":
        variants.append({"name": "proxy_url_lazy", "key": image_key, "value": None, "items": images, "headers": headers})

    return variants or [{"name": "empty", "key": image_key, "value": None, "items": []}]


def materialize_provider_proxy_url_variant(provider_slug, image_key, images, headers=None):
    if not images:
        return None
    if not public_base_url_from_headers(headers=headers):
        logger.info("Provider input URL fallback unavailable: no public host/proto headers were present.")
        return None
    proxy_urls = []
    for item in images:
        raw = image_item_to_bytes(item)
        if raw:
            proxy_urls.append(persist_proxy_image_bytes(raw, provider_slug, headers=headers))
    if not proxy_urls:
        return None
    return {"name": "proxy_url", "key": image_key, "value": proxy_urls}


def transport_value_has_data_uri(value):
    values = value if isinstance(value, list) else [value]
    return any(isinstance(item, str) and item.startswith("data:") for item in values if item is not None)


def error_suggests_input_image_transport(error_text):
    lowered = str(error_text or "").lower()
    if "enable_base64_output" in lowered or "base64 output" in lowered:
        return False
    return bool(re.search(
        r"data\s*uri|data:|base64|b64|image\s+url|url\s+image|download|fetch|invalid\s+image|unsupported\s+image|"
        r"image.*(?:unsupported|invalid|failed|download|fetch)",
        lowered,
        re.I,
    ))


def image_dims(items):
    for item in items or []:
        if isinstance(item, (bytes, bytearray)):
            try:
                with Image.open(io.BytesIO(item)) as im:
                    return im.size
            except Exception:
                continue
        if isinstance(item, str) and item.startswith("data:") and "," in item:
            try:
                b = base64.b64decode(item.split(",", 1)[1])
                with Image.open(io.BytesIO(b)) as im:
                    return im.size
            except Exception:
                continue
    return None, None


from image_repair import image_values


def collect_images(image_key, json_data, form_data, files_data, request: Optional[Request] = None):
    items = []
    for values in (files_data or {}).values():
        for item in values:
            if item:
                items.append(item)

    keys = []
    if image_key:
        keys.append(image_key)
    keys.extend(IMAGE_KEYS)

    if not items:
        for key in keys:
            value = json_data.get(key) if key in json_data else form_data.get(key)
            if value is None:
                continue
            for one in image_values(value):
                item = coerce_image_item(one, request=request)
                if item is not None:
                    items.append(item)
            if items:
                break
    return items


def normalize_attached_images(json_data, form_data):
    """Forward only explicit, typed image attachments from client wrappers."""
    from image_repair import unwrap_sources
    unwrap_sources(json_data)
    unwrap_sources(form_data)
    if any(next(image_values(json_data.get(key)),None) is not None for key in IMAGE_KEYS):
        return
    images = []
    for field in ("attachments","input","content"):
        values = json_data.get(field)
        if values is None and isinstance(form_data.get(field),str):
            raw = form_data[field].strip()
            values = safe_json(raw) if raw.startswith("[") and len(raw) <= MAX_IMAGE_ATTACHMENT_JSON else None
        if not isinstance(values,list):
            continue
        other_parts = []
        for part in values:
            found = []
            if isinstance(part,dict):
                content_type = str(part.get("content_type") or part.get("mime_type") or "").lower()
                if part.get("type") in ("image","input_image","image_url") or content_type.startswith("image/"):
                    found = list(image_values(part))
            if found:
                images.extend(found)
            else:
                other_parts.append(part)
        if len(other_parts)!=len(values):
            if field in json_data:
                if other_parts:
                    json_data[field] = other_parts
                else:
                    json_data.pop(field)
            elif field in form_data:
                if other_parts:
                    form_data[field] = json.dumps(other_parts)
                else:
                    form_data.pop(field)
    if images:
        if json_data:
            json_data["images"] = images
        else:
            form_data["images"] = images


MAX_IMAGE_ATTACHMENT_JSON = 32 * 1024 * 1024


def request_has_source_image(json_data, form_data, files_data, query_controls=None):
    """Detect edit intent without downloading or decoding the source image twice."""
    if any(item for key,values in (files_data or {}).items()
           if not str(key).startswith("mask") for item in values):
        return True

    controls = dict(query_controls or {})
    keys = []
    explicit_key = controls.get("image_key") or payload_value(
        "image_key", json_data, form_data, None
    )
    if explicit_key:
        keys.append(str(explicit_key).strip())

    model = payload_value("model", json_data, form_data) or payload_value(
        "modelId", json_data, form_data
    )
    if model_has_image_key_prefix(model):
        keys.append(str(model).strip().split("/", 1)[0])
    keys.extend(IMAGE_KEYS)

    for key in dict.fromkeys(key for key in keys if key and not key.startswith("mask")):
        value = json_data.get(key) if key in json_data else form_data.get(key)
        if value is None:
            continue
        if next(image_values(value),None) is not None:
            return True
    return False


