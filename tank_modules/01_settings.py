# =============================================================================
# HUMAN READABLE SETTINGS - EDIT THIS SECTION FIRST
# =============================================================================
# Version tags shown in the dashboard, /health, startup logs, and API logs.
CORE_VERSION = "15.6.3-r5.20.25"
DASHBOARD_VERSION = tank_dashboard.DASHBOARD_VERSION
VERSION = CORE_VERSION
CLIENT_IMAGE_RETURN_MODE = os.environ.get("TANK_CLIENT_IMAGE_RETURN_MODE", "both")
CLIENT_IMAGE_RETURN_ORDER = os.environ.get("TANK_CLIENT_IMAGE_RETURN_ORDER", "base64_first")

# Server and worker settings.
# PORT is the localhost listen port used by uvicorn when this file is run.
# TANK_UVICORN_WORKERS controls uvicorn worker processes.
# TANK_PROVIDER_THREAD_WORKERS controls blocking provider SDK/API work.
# TANK_ANYIO_THREAD_TOKENS controls FastAPI/form parsing worker capacity.
DEFAULT_PORT = int(os.environ.get("PORT", 7555))
UVICORN_WORKERS = max(1, int(os.environ.get("TANK_UVICORN_WORKERS", "1")))
PROVIDER_THREAD_WORKERS = max(1, int(os.environ.get("TANK_PROVIDER_THREAD_WORKERS", "8")))
ANYIO_THREAD_TOKENS = max(1, int(os.environ.get("TANK_ANYIO_THREAD_TOKENS", "16")))
APP_IMPORT_TARGET = os.environ.get("TANK_APP_IMPORT_TARGET", "image:app").strip() or "image:app"
BIND_IPV4 = os.environ.get("TANK_BIND_IPV4", "0.0.0.0").strip()
BIND_IPV6 = os.environ.get("TANK_BIND_IPV6", "::").strip()

# Provider wait/retry defaults. `provider_timeout` is an inactivity budget:
# a valid nonterminal provider poll renews it. A separate high ceiling keeps an
# orphaned request from running forever without killing a healthy long task.
# Provider-specific callers may still adapt if the host rejects a field or
# transport shape.
DEFAULT_IMAGE_URL_TTL_SECONDS = 2592000
DEFAULT_PROVIDER_TIMEOUT_SECONDS = max(
    60,
    int(os.environ.get(
        "TANK_PROVIDER_INACTIVITY_TIMEOUT_SECONDS",
        os.environ.get("TANK_PROVIDER_TIMEOUT_SECONDS", "1800"),
    )),
)
DEFAULT_PROVIDER_MAX_WAIT_SECONDS = max(
    DEFAULT_PROVIDER_TIMEOUT_SECONDS,
    int(os.environ.get("TANK_PROVIDER_MAX_WAIT_SECONDS", "7200")),
)
DEFAULT_PROVIDER_POLL_HTTP_TIMEOUT_SECONDS = max(
    30,
    int(os.environ.get("TANK_PROVIDER_POLL_HTTP_TIMEOUT_SECONDS", "180")),
)
DEFAULT_PROVIDER_RETRIES = 3
DEFAULT_PROVIDER_POLL_INTERVAL_SECONDS = 2.0

# Log file location. Defaults to image.log beside this script.
BASE_DIR = Path(__file__).resolve().parent
LOG_PATH = Path(os.environ.get("TANK_PROXY_LOG", str(BASE_DIR / "image.log")))
LOG_PATH.parent.mkdir(parents=True, exist_ok=True)

# Raw-shape v1 capture. Prompts and parameter structure remain available, while
# credentials and image/base64 bodies are removed before the JSONL write.
RAW_V1_CAPTURE_ENABLED = os.environ.get("TANK_RAW_V1_CAPTURE", "1").strip().lower() not in ("0", "false", "no", "off")
RAW_V1_CAPTURE_PATH = Path(
    os.environ.get(
        "TANK_RAW_V1_CAPTURE_LOG",
        str(BASE_DIR / f"{Path(__file__).stem}.raw_v1_capture.jsonl"),
    )
)
RAW_V1_CAPTURE_PATH.parent.mkdir(parents=True, exist_ok=True)

# Compatibility switch for the extra diagnostic file. Credential redaction is
# enabled for both capture modes.
RAW_V1_UNREDACTED_ENABLED = os.environ.get(
    "TANK_UNREDACTED_CAPTURE", "0"
).strip().lower() in ("1", "true", "yes", "on")
RAW_V1_UNREDACTED_PATH = Path(
    os.environ.get(
        "TANK_UNREDACTED_CAPTURE_LOG",
        str(BASE_DIR / f"{Path(__file__).stem}.unredacted_capture.jsonl"),
    )
)
RAW_V1_UNREDACTED_PATH.parent.mkdir(parents=True, exist_ok=True)

# Small in-process hot cache; encrypted URL media is also persisted under runtime.
IMAGE_MEMORY_CACHE: Dict[str, Dict[str, Any]] = {}
IMAGE_MEMORY_CACHE_TTL_SECONDS = int(os.environ.get("TANK_IMAGE_URL_TTL_SECONDS", str(DEFAULT_IMAGE_URL_TTL_SECONDS)))
IMAGE_MEMORY_CACHE_MAX_ITEMS = int(os.environ.get("TANK_IMAGE_URL_MAX_ITEMS", "64"))
IMAGE_URL_CACHE_DIR = Path(
    os.environ.get("TANK_IMAGE_URL_CACHE_DIR", str(BASE_DIR / "runtime" / "url-media"))
).resolve()

# Return image conversion. This is proxy-to-client only; provider input images
# are not resized or recompressed by this setting.
RETURN_FORMAT_NORMALIZER_ENABLED = os.environ.get("TANK_RETURN_FORMAT_NORMALIZER", "1").strip().lower() not in ("0", "false", "no", "off")
RETURN_FORMAT_ORDER = [
    item.strip().lower()
    for item in os.environ.get("TANK_RETURN_FORMAT_ORDER", "webp,png,jpeg").split(",")
    if item.strip()
]
RETURN_IMAGE_QUALITY = max(1, min(100, int(os.environ.get("TANK_RETURN_IMAGE_QUALITY", "95"))))
RETURN_WEBP_LOSSLESS = os.environ.get("TANK_RETURN_WEBP_LOSSLESS", "0").strip().lower() in ("1", "true", "yes", "on")
RETURN_WEBP_METHOD = max(0, min(6, int(os.environ.get("TANK_RETURN_WEBP_METHOD", "4"))))

# Camera-style metadata written when the proxy recompiles return images.
# Provider, model-route, proxy, and MLIMG identities are never embedded.
MLIMG_METADATA_ENABLED = os.environ.get("TANK_MLIMG_METADATA", "1").strip().lower() not in ("0", "false", "no", "off")
MLIMG_TAG = os.environ.get("TANK_MLIMG_TAG", "").strip()
MLIMG_SOFTWARE = os.environ.get("TANK_MLIMG_SOFTWARE", "iOS 17.0").strip() or "iOS 17.0"
MLIMG_DEFAULT_DEVICE = os.environ.get("TANK_MLIMG_DEFAULT_DEVICE", "iPhone 15").strip()
MLIMG_DEFAULT_LOCATION = os.environ.get("TANK_MLIMG_DEFAULT_LOCATION", "").strip()

# Optional proxy-only metadata command, stripped before provider handoff:
# --exif {device: "iPhone 15", aperture: "f/1.6", location: "37.7749,-122.4194"}
# --exif {"device":"iPhone 15","aperture":"f/1.6","location":""}
# Location is intentionally blank by default. GPS writing is disabled in this build;
# keep it as a private descriptive string only unless a later modular provider adds a map/GPS plugin.
