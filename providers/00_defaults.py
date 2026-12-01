# =============================================================================
# PROVIDER DEFAULTS - PROVIDER HANDOFF BEHAVIOR
# =============================================================================
# These are provider-specific defaults used right before the request leaves the
# proxy. In the modular build this belongs in provider files, not the core app.
REPLICATE_CRITICAL_FLAGS = {
    "disable_safety_checker": True,
}
REPLICATE_DIRECT_ALWAYS_FLAGS = {"disable_safety_checker", "response_format"}

# Wavespeed API flags. Base64 output starts enabled and can retry off if a
# Wavespeed model rejects it.
WAVESPEED_CRITICAL_FLAGS = {
    "enable_base64_output": True,
    # WaveSpeed requests stay asynchronous unless a model explicitly rejects
    # async mode and tells the adapter that synchronous mode is required.
    "enable_sync_mode": False,
}
WAVESPEED_API_LEVEL_FLAGS = {"enable_base64_output", "enable_sync_mode", "response_format"}
WAVESPEED_ADAPTIVE_RESUBMIT = os.environ.get("TANK_WAVESPEED_ADAPTIVE_RESUBMIT", "0").strip().lower() in ("1", "true", "yes", "on")

# Provider transport mode. Replicate/Wavespeed prefer SDK by default; Venice is
# REST because its image API is not a normal Python SDK flow here.
PROVIDER_TRANSPORT = {
    "replicate": os.environ.get("TANK_REPLICATE_TRANSPORT", "sdk").strip().lower(),
    "wavespeed": os.environ.get("TANK_WAVESPEED_TRANSPORT", "sdk").strip().lower(),
    "venice": "rest",
    "huggingface": "sdk",
    "hf": "sdk",
}

# Provider-owned field vocabulary. The core only knows the normalized OpenAI
# contract; adapters use these values when translating or retrying a request.
REPLICATE_GEOMETRY_KEYS = {"size", "height", "width", "resolution", "aspect_ratio"}
PROMPT_DIRECT_GEOMETRY_KEYS = {
    "size", "height", "width", "resolution", "aspect_ratio",
    "megapixels", "mp", "num_megapixels", "megapixel_count", "output_megapixels",
}
PROMPT_DIRECT_DIMENSION_KEYS = {"size", "height", "width", "resolution"}
PROMPT_DIRECT_MEGAPIXEL_KEYS = {
    "megapixels", "mp", "num_megapixels", "megapixel_count", "output_megapixels",
}
REPLICATE_GEOMETRY_PROFILES = [
    ("full", {"size", "height", "width", "aspect_ratio"}),
    ("no_aspect", {"size", "height", "width"}),
    ("dimensions", {"height", "width"}),
    ("size", {"size"}),
    ("aspect", {"aspect_ratio"}),
    ("none", set()),
]
WAVESPEED_BLOCKED_PARAMS = {"enable_safety_checker", "disable_safety_checker"}


