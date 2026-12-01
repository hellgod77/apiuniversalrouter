"""Constrained provider-extension file management for administrators."""

from __future__ import annotations

import json
import os
import time
from pathlib import Path
from typing import Any, Dict, List, Tuple


ALLOWED_SUFFIXES = {".py", ".json", ".md", ".txt"}


class ModuleManager:
    def __init__(self, base_dir: Path):
        self.base_dir = Path(base_dir).resolve()
        self.roots = {
            "providers": (self.base_dir / "providers" / "custom").resolve(),
            "extensions": (self.base_dir / "extensions").resolve(),
        }
        for root in self.roots.values():
            root.mkdir(parents=True, exist_ok=True)
        self.backup_dir = self.base_dir / "runtime" / "module-backups"
        self.backup_dir.mkdir(parents=True, exist_ok=True)

    def resolve(self, area: str, relative: str) -> Tuple[Path, Path]:
        if area not in self.roots:
            raise ValueError("Module area must be providers or extensions.")
        root = self.roots[area]
        relative_path = Path(str(relative or "").replace("\\", "/"))
        if relative_path.is_absolute() or ".." in relative_path.parts:
            raise ValueError("Module path must stay inside its managed area.")
        path = (root / relative_path).resolve()
        if root != path and root not in path.parents:
            raise ValueError("Module path escapes its managed area.")
        if path.suffix.lower() not in ALLOWED_SUFFIXES:
            raise ValueError("Only .py, .json, .md, and .txt files are supported.")
        return root, path

    def list(self) -> List[Dict[str, Any]]:
        result = []
        for area, root in self.roots.items():
            for path in sorted(root.rglob("*")):
                if not path.is_file() or path.suffix.lower() not in ALLOWED_SUFFIXES:
                    continue
                stat = path.stat()
                result.append(
                    {
                        "area": area,
                        "path": path.relative_to(root).as_posix(),
                        "size": stat.st_size,
                        "updated_at": stat.st_mtime,
                    }
                )
        return result

    def read(self, area: str, relative: str) -> Dict[str, Any]:
        _, path = self.resolve(area, relative)
        if not path.exists():
            raise KeyError("Managed module file not found.")
        return {
            "area": area,
            "path": path.name if path.parent == self.roots[area] else path.relative_to(self.roots[area]).as_posix(),
            "content": path.read_text(encoding="utf-8"),
            "updated_at": path.stat().st_mtime,
        }

    def write(self, area: str, relative: str, content: str) -> Dict[str, Any]:
        root, path = self.resolve(area, relative)
        text = str(content or "")
        if len(text.encode("utf-8")) > 2_000_000:
            raise ValueError("Managed module files are limited to 2 MB.")
        if path.suffix.lower() == ".py":
            compile(text, str(path), "exec")
        elif path.suffix.lower() == ".json":
            json.loads(text)
        path.parent.mkdir(parents=True, exist_ok=True)
        if path.exists():
            stamp = time.strftime("%Y%m%d-%H%M%S", time.gmtime())
            safe_name = path.relative_to(root).as_posix().replace("/", "__")
            backup = self.backup_dir / f"{area}__{safe_name}.{stamp}.bak"
            backup.write_bytes(path.read_bytes())
        temporary = path.with_suffix(path.suffix + ".tmp")
        temporary.write_text(text, encoding="utf-8", newline="\n")
        temporary.replace(path)
        return self.read(area, path.relative_to(root).as_posix())

    def delete(self, area: str, relative: str) -> None:
        root, path = self.resolve(area, relative)
        if not path.exists():
            return
        stamp = time.strftime("%Y%m%d-%H%M%S", time.gmtime())
        safe_name = path.relative_to(root).as_posix().replace("/", "__")
        backup = self.backup_dir / f"{area}__{safe_name}.{stamp}.deleted"
        backup.write_bytes(path.read_bytes())
        path.unlink()
