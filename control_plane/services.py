"""Install, start, stop, and inspect the fixed local audio services."""

from __future__ import annotations

import json
import ast
import socket
import threading
import logging
import os
import shutil
import subprocess
import sys
import time
import urllib.error
from urllib.parse import urlparse
import urllib.request
import venv
from pathlib import Path
from typing import Any, Dict, List

import psutil

from .database import ControlDatabase


EDGE_TTS_REPOSITORY = "https://github.com/travisvn/openai-edge-tts"


def _venv_python(path: Path) -> Path:
    windows = path / "Scripts" / "python.exe"
    return windows if windows.exists() else path / "bin" / "python"


class LocalServiceManager:
    def __init__(self, base_dir: Path, database: ControlDatabase):
        self.base_dir = Path(base_dir).resolve()
        self.database = database
        self._lifecycle_lock = threading.RLock()
        self.runtime_dir = Path(os.environ.get("TANK_LOCAL_SERVICE_RUNTIME_ROOT") or (self.base_dir / "runtime" / "services"))
        self.runtime_dir.mkdir(parents=True, exist_ok=True)
        self.log_dir = Path(os.environ.get("TANK_LOCAL_SERVICE_LOG_ROOT") or (self.base_dir / "runtime" / "logs"))
        self.log_dir.mkdir(parents=True, exist_ok=True)

    def _paths(self, slug: str) -> Dict[str, Path]:
        root = self.runtime_dir / slug
        return {
            "root": root,
            "venv": root / ".venv",
            "log": self.log_dir / f"{slug}.log",
        }

    @staticmethod
    def _port_available(port: int) -> bool:
        probe = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        try:
            probe.bind(("127.0.0.1", int(port)))
            return True
        except OSError:
            return False
        finally:
            probe.close()

    def _allocate_port(self, service: Dict[str, Any]) -> int:
        config = dict(service.get("config") or {})
        try:
            preferred = int(config.get("port") or urlparse(str(service.get("base_url") or "")).port or 0)
        except ValueError:
            preferred = 0
        if preferred and self._port_available(preferred):
            return preferred
        # Keep secondary engines on loopback and allocate from an ephemeral range.
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
            probe.bind(("127.0.0.1", 0))
            allocated = int(probe.getsockname()[1])
        config["port"] = allocated
        base = str(service.get("base_url") or "http://127.0.0.1/v1")
        path = "/v1" if base.rstrip("/").endswith("/v1") else ""
        self.database.update_local_service(
            service["slug"], config_json=json.dumps(config),
            base_url=f"http://127.0.0.1:{allocated}{path}",
        )
        return allocated

    def gateway_connection(self, slug: str) -> Dict[str, Any]:
        """Reuse this managed engine's own credential, never a caller's router key."""
        service = self.database.local_service(slug)
        if service["kind"] != "edge_tts" or (service.get("config") or {}).get("api_key"):
            return service
        source = self._paths(slug)["root"] / "source"
        key = ""
        try:
            process = psutil.Process(int(service.get("pid") or 0))
            if source.resolve() in Path(process.cwd()).resolve().parents or Path(process.cwd()).resolve()==source.resolve():
                key = process.environ().get("API_KEY", "")
        except (psutil.Error, ValueError, OSError):
            pass
        if not key and (source / ".env").is_file():
            for line in (source / ".env").read_text(encoding="utf-8").splitlines():
                name, sep, value = line.partition("=")
                if sep and name.strip() == "API_KEY": key = value.strip().strip("\"'")
        if not key and (source / "app" / "config.py").is_file():
            try:
                tree = ast.parse((source / "app" / "config.py").read_text(encoding="utf-8"))
                for node in tree.body:
                    if isinstance(node, ast.Assign) and any(isinstance(t, ast.Name) and t.id=="DEFAULT_CONFIGS" for t in node.targets):
                        key = ast.literal_eval(node.value).get("API_KEY", "")
            except (ValueError, SyntaxError):
                pass
        return {**service, "api_key": key}

    def _managed_process(self, service):
        """Do not mistake an unrelated process with a recycled PID for a service."""
        if not service.get("pid"):
            return None
        try:
            proc = psutil.Process(int(service["pid"]))
            if not proc.is_running() or proc.status() == psutil.STATUS_ZOMBIE:
                return None
            args = proc.cmdline()
            paths = self._paths(service["slug"])
            expected = _venv_python(paths["venv"])
            if len(args) < 2 or os.path.normcase(os.path.abspath(args[0])) != os.path.normcase(os.path.abspath(expected)):
                return None
            if service["kind"] == "edge_tts":
                if Path(proc.cwd()).resolve() != (paths["root"] / "source").resolve() or Path(args[1]) != Path("app/server.py"):
                    return None
            elif service["kind"] == "whisper":
                if Path(args[1]).name != "whisper_service.py" or Path(args[1]).parent.name != "services":
                    return None
            else:
                return None
            return proc
        except (TypeError, ValueError, psutil.Error, OSError):
            return None

    def restore_running(self):
        """Restore only installed, explicitly started native services."""
        log = logging.getLogger(__name__)
        with self._lifecycle_lock:
            for row in self.database.local_services():
                if not row.get("installed") or row.get("desired_state") != "running":
                    continue
                slug = row.get("slug")
                if slug not in ("local-edge-tts", "local-whisper"):
                    continue
                try:
                    self.start(slug)
                    log.info("Restored managed audio service %s", slug)
                except Exception as exc:
                    # One unavailable optional engine must not take down the core.
                    log.warning("Could not resume %s (%s). Check the engine log.", slug, type(exc).__name__)
                    self.database.update_local_service(slug, last_status="start_failed",
                        last_error="Could not resume this engine. Check its log and start it again.",
                        desired_state="running")

    @staticmethod
    def _health_url(base_url: str) -> str:
        base = str(base_url or "").rstrip("/")
        if base.endswith("/v1"):
            return base[:-3] + "/health"
        return base + "/health"

    def _health(self, base_url: str) -> Dict[str, Any]:
        started = time.perf_counter()
        candidates = [self._health_url(base_url), str(base_url).rstrip("/") + "/models"]
        last_error = ""
        for url in candidates:
            try:
                with urllib.request.urlopen(url, timeout=2.5) as response:
                    body = response.read(4096).decode("utf-8", "replace")
                    return {
                        "online": 200 <= int(response.status) < 500,
                        "status_code": int(response.status),
                        "latency_ms": round((time.perf_counter() - started) * 1000, 2),
                        "url": url,
                        "detail": body[:500],
                    }
            except (OSError, urllib.error.URLError, TimeoutError) as exc:
                last_error = str(exc)
        return {
            "online": False,
            "status_code": 0,
            "latency_ms": round((time.perf_counter() - started) * 1000, 2),
            "url": candidates[0],
            "detail": last_error,
        }

    def list(self, check_health: bool = True) -> List[Dict[str, Any]]:
        result = []
        for service in self.database.local_services():
            paths = self._paths(service["slug"])
            process_running = self._managed_process(service) is not None
            service["process_running"] = process_running
            service["runtime_path"] = str(paths["root"])
            service["log_path"] = str(paths["log"])
            if check_health and process_running:
                service["health"] = self._health(service["base_url"])
            else:
                service["health"] = {"online": process_running}
            status = "online" if service["health"].get("online") else "stopped"
            if process_running and status != "online":
                status = "starting"
            if check_health and service.get("last_status") != status:
                self.database.update_local_service(service["slug"], last_status=status)
            service["last_status"] = status
            result.append(service)
        return result

    def install(self, slug: str) -> Dict[str, Any]:
        service = self.database.local_service(slug)
        paths = self._paths(slug)
        paths["root"].mkdir(parents=True, exist_ok=True)
        try:
            if service["kind"] == "edge_tts":
                self._install_edge_tts(paths)
            elif service["kind"] == "whisper":
                self._install_whisper(paths)
            else:
                raise ValueError(f"No fixed installer exists for service kind '{service['kind']}'.")
            return self.database.update_local_service(
                slug, installed=1, last_status="installed", last_error=""
            )
        except Exception as exc:
            self.database.update_local_service(
                slug, installed=0, last_status="install_failed", last_error=str(exc)[:4000]
            )
            raise

    def _install_edge_tts(self, paths: Dict[str, Path]) -> None:
        source_dir = paths["root"] / "source"
        if not source_dir.exists():
            subprocess.check_call(
                ["git", "clone", "--depth", "1", EDGE_TTS_REPOSITORY, str(source_dir)]
            )
        if not _venv_python(paths["venv"]).exists():
            venv.EnvBuilder(with_pip=True, clear=False).create(paths["venv"])
        python = _venv_python(paths["venv"])
        requirements = source_dir / "requirements.txt"
        if not requirements.exists():
            raise RuntimeError("openai-edge-tts requirements.txt was not found after checkout.")
        subprocess.check_call(
            [str(python), "-m", "pip", "install", "--disable-pip-version-check", "-r", str(requirements)]
        )

    def _install_whisper(self, paths: Dict[str, Path]) -> None:
        if not _venv_python(paths["venv"]).exists():
            venv.EnvBuilder(with_pip=True, clear=False).create(paths["venv"])
        python = _venv_python(paths["venv"])
        requirements = self.base_dir / "services" / "whisper-requirements.txt"
        if not requirements.exists():
            raise RuntimeError("Bundled Whisper requirements file is missing.")
        subprocess.check_call(
            [str(python), "-m", "pip", "install", "--disable-pip-version-check", "-r", str(requirements)]
        )

    def start(self, slug: str) -> Dict[str, Any]:
        with self._lifecycle_lock:
            return self._start(slug)

    def _start(self, slug: str) -> Dict[str, Any]:
        service = self.database.local_service(slug)
        if self._managed_process(service) is not None:
            return service
        paths = self._paths(slug)
        python = _venv_python(paths["venv"])
        if not python.exists():
            raise RuntimeError(f"{service['display_name']} is not installed. Run Install first.")
        config = dict(service.get("config") or {})
        port = self._allocate_port(service)
        environment = os.environ.copy()
        if service["kind"] == "edge_tts":
            source_dir = paths["root"] / "source"
            command = [str(python), "app/server.py"]
            workdir = source_dir
            environment["PORT"] = str(port)
        elif service["kind"] == "whisper":
            command = [str(python), str(self.base_dir / "services" / "whisper_service.py")]
            workdir = self.base_dir
            environment.update(
                {
                    "TANK_WHISPER_PORT": str(port),
                    "TANK_WHISPER_HOST": "127.0.0.1",
                    "TANK_WHISPER_MODEL": str(config.get("model", "small.en")),
                    "TANK_WHISPER_DEVICE": str(config.get("device", "cpu")),
                    "TANK_WHISPER_COMPUTE_TYPE": str(config.get("compute_type", "int8")),
                }
            )
        else:
            raise ValueError(f"No start command exists for service kind '{service['kind']}'.")

        log_handle = paths["log"].open("ab", buffering=0)
        popen_kwargs: Dict[str, Any] = {
            "cwd": str(workdir),
            "env": environment,
            "stdin": subprocess.DEVNULL,
            "stdout": log_handle,
            "stderr": subprocess.STDOUT,
        }
        if os.name == "nt":
            popen_kwargs["creationflags"] = subprocess.CREATE_NO_WINDOW | subprocess.CREATE_NEW_PROCESS_GROUP
        else:
            popen_kwargs["start_new_session"] = True
        process = subprocess.Popen(command, **popen_kwargs)
        log_handle.close()
        self.database.update_local_service(
            slug, desired_state="running", pid=int(process.pid), last_status="starting", last_error=""
        )
        time.sleep(0.25)
        if process.poll() is not None:
            error = self.tail_log(slug, 30)
            self.database.update_local_service(
                slug, desired_state="stopped", pid=None, last_status="start_failed", last_error=error
            )
            raise RuntimeError(f"{service['display_name']} exited during startup. {error}")
        return self.database.local_service(slug)

    def stop(self, slug: str) -> Dict[str, Any]:
        with self._lifecycle_lock:
            return self._stop(slug)

    def _stop(self, slug: str) -> Dict[str, Any]:
        service = self.database.local_service(slug)
        process = self._managed_process(service)
        if process is not None:
            children = process.children(recursive=True)
            for child in children:
                try:
                    child.terminate()
                except psutil.Error:
                    pass
            try:
                process.terminate()
            except psutil.Error:
                pass
            _, alive = psutil.wait_procs([process, *children], timeout=8)
            for remaining in alive:
                try:
                    remaining.kill()
                except psutil.Error:
                    pass
        return self.database.update_local_service(
            slug, desired_state="stopped", pid=None, last_status="stopped", last_error=""
        )

    def configure(self, slug: str, payload: Dict[str, Any]) -> Dict[str, Any]:
        service = self.database.local_service(slug)
        config = dict(service.get("config") or {})
        supplied = payload.get("config") or {}
        if not isinstance(supplied, dict):
            raise ValueError("Service config must be an object.")
        config.update(supplied)
        base_url = str(payload.get("base_url", service["base_url"])).strip().rstrip("/")
        return self.database.update_local_service(
            slug, base_url=base_url, config_json=json.dumps(config, separators=(",", ":"), sort_keys=True)
        )

    def tail_log(self, slug: str, lines: int = 200) -> str:
        path = self._paths(slug)["log"]
        if not path.exists():
            return ""
        with path.open("rb") as handle:
            handle.seek(0, os.SEEK_END)
            size = handle.tell()
            handle.seek(max(0, size - 256000), os.SEEK_SET)
            text = handle.read().decode("utf-8", "replace")
        return "\n".join(text.splitlines()[-max(1, min(2000, int(lines))):])
