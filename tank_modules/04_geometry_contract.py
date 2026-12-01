# =============================================================================
# GEOMETRY COMPATIBILITY - LEGACY AIO INTERNALS
# =============================================================================
# The core math produces the OpenAI-facing geometry contract. Provider modules translate
# it to host-specific fields. Provider/model rules must not be added here.
GEOMETRY_PROVIDER_KEYS = ("size", "height", "width", "aspect_ratio")
GEOMETRY_PARAM_KEYS = {
    "size", "height", "width", "resolution", "aspect_ratio",
    "generation_width", "generations_width", "create_width", "creation_width", "image_generation_width", "txt2img_width",
    "generation_height", "generations_height", "create_height", "creation_height", "image_generation_height", "txt2img_height",
    "generation_size", "generations_size", "create_size", "creation_size", "image_generation_size", "txt2img_size",
    "generation_resolution", "generations_resolution", "create_resolution", "creation_resolution", "image_generation_resolution", "txt2img_resolution",
    "edit_width", "edits_width", "image_edit_width", "img2img_width", "inpaint_width",
    "edit_height", "edits_height", "image_edit_height", "img2img_height", "inpaint_height",
    "edit_size", "edits_size", "image_edit_size", "img2img_size", "inpaint_size",
    "edit_resolution", "edits_resolution", "image_edit_resolution", "img2img_resolution", "inpaint_resolution",
}
STANDARD_RATIO_SCALE_UNIT = float(os.environ.get("TANK_STANDARD_RATIO_UNIT", "80"))
IMAGE_INFLIGHT_LOCK = asyncio.Lock()
IMAGE_INFLIGHT_REQUESTS: Dict[str, Dict[str, Any]] = {}
RECENT_EDIT_REQUEST_RESULTS: Dict[str, Dict[str, Any]] = {}
EDIT_REPEAT_GUARD_SECONDS = max(
    0, int(os.environ.get("TANK_EDIT_REPEAT_GUARD_SECONDS", "0"))
)


