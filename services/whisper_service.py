#!/usr/bin/env python3
"""Small OpenAI-compatible faster-whisper service managed by Tank v15."""

from __future__ import annotations

import json
import logging
import os
import socket
import tempfile
import threading
import time
from pathlib import Path
from typing import Any, Dict, Iterable, List

import uvicorn
from fastapi import FastAPI, File, Form, UploadFile, HTTPException
from fastapi.responses import JSONResponse, PlainTextResponse
from faster_whisper import WhisperModel
from faster_whisper.utils import available_models, download_model
from starlette.concurrency import run_in_threadpool
import ctranslate2


VERSION = "4my-whisper-v15.6.3-r5.20.15"
PORT = int(os.environ.get("TANK_WHISPER_PORT", "5051"))
HOST = os.environ.get("TANK_WHISPER_HOST", "127.0.0.1").strip() or "127.0.0.1"
MODEL_NAME = os.environ.get("TANK_WHISPER_MODEL", "small.en").strip() or "small.en"
DEVICE = os.environ.get("TANK_WHISPER_DEVICE", "cpu").strip() or "cpu"
COMPUTE_TYPE = os.environ.get("TANK_WHISPER_COMPUTE_TYPE", "int8").strip() or "int8"

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
logger = logging.getLogger("tank-whisper")
app = FastAPI(title="Tank Local Whisper", version=VERSION)
_model = None
_model_key = None
_model_lock = threading.RLock()
_inference_lock = threading.Lock()


def hardware():
    cuda_error = ""
    try:
        count = ctranslate2.get_cuda_device_count()
        types = sorted(ctranslate2.get_supported_compute_types("cuda")) if count else []
    except Exception as exc:
        count, types = 0, []
        cuda_error = str(exc)[:240]
    return {"nvidia_available": bool(count and types), "nvidia_devices": count,
            "cuda_diagnostic":cuda_error or ("" if count and types else "No usable CUDA device detected by CTranslate2."),
            "cuda_compute_types": types, "cpu_compute_types": sorted(ctranslate2.get_supported_compute_types("cpu"))}


def selections(name, device, compute_type):
    name = MODEL_NAME if name in {"", "default", "whisper-1", "faster-whisper"} else name
    if name not in set(available_models()) | {MODEL_NAME}:
        raise HTTPException(422, "Choose a Whisper model from this service's model list.")
    device = DEVICE if device in {"", "default"} else device
    if device not in {"cpu", "cuda", "auto"}: raise HTTPException(422, "Choose CPU or NVIDIA GPU.")
    capabilities = hardware()
    if device == "auto": device = "cuda" if capabilities["nvidia_available"] else "cpu"
    if device == "cuda" and not capabilities["nvidia_available"]:
        raise HTTPException(422, "NVIDIA acceleration is unavailable in this Whisper runtime. Choose CPU.")
    allowed = capabilities["cuda_compute_types" if device == "cuda" else "cpu_compute_types"]
    if compute_type in {"", "default", "auto"}:
        # CUDA visibility does not imply that this GPU has fast FP16.
        compute_type = COMPUTE_TYPE if device == DEVICE and COMPUTE_TYPE in allowed else "auto"
    if compute_type not in allowed and compute_type not in {"default", "auto"}:
        raise HTTPException(422,f"Precision '{compute_type}' is unavailable on {device}. Choose Automatic or {', '.join(allowed)}.")
    return name, device, compute_type


def model(name=MODEL_NAME, device=DEVICE, compute_type=COMPUTE_TYPE) -> WhisperModel:
    global _model, _model_key
    key = (name, device, compute_type)
    with _model_lock:
        if _model is None or _model_key != key:
            _model = None; _model_key = None
            logger.info("Loading Whisper model=%s device=%s compute_type=%s", *key)
            _model = WhisperModel(name, device=device, compute_type=compute_type)
            _model_key = key
    return _model


def recognize(path, task, language, prompt, temperature, selection):
    # A model switch never replaces another request's active model.
    with _inference_lock:
        iterator, info = model(*selection).transcribe(path, task=task, language=language or None,
            initial_prompt=prompt or None, temperature=float(temperature), vad_filter=True)
        return [segment_dict(item) for item in iterator], info


def catalog():
    entries = []
    for name in dict.fromkeys([MODEL_NAME, *available_models()]):
        try:
            cached = download_model(name, local_files_only=True)
            installed = (Path(cached)/"model.bin").is_file()
        except Exception:
            installed = False
        entries.append({"id": name, "object": "model", "created": 0, "owned_by": "local-whisper",
                        "capabilities": ["audio.transcribe", "audio.translate"], "installed": installed,
                        "loaded": bool(_model_key and _model_key[0] == name), "default": name == MODEL_NAME})
    return entries


def timestamp(seconds: float, separator: str = ",") -> str:
    milliseconds = max(0, int(round(float(seconds) * 1000)))
    hours, remainder = divmod(milliseconds, 3_600_000)
    minutes, remainder = divmod(remainder, 60_000)
    secs, millis = divmod(remainder, 1000)
    return f"{hours:02}:{minutes:02}:{secs:02}{separator}{millis:03}"


def segment_dict(segment: Any) -> Dict[str, Any]:
    return {
        "id": int(segment.id),
        "seek": int(getattr(segment, "seek", 0)),
        "start": float(segment.start),
        "end": float(segment.end),
        "text": str(segment.text),
        "tokens": list(getattr(segment, "tokens", []) or []),
        "temperature": float(getattr(segment, "temperature", 0.0)),
        "avg_logprob": float(getattr(segment, "avg_logprob", 0.0)),
        "compression_ratio": float(getattr(segment, "compression_ratio", 0.0)),
        "no_speech_prob": float(getattr(segment, "no_speech_prob", 0.0)),
    }


def subtitle(segments: List[Dict[str, Any]], kind: str) -> str:
    output: List[str] = []
    if kind == "vtt":
        output.extend(("WEBVTT", ""))
    separator = "." if kind == "vtt" else ","
    for index, segment in enumerate(segments, 1):
        if kind == "srt":
            output.append(str(index))
        output.append(
            f"{timestamp(segment['start'], separator)} --> {timestamp(segment['end'], separator)}"
        )
        output.extend((segment["text"].strip(), ""))
    return "\n".join(output)


async def transcribe_file(
    upload: UploadFile,
    task: str,
    language: str,
    prompt: str,
    temperature: float,
    response_format: str,
    model_name: str = MODEL_NAME,
    device: str = "default",
    compute_type: str = "default",
):
    selection = selections(model_name, device, compute_type)
    suffix = Path(upload.filename or "audio.bin").suffix or ".bin"
    temporary_path = ""
    try:
        with tempfile.NamedTemporaryFile(suffix=suffix, delete=False) as temporary:
            temporary_path = temporary.name
            while True:
                chunk = await upload.read(1024 * 1024)
                if not chunk:
                    break
                temporary.write(chunk)
        try:
            segments, info = await run_in_threadpool(recognize, temporary_path, task, language, prompt, temperature, selection)
        except (ValueError, RuntimeError) as exc:
            if selection[1] != "cuda":
                raise
            logger.warning("Whisper CUDA failed compute_type=%s: %s",selection[2],exc)
            raise HTTPException(503,f"Whisper CUDA error with {selection[2]}: {str(exc)[:300]}") from exc
        text = "".join(item["text"] for item in segments).strip()
        response_format = str(response_format or "json").lower()
        if response_format == "text":
            return PlainTextResponse(text)
        if response_format in ("srt", "vtt"):
            return PlainTextResponse(subtitle(segments, response_format), media_type="text/vtt" if response_format == "vtt" else "application/x-subrip")
        payload: Dict[str, Any] = {"text": text}
        if response_format == "verbose_json":
            payload.update(
                {
                    "task": task,
                    "language": str(info.language),
                    "duration": float(info.duration),
                    "segments": segments,
                }
            )
        return JSONResponse(payload)
    finally:
        if temporary_path:
            Path(temporary_path).unlink(missing_ok=True)


@app.get("/health")
async def health():
    return {
        "ok": True,
        "version": VERSION,
        "model": MODEL_NAME,
        "device": DEVICE,
        "compute_type": COMPUTE_TYPE,
        "loaded": _model is not None,
        "loaded_selection": _model_key,
    }


@app.get("/v1/models")
async def models():
    return {"object": "list", "data": await run_in_threadpool(catalog)}


@app.get("/v1/audio/capabilities")
async def capabilities():
    return {"version": VERSION, "models": await run_in_threadpool(catalog), "hardware": hardware(),
            "defaults": {"model": MODEL_NAME, "device": DEVICE, "compute_type": COMPUTE_TYPE}}


@app.post("/v1/audio/transcriptions")
async def transcriptions(
    file: UploadFile = File(...),
    model_name: str = Form(MODEL_NAME, alias="model"),
    language: str = Form(""),
    prompt: str = Form(""),
    response_format: str = Form("json"),
    temperature: float = Form(0.0),
    device: str = Form("default"),
    compute_type: str = Form("default"),
):
    return await transcribe_file(file, "transcribe", language, prompt, temperature, response_format, model_name, device, compute_type)


@app.post("/v1/audio/translations")
async def translations(
    file: UploadFile = File(...),
    model_name: str = Form(MODEL_NAME, alias="model"),
    prompt: str = Form(""),
    response_format: str = Form("json"),
    temperature: float = Form(0.0),
    device: str = Form("default"),
    compute_type: str = Form("default"),
):
    return await transcribe_file(file, "translate", "", prompt, temperature, response_format, model_name, device, compute_type)


def listener_socket() -> socket.socket:
    family = socket.AF_INET6 if ":" in HOST else socket.AF_INET
    listener = socket.socket(family, socket.SOCK_STREAM)
    listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    if family == socket.AF_INET6:
        listener.setsockopt(socket.IPPROTO_IPV6, socket.IPV6_V6ONLY, 1)
    listener.bind((HOST, PORT))
    listener.listen(256)
    listener.set_inheritable(True)
    return listener


if __name__ == "__main__":
    listener = listener_socket()
    addresses = sorted(
        {
            item[4][0]
            for item in socket.getaddrinfo(socket.gethostname(), PORT, type=socket.SOCK_STREAM)
        }
    )
    logger.info("Starting %s host=%s listeners=%s port=%s app=whisper_service:app", VERSION, HOST, addresses, PORT)
    config = uvicorn.Config(app, lifespan="auto", log_level="info", access_log=True)
    uvicorn.Server(config).run(sockets=[listener])
