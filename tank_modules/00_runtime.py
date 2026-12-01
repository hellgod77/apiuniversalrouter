#!/usr/bin/env python3
# =============================================================================
# TANK PROXY - ALL IN ONE IMAGE ROUTER
# =============================================================================
# - OpenAI-compatible image and audio routes plus health/model discovery.
# - URI slug isolates caller selection: /wavespeed/... only hits Wavespeed logic.
# - Shared OpenAI-compatible ingest is common, but provider conversion is isolated.
# - Normal pipeline: OpenAI client fields + locked geometry, translated by provider.
# - --{...} is a final provider-field overlay after normal translation.
# - --{{...}} is the pure provider payload; it disables automatic fields.
# - Malformed prompt JSON fails locally before provider submission.
# - No hardcoded output dimensions. Client must provide width/height or size.
# - No input resize, canvas changes, or recompression before provider transport.
# - Run target: python3 image.py, uvicorn "image:app", localhost port 7555.
# =============================================================================

import asyncio
import base64
import concurrent.futures
import hashlib
import importlib.util
import inspect
import io
import json
import logging
import math
import os
import re
import socket
import subprocess
import sys
import time
import traceback
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import parse_qsl, unquote_plus, urlencode, urlsplit


def install_missing_runtime_packages():
    """Install only missing runtime dependencies before third-party imports."""
    if os.environ.get("TANK_AUTO_INSTALL", "1").strip().lower() in ("0", "false", "no", "off"):
        return
    required = {
        "requests": "requests",
        "wavespeed": "wavespeed",
        "fastapi": "fastapi",
        "PIL": "pillow",
        "uvicorn": "uvicorn",
        "replicate": "replicate",
        "huggingface_hub": "huggingface_hub",
        "openai": "openai",
        "anyio": "anyio",
        "cryptography": "cryptography",
        "httpx": "httpx",
        "multipart": "python-multipart",
        "psutil": "psutil",
    }
    missing = [package for module, package in required.items() if importlib.util.find_spec(module) is None]
    if not missing:
        return
    print(f"Tank proxy: installing missing Python packages: {', '.join(missing)}", flush=True)
    subprocess.check_call([sys.executable, "-m", "pip", "install", "--disable-pip-version-check", *missing])


install_missing_runtime_packages()

import httpx
import requests
import wavespeed
from fastapi import FastAPI, Request
from fastapi.responses import HTMLResponse, JSONResponse, Response
from huggingface_hub import HfApi, InferenceClient
from openai import OpenAI
from PIL import Image, PngImagePlugin
from uvicorn.middleware.proxy_headers import ProxyHeadersMiddleware

import dashboard as tank_dashboard
from control_plane import control_plane as tank_control_plane
from image_core import (
    CORE_GEOMETRY_VERSION,
    fit_float_ratio_to_area,
    fit_exact_ratio_to_limits,
    fit_ratio_to_area,
    fit_ratio_to_client_max,
    mp_override_pixel_budget,
    nearest_standard_aspect_ratio,
    size_tier_edge,
    target_aspect_code_from_source,
)

try:
    import replicate
    from replicate.exceptions import ReplicateError
except Exception:
    replicate = None
    ReplicateError = Exception


