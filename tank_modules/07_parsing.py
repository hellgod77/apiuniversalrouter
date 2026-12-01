# =============================================================================
# BASIC PARSING
# =============================================================================
def normalize_dim(value):
    try:
        if value is None:
            return None
        if isinstance(value, str) and value.strip().lower() == "auto":
            return None
        return int(value)
    except Exception:
        return None


def parse_resolution_parts(value):
    if not value:
        return None, None, None
    text = str(value).strip()
    if text.lower() == "auto":
        return None, None, None
    single_edge = re.match(r"^(\d+)$", text)
    if single_edge:
        edge = int(single_edge.group(1))
        return edge, edge, "x"
    match = re.match(r"^(\d+)\s*([xX*])\s*(\d+)$", text)
    if not match:
        return None, None, None
    try:
        delimiter = "x" if match.group(2).lower() == "x" else "*"
        return int(match.group(1)), int(match.group(3)), delimiter
    except Exception:
        return None, None, None


def parse_resolution_value(value):
    w, h, _delimiter = parse_resolution_parts(value)
    return w, h


def parse_resolution_delimiter(value):
    _w, _h, delimiter = parse_resolution_parts(value)
    return delimiter


def format_geometry_size(width, height, delimiter="*"):
    delimiter = "x" if str(delimiter).lower() == "x" else "*"
    try:
        return f"{int(width)}{delimiter}{int(height)}"
    except Exception:
        return ""


def ratio_pair(value):
    if not value or ":" not in str(value):
        return None
    try:
        aw, ah = str(value).split(":", 1)
        aw = int(float(aw))
        ah = int(float(ah))
        if aw > 0 and ah > 0:
            common = math.gcd(aw, ah)
            return aw // common, ah // common
    except Exception:
        return None
    return None


def ratio_string_from_dims(width, height):
    w = max(1, int(round(float(width))))
    h = max(1, int(round(float(height))))
    common = math.gcd(w, h)
    return f"{w // common}:{h // common}"


def ratio_float_from_string(value):
    pair = ratio_pair(value)
    if not pair:
        return None
    return float(pair[0]) / max(1.0, float(pair[1]))


# ### LOCKED IMAGE CORE ###
# Provider-independent geometry is imported from image_core.py. Do not place
# provider limits, schema enums, or retry behavior in that file.


def safe_json(value):
    if isinstance(value, (dict, list)):
        return value
    if not isinstance(value, str):
        return None
    try:
        return json.loads(value)
    except Exception:
        return None


def merge_extra(obj):
    parsed = safe_json(obj)
    if isinstance(parsed, dict):
        return parsed
    if isinstance(obj, dict):
        return dict(obj)
    return {}


