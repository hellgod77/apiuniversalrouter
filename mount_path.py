"""Reverse-proxy mount handling and OpenAI v1 URL aliases."""
import os
import re
from urllib.parse import parse_qsl, urlencode

def normalize_mount(value):
    value = str(value or "").strip().strip("/")
    if not value:
        return ""
    if not re.fullmatch(r"[A-Za-z0-9._~%/-]+", value) or any(p in {".", "..", ""} for p in value.split("/")):
        raise ValueError("Base path must be a URL path, for example /api or /tools/router")
    return "/" + value

def public_mount():
    return normalize_mount(os.environ.get("TANK_PUBLIC_BASE_PATH", os.environ.get("TANK_BASE_PATH", "")))

class MountPathMiddleware:
    """Strip a configured or discoverable reverse-proxy prefix without redirects."""
    MARKERS = ("/api/v15", "/assets/v15", "/agents", "/console")

    def __init__(self, app, base_path=""):
        self.app = app
        self.base_path = normalize_mount(base_path)

    async def __call__(self, scope, receive, send):
        if scope["type"] in {"http", "websocket"}:
            original_path = scope.get("path", "")
            path = original_path
            prefix = ""
            if self.base_path and (path == self.base_path or path.startswith(self.base_path + "/")):
                prefix = self.base_path
                path = path[len(prefix):] or "/"
            else:
                headers = dict(scope.get("headers", ()))
                forwarded = headers.get(b"x-forwarded-prefix", b"").decode("latin-1").split(",", 1)[0].strip()
                forwarded = normalize_mount(forwarded)
                if forwarded and (path == forwarded or path.startswith(forwarded + "/")):
                    prefix = forwarded
                    path = path[len(prefix):] or "/"
                else:
                    matches = [(path.find(marker), marker) for marker in self.MARKERS
                               if path.find(marker) > 0 and
                               (path[path.find(marker):] == marker or path[path.find(marker):].startswith(marker + "/"))]
                    if matches:
                        offset, _ = min(matches)
                        prefix, path = path[:offset], path[offset:]
                    elif path != "/mcp/" and path.count("/") == 2 and path.endswith("/"):
                        # Single-segment mount, e.g. /tank/ -> the console root.
                        prefix, path = path[:-1], "/"
            if path=="/mcp/agent.md":
                path="/agent.md"
            if path == "/api/v1" or path.startswith("/api/v1/"):
                path = path[4:]
            elif re.match(r"^/api/(?:models|audio|embeddings|chat|completions|responses|images|video|videos|decisions|files)(?:/|$)",path):
                path="/v1"+path[4:]
            path={"/v1/images/edit":"/v1/images/edits","/v1/images/generate":"/v1/images/generations",
                  "/v1/chat/completion":"/v1/chat/completions","/v1/response":"/v1/responses"}.get(path,path)
            parts = path.split("/")
            if len(parts) >= 4 and parts[2:4] == ["api", "v1"]:
                del parts[2]
                path = "/".join(parts)
            if path != original_path or prefix:
                scope = dict(scope)
                scope["path"] = path
                scope["raw_path"] = path.encode("utf-8")
                scope["tank_public_base"] = prefix
            if scope["type"] == "http" and re.match(r"^/(?:v1|api/[^/]+/v1|cloud/v1)/",path):
                pairs = parse_qsl(scope.get("query_string",b"").decode("latin-1"),keep_blank_values=True)
                credentials = [(name,value) for name,value in pairs if name.casefold() in {"api_key","tank_key"}]
                if credentials:
                    scope = dict(scope)
                    scope["query_string"] = urlencode([(n,v) for n,v in pairs if n.casefold() not in {"api_key","tank_key"}]).encode()
                    tokens = {value for _,value in credentials}
                    headers = list(scope.get("headers",[]))
                    if not any(name in {b"authorization",b"x-api-key"} and value.strip() for name,value in headers):
                        token = next(iter(tokens)) if len(tokens) == 1 else ""
                        if re.fullmatch(r"tank_sk_[A-Za-z0-9_-]{12,}",token):
                            scope["headers"] = [(k,v) for k,v in headers if k != b"authorization"] + [(b"authorization",("Bearer "+token).encode("ascii"))]
        await self.app(scope, receive, send)
