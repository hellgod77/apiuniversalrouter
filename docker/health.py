"""Probe the local ASGI endpoint without a proxy, login or inference."""
import json
import os
from pathlib import Path
from urllib.request import ProxyHandler, build_opener

port = int(os.environ.get("PORT", "8766"))
host = os.environ.get("TANK_BIND_IPV4", "0.0.0.0")
if host == "0.0.0.0":
    host = "127.0.0.1"
elif not host:
    v6 = os.environ.get("TANK_BIND_IPV6", "::")
    host = "[::1]" if v6 == "::" else f"[{v6}]"
release = json.loads((Path(__file__).resolve().parents[1]/"RELEASE.json").read_text())["release"]
from urllib.parse import quote
base = os.environ.get("TANK_BASE_PATH", "").strip("/")
base = "/" + quote(base, safe="/") if base else ""
with build_opener(ProxyHandler({})).open(f"http://{host}:{port}{base}/health", timeout=4) as res:
    data = json.load(res)
if not data.get("ok") or data.get("version") != release:
    raise SystemExit("Router version or health mismatch")
print("Ready", release)
