#!/usr/bin/env python3
"""Tank proxy modular entry point.

Keep this file named ``image.py`` so existing ``image:app`` service definitions
continue to work. Runtime sections execute in one shared namespace to preserve
the locked image contract while allowing provider implementations to live in
independent, hot-reloadable files.
"""

import os
import threading
from pathlib import Path


from sdk_refresh import activate
activate()

MODULE_ROOT = Path(__file__).resolve().parent
MODULE_LAYOUT_VERSION = "v15.6.3-r5.20.26"

# Order is part of the runtime contract. Core files establish shared state;
# provider files add host-specific translation/callers; routes load last.
BASE_MODULE_MANIFEST = (
    ("tank_modules/00_runtime.py", False),
    ("tank_modules/01_settings.py", False),
    ("tank_modules/02_logging.py", False),
    ("tank_modules/03_app.py", False),
    ("providers/00_defaults.py", True),
    ("tank_modules/04_geometry_contract.py", False),
    ("tank_modules/05_openai_contract.py", False),
    ("tank_modules/06_middleware.py", False),
    ("tank_modules/07_parsing.py", False),
    ("tank_modules/08_prompt_controls.py", False),
    ("tank_modules/09_image_io.py", False),
    ("tank_modules/10_request_ingest.py", False),
    ("tank_modules/11_geometry_prompt.py", False),
    ("tank_modules/12_output_normalization.py", False),
    ("tank_modules/13_plan.py", False),
    ("tank_modules/14_provider_common.py", False),
    ("tank_modules/15_audio_common.py", False),
    ("providers/venice.py", True),
    ("providers/huggingface.py", True),
    ("providers/imagerouter.py", True),
    ("providers/wavespeed.py", True),
    ("providers/replicate.py", True),
)

FINAL_MODULE_MANIFEST = (
    ("tank_modules/16_request_execution.py", False),
    ("tank_modules/17_routes.py", False),
)


def _managed_python_manifest(root):
    root.mkdir(parents=True, exist_ok=True)
    return tuple(
        (path.relative_to(MODULE_ROOT).as_posix(), True)
        for path in sorted(root.rglob("*.py"))
        if not path.name.startswith("_")
    )


def _extension_manifest():
    return _managed_python_manifest(MODULE_ROOT / "extensions")


def _custom_provider_manifest():
    return _managed_python_manifest(MODULE_ROOT / "providers" / "custom")


MODULE_MANIFEST = (
    BASE_MODULE_MANIFEST
    + _extension_manifest()
    + _custom_provider_manifest()
    + FINAL_MODULE_MANIFEST
)

_MODULE_RELOAD_LOCK = threading.RLock()
_MODULE_MTIMES = {}
_MODULE_RELOADABLE = {
    relative for relative, reloadable in MODULE_MANIFEST if reloadable
}


def _module_path(relative):
    path = (MODULE_ROOT / relative).resolve()
    if MODULE_ROOT not in path.parents:
        raise RuntimeError(f"Module path escapes build root: {relative}")
    return path


def _execute_module(relative, *, initial=False):
    path = _module_path(relative)
    source = path.read_text(encoding="utf-8")
    code = compile(source, str(path), "exec")
    exec(code, globals(), globals())
    _MODULE_MTIMES[relative] = path.stat().st_mtime_ns
    if not initial and "logger" in globals():
        logger.info(
            "HOT MODULE RELOADED module=%s layout=%s",
            relative,
            MODULE_LAYOUT_VERSION,
        )


def reload_changed_provider_modules():
    """Reload changed provider code before the next provider operation."""
    if os.environ.get("TANK_PROVIDER_HOT_RELOAD", "1").strip().lower() in (
        "0", "false", "no", "off"
    ):
        return []
    global MODULE_MANIFEST, _MODULE_RELOADABLE
    changed = []
    with _MODULE_RELOAD_LOCK:
        discovered_manifest = (
            BASE_MODULE_MANIFEST
            + _extension_manifest()
            + _custom_provider_manifest()
            + FINAL_MODULE_MANIFEST
        )
        if discovered_manifest != MODULE_MANIFEST:
            previous = {name for name, _ in MODULE_MANIFEST}
            MODULE_MANIFEST = discovered_manifest
            _MODULE_RELOADABLE = {
                relative for relative, reloadable in MODULE_MANIFEST if reloadable
            }
            for relative, reloadable in MODULE_MANIFEST:
                if reloadable and relative not in previous:
                    _execute_module(relative)
                    changed.append(relative)
        for relative in MODULE_MANIFEST:
            name = relative[0]
            if name not in _MODULE_RELOADABLE:
                continue
            path = _module_path(name)
            current_mtime = path.stat().st_mtime_ns
            if current_mtime == _MODULE_MTIMES.get(name):
                continue
            _execute_module(name)
            changed.append(name)
    return changed


for _relative, _reloadable in MODULE_MANIFEST:
    _execute_module(_relative, initial=True)

# Outermost: observe the final ASGI send, not an intermediate middleware queue.
app = DeliveryAuditMiddleware(app, record=tank_dashboard.record_delivery, receipts=_receipts)
from mount_path import MountPathMiddleware
app = MountPathMiddleware(app, os.environ.get("TANK_BASE_PATH", ""))
