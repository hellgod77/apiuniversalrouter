# =============================================================================
# OPENAI CLIENT COMPATIBILITY - LEGACY AIO INTERNALS
# =============================================================================
# LOCAL_CONTROL_KEYS are proxy-only controls and must not be sent to providers.
LOCAL_CONTROL_KEYS = {
    "return_mode", "return_url", "include_url", "return_b64", "include_b64",
    "response_format", "provider_retries", "provider_timeout",
}

# OUTPUT_COUNT_KEYS identify provider count aliases. Client/model counts pass
# through by default; ?single=1 (or ?multi=0) forces one at final handoff.
OUTPUT_COUNT_KEY_ORDER = (
    "n", "num_outputs", "num_images", "number_of_images", "image_count",
    "output_image_count", "number_of_outputs", "num_return_images",
    "images_per_prompt", "num_images_per_prompt", "image_number",
    "count", "batch_size", "batch_count", "outputs", "samples", "num_samples",
)
OUTPUT_COUNT_KEYS = set(OUTPUT_COUNT_KEY_ORDER)

# CORE_KEYS are base OpenAI/proxy fields. Anything not in this list can become
# provider params, unless protected elsewhere. This is broad because the AIO has
# to survive many clients; provider-specific keys should move out in modular.
CORE_KEYS = {
    "prompt", "model", "modelId", "image_key", "image", "images", "input_image",
    "input_images", "image_input", "image_url", "image_b64", "image_base64",
    "input_image_url", "input_image_urls", "mask", "mask_image", "api_token", "api_key", "token",
    "replicate_api_token", "wavespeed_api_token", "openai_api_token", "openai_api_key",
    "venice_api_token", "venice_api_key", "huggingface_api_token", "huggingface_api_key", "hf_token",
    "width", "height", "size", "resolution",
    "control_image", "reference_image", "reference_images", "image_reference", "image_references", "reference",
    "extra_params", "extras", "openwebui_extra_params", "json", "skill_params", "tank_skill",
}
CORE_KEYS.update(GEOMETRY_PARAM_KEYS)

# IMAGE_KEYS are recognized image-like input fields for legacy retry/fallback.
# The modular version should prefer OpenAI image/images in core and let provider
# schema files translate to image_input, reference_image, mask_image, etc.
IMAGE_KEYS = [
    "image", "images", "input_image", "input_images", "image_input",
    "image_url", "input_image_url", "input_image_urls", "image_b64", "image_base64",
    "mask", "mask_image", "control_image", "reference_image", "reference_images",
    "image_reference", "image_references", "reference", "source",
]

EDIT_ONLY_PROVIDER_PARAMS = set(IMAGE_KEYS) | {
    "mask_url", "mask_b64", "inpaint_image", "init_image", "init_images",
    "strength", "denoising_strength", "image_strength",
}

QUERY_CONTROL_REFERENCE = [
    {"name": "imgkey", "scope": "edits only", "example": "?imgkey=images", "description": "The one public image-key query control. Its value is the exact provider field that receives uploaded edit images."},
    {"name": "params", "scope": "all endpoints", "example": "?params={\"output_format\":\"png\",\"aspect_ratio\":\"3:4\"}", "description": "One JSON object for every other setting. Known proxy controls and unknown provider fields are read from this object; the proxy stores successful fields with the learned model profile."},
]

STANDARD_ASPECT_RATIOS = [
    "1:1", "16:9", "9:16", "4:3", "3:4", "3:2", "2:3",
    "5:4", "4:5", "21:9", "9:21", "2:1", "1:2",
]
STANDARD_ASPECT_RATIO_TOLERANCE = float(os.environ.get("TANK_ASPECT_RATIO_TOLERANCE", "0.20"))


class NoCacheASGIMiddleware:
    """Apply anti-cache headers outside FastAPI so generated errors are covered."""

    _remove_headers = {
        b"cache-control", b"pragma", b"expires", b"surrogate-control",
        b"cdn-cache-control", b"cloudflare-cdn-cache-control", b"vary",
        b"etag", b"last-modified",
    }
    _no_cache_headers = [
        (
            b"cache-control",
            b"no-store, no-cache, must-revalidate, proxy-revalidate, max-age=0, s-maxage=0, private",
        ),
        (b"pragma", b"no-cache"),
        (b"expires", b"0"),
        (b"surrogate-control", b"no-store"),
        (b"cdn-cache-control", b"no-store"),
        (b"cloudflare-cdn-cache-control", b"no-store"),
        (b"vary", b"*"),
    ]

    def __init__(self, wrapped_app):
        self.wrapped_app = wrapped_app

    async def __call__(self, scope, receive, send):
        if scope.get("type") != "http":
            await self.wrapped_app(scope, receive, send)
            return

        async def send_no_cache(message):
            if message.get("type") == "http.response.start":
                headers = [
                    (name, value)
                    for name, value in message.get("headers", [])
                    if name.lower() not in self._remove_headers
                ]
                message = dict(message)
                message["headers"] = headers + self._no_cache_headers
            await send(message)

        await self.wrapped_app(scope, receive, send_no_cache)


