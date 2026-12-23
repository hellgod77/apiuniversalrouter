"""Validated, database-backed operational UI settings. No credentials."""
import json
import os

SCHEMA = {
    "image_output_profiles": {"group":"Image processing", "label":"Image processing presets", "type":"profiles", "default":[]},
    "default_image_output_profile": {"group":"Image processing", "label":"Default preset for image requests", "type":"preset", "default":""},
    "technical_repair_enabled": {"group":"AI repair", "label":"Enable technical repair globally (including passthrough)", "type":"boolean", "default":False},
    "repair_preflight_attempts": {"group":"AI repair", "label":"Schema checks per repair", "type":"number", "min":1, "max":6, "default":2},
    "repair_schema_background": {"group":"AI repair", "label":"Continue schema checks after returning a retry message", "type":"boolean", "default":True},
    "repair_prompt_rewrite": {"group":"AI repair", "label":"Rewrite prompts before submission where technical repair is enabled", "type":"boolean", "default":False},
    "key_usage_limits_enabled": {"group":"Abuse prevention", "label":"Enforce configured API key limits",
                                 "type":"boolean", "default":True},
    "imb_output_fit": {"group":"Image metadata", "label":"Match delivered image to the IMB target",
                       "type":"select", "choices":["off","pillow","endpoint"], "default":"off"},
    "imb_upscale_endpoint": {"group":"Image metadata", "label":"Local or remote upscale URL (multipart image, width, height)",
                              "type":"url", "default":""},
    "image_metadata_block_enabled": {"group":"Image metadata", "label":"Include factual JSON image metadata on edits", "type":"boolean", "default":True},
    "output_mode": {"group":"Output", "label":"Output format", "type":"select", "choices":["passthrough","auto","webp","jpeg","png"], "default":"passthrough"},
    "client_image_return_mode": {"group":"Client delivery", "label":"Default image response", "type":"select", "choices":["both","quad","base64","url","provider"], "default":"both"},
    "client_image_return_order": {"group":"Client delivery", "label":"When sending both, put first", "type":"select", "choices":["base64_first","url_first"], "default":"base64_first"},
    "image_rate_limit_count": {"group":"Abuse prevention", "label":"Media outputs per IP (0 disables)", "type":"number", "min":0, "max":1000, "default":4},
    "media_window_minutes": {"group":"Abuse prevention", "label":"Media counting window (minutes)", "type":"number", "min":1, "max":1440, "default":5},
    "api_rate_limit_count": {"group":"Abuse prevention", "label":"All API requests per account (0 disables)", "type":"number", "min":0, "max":10000, "default":120},
    "api_rate_limit_window_seconds": {"group":"Abuse prevention", "label":"All API request window (seconds)", "type":"number", "min":1, "max":86400, "default":60},
    "result_readback_seconds": {"group":"Delivery","label":"Temporary Tank image access (seconds)","type":"number","min":60,"max":86400,"default":600},
    "image_client_wait_seconds": {"group":"Delivery", "label":"Native image response deadline (seconds, 0 disables)", "type":"number", "min":0, "max":3600, "default":100},
    "provider_timeout_seconds": {"group":"Delivery", "label":"Provider deadline (seconds)", "type":"number", "min":60, "max":7200, "default":900},
    "poll_interval_seconds": {"group":"Delivery", "label":"Poll interval (seconds)", "type":"number", "min":0.25, "max":60, "default":2},
    "media_download_timeout_seconds": {"group":"Delivery", "label":"Media download timeout (seconds)", "type":"number", "min":30, "max":900, "default":180},
    "media_download_retries": {"group":"Delivery", "label":"Media download attempts (never regenerates)", "type":"number", "min":1, "max":5, "default":3},
    "return_format_order": {"group":"Output", "label":"Client format preference order", "type":"text", "default":"webp,png,jpeg"},
    "return_quality": {"group":"Output", "label":"Client image quality", "type":"number", "min":1, "max":100, "default":95},
    "return_webp_lossless": {"group":"Output", "label":"Lossless WebP", "type":"boolean", "default":False},
    "return_webp_method": {"group":"Output", "label":"WebP compression effort (0 fastest)", "type":"number", "min":0, "max":6, "default":4},
    "image_url_ttl_seconds": {"group":"Output", "label":"Output link lifetime (seconds)", "type":"number", "min":60, "max":2592000, "default":2592000},
    "prompt_extraction_variables": {"group":"Prompt handling", "label":"Prompt extraction variables (JSON array; default only reads aspect_ratio)", "type":"textarea", "default":"[\"aspect_ratio\"]"},
    "prompt_extraction_rules": {"group":"Prompt handling", "label":"Custom extraction rules", "type":"rules", "default":"[]"},
    "auto_edit_route": {"group":"Image routing", "label":"Send generations with source images to edits", "type":"boolean", "default":True},
    "image_contract_repair": {"group":"Image routing", "label":"Repair and remember validated Tank image inputs", "type":"boolean", "default":False},
    "image_route_fallback": {"group":"Image routing", "label":"Try a configured image fallback when preflight fails", "type":"boolean", "default":False},
    "image_route_attempts": {"group":"Image routing", "label":"Maximum compatible routes to check", "type":"number", "min":1, "max":6, "default":2},
    "prompt_enhancement_enabled": {"group":"Prompt handling", "label":"Enable internal AI prompt rewriting", "type":"boolean", "default":False},
    "prompt_enhancement_models": {"group":"Prompt handling", "label":"Allowed model IDs for internal prompt rewriting (comma or newline separated; * means all)", "type":"textarea", "default":""},
    "image_prompt_vision": {"group":"Prompt handling", "label":"Let the Internal LLM see the source image when enhancing Tank prompts", "type":"boolean", "default":False},
    "prompt_rewrite_instruction": {"group":"Prompt handling", "label":"System-wide AI prompt rewrite instructions", "type":"textarea", "default":""},
}
ENV = {
    "provider_timeout_seconds":"TANK_PROVIDER_TIMEOUT_SECONDS", "poll_interval_seconds":"TANK_PROVIDER_POLL_INTERVAL_SECONDS",
    "media_download_timeout_seconds":"TANK_URL_TO_B64_TIMEOUT_SECONDS", "media_download_retries":"TANK_URL_TO_B64_RETRIES",
    "return_format_order":"TANK_RETURN_FORMAT_ORDER", "return_quality":"TANK_RETURN_IMAGE_QUALITY",
    "client_image_return_mode":"TANK_CLIENT_IMAGE_RETURN_MODE", "client_image_return_order":"TANK_CLIENT_IMAGE_RETURN_ORDER",
    "return_webp_lossless":"TANK_RETURN_WEBP_LOSSLESS", "return_webp_method":"TANK_RETURN_WEBP_METHOD",
    "return_conversion_enabled":"TANK_RETURN_FORMAT_NORMALIZER", "image_url_ttl_seconds":"TANK_IMAGE_URL_TTL_SECONDS",
}
def validate(payload, schema=SCHEMA):
    result = {}
    for name, value in payload.items():
        if name not in schema:
            raise ValueError("Unknown setting: " + name)
        spec = schema[name]
        if spec["type"] == "select":
            if value not in spec["choices"]:
                raise ValueError("Invalid " + name)
        elif spec["type"] == "boolean":
            if not isinstance(value, bool):
                raise ValueError(name + " must be true or false")
        elif spec["type"] == "number":
            if isinstance(value, bool):
                raise ValueError(name + " must be numeric")
            value = float(value)
            if not spec["min"] <= value <= spec["max"]:
                raise ValueError(name + " is outside its allowed range")
            if name != "poll_interval_seconds":
                value = int(value)
        elif spec["type"] == "profiles":
            from image_output_profiles import validated_profiles
            value = validated_profiles(value)
        elif spec["type"] == "preset":
            import re
            value = str(value or "").strip()
            if value and not re.fullmatch(r"[a-z0-9][a-z0-9_-]{0,47}",value):
                raise ValueError("Choose a saved image preset.")
        elif name == "imb_upscale_endpoint":
            from urllib.parse import urlsplit
            value = str(value or "").strip()
            if value:
                parts = urlsplit(value)
                if (parts.scheme not in {"https","http"} or not parts.hostname
                        or parts.username or parts.password or parts.query or parts.fragment):
                    raise ValueError("Enter an HTTP(S) upscale URL without credentials, a query string, or a fragment.")
        elif name == "prompt_extraction_rules":
            from prompt_rules import validate_rules
            value=json.dumps(validate_rules(value),separators=(",",":"))
        elif name == "prompt_extraction_variables":
            allowed = {"aspect_ratio", "megapixels", "resolution", "match", "imb", "metadata", "exif"}
            try:
                fields = json.loads(str(value or "[]"))
            except (TypeError, ValueError) as exc:
                raise ValueError("Prompt extraction variables must be a JSON array.") from exc
            if not isinstance(fields, list) or any(not isinstance(item, str) for item in fields):
                raise ValueError("Prompt extraction variables must be a JSON array of field names.")
            fields = list(dict.fromkeys(item.strip().lower() for item in fields))
            unknown = sorted(set(fields) - allowed)
            if unknown:
                raise ValueError("Unsupported prompt extraction variable: " + ", ".join(unknown))
            value = json.dumps(fields, separators=(",", ":"))
        elif spec["type"] == "textarea":
            value = str(value or "")
            if len(value) > 12000:
                raise ValueError(name + " must be 12000 characters or fewer")
        elif name == "return_format_order":
            parts = [p.strip().lower() for p in str(value).split(",") if p.strip()]
            if not parts or len(parts) != len(set(parts)) or any(p not in {"png","webp","jpeg"} for p in parts):
                raise ValueError("Format order must contain unique png, webp, jpeg values")
            value = ",".join(parts)
        result[name] = value
    return result

def initial_values(schema=SCHEMA):
    result = {}
    for name, spec in schema.items():
        value = os.environ.get(ENV.get(name, ""), spec["default"])
        if spec["type"] == "boolean" and not isinstance(value, bool):
            value = str(value).lower() in {"1","true","yes","on"}
        try:
            result.update(validate({name:value}, schema))
        except (ValueError, TypeError):
            result[name] = spec["default"]
    return result
