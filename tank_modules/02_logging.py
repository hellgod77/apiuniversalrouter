# =============================================================================
# LOGGING AND LOG REDACTION - NOT ROUTING SETTINGS
# =============================================================================
# These regexes only protect logs. They redact API keys and base64 image data so
# image.log keeps field names and structure without storing private images/tokens.
LOG_FORMAT = "%(asctime)s %(levelname)s %(name)s %(message)s"
DATA_URI_LOG_RE = re.compile(r"data:[^;,\s'\"]+;base64,[A-Za-z0-9+/=]+")
KEYED_BASE64_LOG_RE = re.compile(
    r"(?i)(['\"]?(?:b64_json|image_base64|image_b64|base64|images?|input_image|input_images|image_input)"
    r"['\"]?\s*[:=]\s*['\"]?)[A-Za-z0-9+/=]{96,}(['\"]?)"
)
LONG_BASE64_LOG_RE = re.compile(r"(?<![A-Za-z0-9+/=])[A-Za-z0-9+/]{240,}={0,2}(?![A-Za-z0-9+/=])")
KEYED_AUTH_LOG_RE = re.compile(r"(?i)(['\"]?authorization['\"]?\s*[:=]\s*['\"]?)(?:Bearer|Token)?\s*[^,'\"\}\]]+(['\"]?)")
KEYED_SECRET_LOG_RE = re.compile(
    r"(?i)(['\"]?(?:api[_-]?key|api[_-]?token|token|replicate_api_token|wavespeed_api_token|x-tank-dashboard-key|tank_dashboard_admin_key)"
    r"['\"]?\s*[:=]\s*['\"]?)[^,'\"\s}\]]+(['\"]?)"
)
AUTH_SECRET_LOG_RE = re.compile(r"(?i)\b(Bearer|Token)\s+[A-Za-z0-9._~+/=-]+")


def redact_base64_for_log(message):
    text = str(message)
    text = KEYED_AUTH_LOG_RE.sub(r"\1[REDACTED_SECRET]\2", text)
    text = KEYED_SECRET_LOG_RE.sub(r"\1[REDACTED_SECRET]\2", text)
    text = AUTH_SECRET_LOG_RE.sub(r"\1 [REDACTED_SECRET]", text)
    text = DATA_URI_LOG_RE.sub("[REDACTED_BASE64_DATA_URI]", text)
    text = KEYED_BASE64_LOG_RE.sub(r"\1[REDACTED_BASE64]\2", text)
    text = LONG_BASE64_LOG_RE.sub("[REDACTED_BASE64]", text)
    return text


class RedactingFormatter(logging.Formatter):
    def format(self, record):
        original_msg = record.msg
        original_args = record.args
        try:
            record.msg = redact_base64_for_log(record.getMessage())
            record.args = ()
            return super().format(record)
        except Exception:
            record.msg = original_msg
            record.args = original_args
            return super().format(record)
        finally:
            record.msg = original_msg
            record.args = original_args


root_logger = logging.getLogger()
root_logger.handlers.clear()
root_logger.setLevel(logging.DEBUG)

file_handler = logging.FileHandler(str(LOG_PATH), encoding="utf-8")
file_handler.setLevel(logging.DEBUG)
file_handler.setFormatter(RedactingFormatter(LOG_FORMAT))

stream_handler = logging.StreamHandler(sys.stdout)
stream_handler.setLevel(logging.DEBUG)
stream_handler.setFormatter(RedactingFormatter(LOG_FORMAT))

root_logger.addHandler(file_handler)
root_logger.addHandler(stream_handler)

logger = logging.getLogger("tank-allinone")
if RAW_V1_UNREDACTED_ENABLED:
    logger.warning(
        "UNREDACTED PAYLOAD CAPTURE ENABLED path=%s. This file contains plaintext credentials and image bodies.",
        RAW_V1_UNREDACTED_PATH,
    )
logging.getLogger("PIL").setLevel(logging.WARNING)
logging.getLogger("multipart").setLevel(logging.WARNING)
logging.getLogger("python_multipart").setLevel(logging.WARNING)
logging.getLogger("python_multipart.multipart").setLevel(logging.WARNING)
for logger_name in ("uvicorn", "uvicorn.error", "uvicorn.access", "fastapi"):
    named_logger = logging.getLogger(logger_name)
    named_logger.setLevel(logging.DEBUG)
    named_logger.propagate = True


def write_raw_v1_capture(request: Request, body_bytes: bytes, route_hint: str = ""):
    if not RAW_V1_CAPTURE_ENABLED:
        return
    try:
        raw = body_bytes or b""
        entry = {
            "captured_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            "version": VERSION,
            "route_hint": route_hint,
            "method": request.method,
            "path": request.url.path,
            "query": tank_dashboard.safe_query_string(request.url.query),
            "url": str(request.url.replace(query=tank_dashboard.safe_query_string(request.url.query))),
            "headers": tank_dashboard.redact(dict(request.headers)),
            "content_type": request.headers.get("content-type", ""),
            "content_length": len(raw),
            "body": tank_dashboard.redact(
                safe_json(raw.decode("utf-8", errors="replace"))
                if raw else None
            ),
        }
        with RAW_V1_CAPTURE_PATH.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(entry, ensure_ascii=False) + "\n")
        if RAW_V1_UNREDACTED_ENABLED:
            # Detailed diagnostics also keep credential redaction enabled.
            exact_entry = dict(entry)
            with RAW_V1_UNREDACTED_PATH.open("a", encoding="utf-8") as handle:
                handle.write(json.dumps(exact_entry, ensure_ascii=False) + "\n")
            try:
                os.chmod(RAW_V1_UNREDACTED_PATH, 0o600)
            except Exception:
                pass
    except Exception as exc:
        logger.warning("RAW V1 CAPTURE FAILED path=%s error=%s", RAW_V1_CAPTURE_PATH, exc)


