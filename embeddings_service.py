"""Local, OpenAI-shaped text embedding worker for the 4My model router.

The service intentionally owns one explicit embedding contract.  It does not
fall back to an unrelated remote model, truncate caller input, or claim that
same-width vectors from different models are interchangeable.
"""

from __future__ import annotations

import base64
import logging
import math
import os
import struct
import threading
from pathlib import Path
from typing import Any, Dict, List


class EmbeddingServiceError(RuntimeError):
    """A client-safe local embedding service failure."""


class LocalEmbeddingService:
    """Lazy FastEmbed CPU worker with a stable, documented public model ID."""

    MODEL_ID = "sentence-transformers/all-MiniLM-L6-v2"
    DIMENSIONS = 384
    CONTRACT = "4my-fastembed-minilm-l6-v2-384-cosine-v1"
    _ALIASES = {MODEL_ID.lower(), "local:minilm", "minilm", "all-minilm-l6-v2"}

    def __init__(self, base_dir: Path, logger: logging.Logger, state_dir: Path = None):
        self.base_dir = Path(base_dir)
        self.logger = logger
        configured = os.environ.get("TANK_EMBEDDINGS_CACHE_DIR", "").strip()
        self.cache_dir = Path(configured).expanduser() if configured else (Path(state_dir) if state_dir else self.base_dir / "data") / "embeddings"
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._model = None
        self._load_error = ""
        self._installing = False
        self._install_error = ""
        self._install_marker = self.cache_dir / ".tank-minilm-installed"

    def model_list(self) -> List[Dict[str, Any]]:
        return [{
            "id": self.MODEL_ID,
            "object": "model",
            "created": 0,
            "owned_by": "4my-local",
            "capabilities": ["embeddings"],
            "embedding_dimensions": self.DIMENSIONS,
            "embedding_contract": self.CONTRACT,
            "runtime": "fastembed-onnx-cpu",
            "ready": bool(self._model),
            "installed":bool(self._model is not None or self._install_marker.exists()),
        }]


    def status(self) -> Dict[str, Any]:
        with self._lock:
            return {
                "model": self.MODEL_ID,
                "dimensions": self.DIMENSIONS,
                "runtime": "fastembed-onnx-cpu",
                "installing": self._installing,
                "install_error": self._install_error,
                "installed": bool(self._model is not None or self._install_marker.exists()),
                "loaded": self._model is not None,
                "cache_dir": str(self.cache_dir),
            }

    def install(self) -> Dict[str, Any]:
        with self._lock:
            if self._installing:
                return self.status()
            self._installing = True
            self._install_error = ""
        threading.Thread(target=self._install_worker, name="tank-embeddings-install", daemon=True).start()
        return self.status()

    def _install_worker(self) -> None:
        try:
            runtime = self._runtime()
            vectors = list(runtime.embed(["Tank local embeddings installation check"]))
            if not vectors or len(vectors[0]) != self.DIMENSIONS:
                raise EmbeddingServiceError("Downloaded embedding model failed its dimensions check.")
            self._install_marker.write_text(self.MODEL_ID + chr(10), encoding="utf-8")
            with self._lock:
                self._model = None
                self._load_error = ""
        except Exception as exc:
            self.logger.exception("Local embeddings install failed")
            with self._lock:
                self._install_error = str(exc)
        finally:
            with self._lock:
                self._installing = False

    def accepts(self, model_id: Any) -> bool:
        return str(model_id or "").strip().lower() in self._ALIASES

    def _runtime(self):
        with self._lock:
            if self._model is not None:
                return self._model
            try:
                from fastembed import TextEmbedding
            except ImportError as exc:
                self._load_error = "FastEmbed is not installed. Install the router embedding runtime first."
                raise EmbeddingServiceError(self._load_error) from exc
            try:
                self._model = TextEmbedding(model_name=self.MODEL_ID, cache_dir=str(self.cache_dir), threads=2)
            except Exception as exc:
                self._load_error = f"Could not load local embedding model: {exc}"
                raise EmbeddingServiceError(self._load_error) from exc
            self._load_error = ""
            self.logger.info(
                "Local embedding worker ready model=%s dimensions=%s cache=%s",
                self.MODEL_ID, self.DIMENSIONS, self.cache_dir,
            )
            return self._model

    @staticmethod
    def _inputs(payload: Dict[str, Any]) -> List[str]:
        value = payload.get("input")
        if isinstance(value, str):
            values = [value]
        elif isinstance(value, list) and all(isinstance(item, str) for item in value):
            values = list(value)
        else:
            raise ValueError("'input' must be a string or an array of strings for the local embedding model.")
        if not values or any(not item.strip() for item in values):
            raise ValueError("'input' must contain at least one non-empty string.")
        return values

    @staticmethod
    def _finite_vector(value: Any, dimensions: int) -> List[float]:
        vector = [float(item) for item in value]
        if len(vector) != dimensions or not all(math.isfinite(item) for item in vector):
            raise EmbeddingServiceError("Local embedding runtime returned an invalid vector contract.")
        return vector

    def embed(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        model_id = str(payload.get("model") or "").strip()
        if not self.accepts(model_id):
            raise ValueError(
                f"Local embeddings require model '{self.MODEL_ID}'. Requested '{model_id or '(missing)'}'."
            )
        requested_dimensions = payload.get("dimensions")
        if requested_dimensions not in (None, self.DIMENSIONS):
            raise ValueError(
                f"The local model has a fixed {self.DIMENSIONS}-dimension contract; it cannot return {requested_dimensions} dimensions."
            )
        encoding = str(payload.get("encoding_format") or "float").lower()
        if encoding not in {"float", "base64"}:
            raise ValueError("'encoding_format' must be 'float' or 'base64'.")
        inputs = self._inputs(payload)
        runtime = self._runtime()
        vectors = [self._finite_vector(vector, self.DIMENSIONS) for vector in runtime.embed(inputs)]
        if len(vectors) != len(inputs):
            raise EmbeddingServiceError("Local embedding runtime returned a different number of vectors than inputs.")
        data = []
        for index, vector in enumerate(vectors):
            encoded: Any = vector
            if encoding == "base64":
                encoded = base64.b64encode(struct.pack(f"<{len(vector)}f", *vector)).decode("ascii")
            data.append({"object": "embedding", "index": index, "embedding": encoded})
        return {
            "object": "list",
            "data": data,
            "model": self.MODEL_ID,
            "embedding_contract": self.CONTRACT,
            "embedding_dimensions": self.DIMENSIONS,
        }
