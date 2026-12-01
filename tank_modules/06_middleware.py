# =============================================================================
# MIDDLEWARE: REVERSE PROXY X-DATA VISIBILITY
# =============================================================================
CLIENT_APPENDED_ENDPOINT_SUFFIXES = (
    "/audio/transcriptions",
    "/audio/translations",
    "/images/generations",
    "/chat/completions",
    "/videos/generations",
    "/audio/speech",
    "/images/edits",
    "/videos/edits",
    "/embeddings",
    "/completions",
    "/responses",
    "/models",
)


def normalize_client_appended_endpoint_scope(scope):
    """Move a client-appended endpoint out of a base-URL query and into path."""
    if scope.get("type") != "http":
        return None
    original_path = str(scope.get("path") or "")
    if not original_path.rstrip("/").endswith("/v1"):
        return None
    raw_query = scope.get("query_string") or b""
    if not raw_query:
        return None
    raw_query_text = raw_query.decode("latin-1", errors="replace")
    decoded_query = unquote_plus(raw_query_text).rstrip("/")
    endpoint_suffix = next(
        (suffix for suffix in CLIENT_APPENDED_ENDPOINT_SUFFIXES if decoded_query.endswith(suffix)),
        None,
    )
    if not endpoint_suffix:
        return None

    pairs = parse_qsl(raw_query_text, keep_blank_values=True)
    if not pairs:
        return None
    key, value = pairs[-1]

    def remove_suffix(component):
        trimmed = str(component or "").rstrip("/")
        if trimmed.endswith(endpoint_suffix):
            return trimmed[:-len(endpoint_suffix)], True
        return component, False

    value, changed = remove_suffix(value)
    if not changed:
        key, changed = remove_suffix(key)
    if not changed:
        return None
    if key or value:
        pairs[-1] = (key, value)
    else:
        pairs.pop()

    normalized_path = original_path.rstrip("/") + endpoint_suffix
    normalized_query = urlencode(pairs, doseq=True)
    scope["path"] = normalized_path
    scope["raw_path"] = normalized_path.encode("utf-8")
    scope["query_string"] = normalized_query.encode("ascii")
    rewrite = {
        "original_path": original_path,
        "original_query": raw_query_text,
        "normalized_path": normalized_path,
        "normalized_query": normalized_query,
    }
    scope.setdefault("state", {})["tank_uri_rewrite"] = rewrite
    return rewrite


@app.middleware("http")
async def intercept_reverse_proxy_headers(request: Request, call_next):
    start_time = time.time()
    uri_rewrite = normalize_client_appended_endpoint_scope(request.scope)
    if uri_rewrite:
        logger.info(
            "CLIENT APPENDED ENDPOINT NORMALIZED original=%s?%s normalized=%s?%s",
            uri_rewrite["original_path"],
            uri_rewrite["original_query"],
            uri_rewrite["normalized_path"],
            uri_rewrite["normalized_query"],
        )
    # Some OpenAI-compatible clients accidentally concatenate `/v1/` and
    # `/audio/...`, producing `/v1//audio/...`. Normalize repeated path
    # separators before Starlette route matching; leave query bytes untouched.
    original_route_path = str(request.scope.get("path") or "")
    normalized_route_path = original_route_path
    while "//" in normalized_route_path:
        normalized_route_path = normalized_route_path.replace("//", "/")
    if normalized_route_path != original_route_path:
        request.scope["path"] = normalized_route_path
        request.scope["raw_path"] = normalized_route_path.encode("utf-8")
        logger.info("CLIENT PATH SLASHES NORMALIZED original=%s normalized=%s",
                    original_route_path, normalized_route_path)
    if request.method.upper() in ("GET", "HEAD") and "/v1" in request.url.path:
        body_bytes = await request.body()
        write_raw_v1_capture(
            request,
            body_bytes,
            route_hint="api_get_or_head",
        )
        request.state.tank_raw_v1_captured = True
    logger.debug(
        "INCOMING %s %s x-data=%s x-forwarded-for=%s cf-ip=%s real-ip=%s",
        request.method,
        request.url.path,
        request.headers.get("x-data", ""),
        request.headers.get("x-forwarded-for", ""),
        request.headers.get("cf-connecting-ip", ""),
        request.headers.get("x-real-ip", ""),
    )
    try:
        response = await call_next(request)
    except Exception:
        logger.exception("REQUEST ERROR %s %s", request.method, request.url.path)
        raise
    elapsed_ms = (time.time() - start_time) * 1000.0
    logger.debug(
        "OUTGOING %s %s status=%s elapsed_ms=%.2f",
        request.method,
        request.url.path,
        getattr(response, "status_code", ""),
        elapsed_ms,
    )
    return response


