#!/usr/bin/env python3
"""Minimal supervisor that lets the v15 admin console restart the proxy."""

from __future__ import annotations

import os
import signal
import subprocess
import sys
import time
from pathlib import Path


BASE_DIR = Path(__file__).resolve().parent
STOPPING = False
CHILD = None


def parse_bool(value: str, default: bool = False) -> bool:
    if value is None:
        return default
    return str(value).strip().lower() not in ("", "0", "false", "no", "off")


def ensure_pip_available() -> bool:
    """Make the launcher fail clearly when the host Python lacks pip."""
    probe = [sys.executable, "-m", "pip", "--version"]
    try:
        subprocess.run(probe, cwd=str(BASE_DIR), check=True,
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        return True
    except (OSError, subprocess.SubprocessError):
        pass

    # Some Python installations ship ensurepip even when pip was not enabled.
    try:
        subprocess.run(
            [sys.executable, "-m", "ensurepip", "--upgrade"],
            cwd=str(BASE_DIR), check=True, timeout=120,
        )
    except (OSError, subprocess.SubprocessError):
        return False

    try:
        subprocess.run(probe, cwd=str(BASE_DIR), check=True,
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        return True
    except (OSError, subprocess.SubprocessError):
        return False


def sync_requirements() -> None:
    """Refresh declared runtime dependencies once before proxy supervision."""
    if not parse_bool(os.environ.get("TANK_PIP_SYNC", "1"), True):
        print("Tank launcher: dependency sync disabled by TANK_PIP_SYNC.", flush=True)
        return

    requirements = BASE_DIR / "requirements.txt"
    if not requirements.is_file():
        raise RuntimeError(f"Tank launcher: requirements file is missing: {requirements}")

    if not ensure_pip_available():
        raise RuntimeError(
            "Tank launcher: pip is unavailable for the selected Python interpreter. "
            "On Debian/Ubuntu install it once with: "
            "apt-get update && apt-get install -y python3-pip python3-venv"
        )

    timeout_seconds = max(30, int(os.environ.get("TANK_PIP_SYNC_TIMEOUT_SECONDS", "900")))
    command = [
        sys.executable, "-m", "pip", "install", "--upgrade",
        "--disable-pip-version-check", "-r", str(requirements),
    ]
    print("Tank launcher: synchronizing declared Python dependencies.", flush=True)
    try:
        subprocess.run(command, cwd=str(BASE_DIR), check=True, timeout=timeout_seconds)
    except (OSError, subprocess.SubprocessError) as exc:
        if parse_bool(os.environ.get("TANK_PIP_SYNC_STRICT", "0"), False):
            raise RuntimeError(f"Tank launcher: dependency sync failed: {exc}") from exc
        print(
            "Tank launcher: dependency sync failed; starting with the existing environment. "
            "Set TANK_PIP_SYNC_STRICT=1 to make this fatal. "
            f"error={exc}",
            flush=True,
        )


def stop(signum=None, frame=None):
    global STOPPING
    STOPPING = True
    if CHILD and CHILD.poll() is None:
        CHILD.terminate()


def main() -> int:
    global CHILD
    signal.signal(signal.SIGINT, stop)
    signal.signal(signal.SIGTERM, stop)
    sync_requirements()
    restart_delay = 1.0
    while not STOPPING:
        environment = os.environ.copy()
        environment["TANK_LAUNCHED"] = "1"
        CHILD = subprocess.Popen(
            [sys.executable, str(BASE_DIR / "image.py")],
            cwd=str(BASE_DIR),
            env=environment,
        )
        exit_code = CHILD.wait()
        CHILD = None
        if STOPPING:
            return 0
        if exit_code == 75:
            restart_delay = 0.25
        else:
            restart_delay = min(15.0, restart_delay * 1.8)
        print(
            f"Tank launcher: child exited code={exit_code}; restarting in {restart_delay:.2f}s",
            flush=True,
        )
        time.sleep(restart_delay)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
