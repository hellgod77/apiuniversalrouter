"""v15.44: public audio slugs, Open WebUI discovery and streamed TTS relay."""
from __future__ import annotations

import uuid
import time
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit

import httpx
from fastapi import HTTPException, Request
from fastapi.responses import JSONResponse, Response, StreamingResponse


BACKENDS = {
    "edgetts": {"id": "edge-tts", "label": "OpenAI Edge TTS", "service": "local-edge-tts",
                "url": "http://127.0.0.1:5050/v1", "capability": "audio.speech", "model": "tts-1"},
    "whisper": {"id": "faster-whisper", "label": "Faster Whisper", "service": "local-whisper",
                "url": "http://127.0.0.1:5051/v1", "capability": "audio.transcribe", "model": "whisper-1"},
}
LOCAL_SLUGS = {"moonshine": ("moonshine-en", "moonshine-tts"), "pockettts": ("pocket-tts",)}
ALIASES = {"edge-tts": "edgetts", "local-edge-tts": "edgetts", "local-whisper": "whisper", "pocket-tts": "pockettts"}


class AudioGateway:
    def __init__(self, audio, service_lookup=None):
        self.audio = audio
        self.service_lookup = service_lookup
        self._whisper_options = None

    async def whisper_options(self):
        if self._whisper_options and time.monotonic()-self._whisper_options[0]<30:
            return self._whisper_options[1]
        try:
            reply=await self.upstream("whisper","audio/capabilities",timeout=8)
            if reply.status_code!=200: raise HTTPException(503,"Update/start the bundled Whisper service to see model and processor choices.")
            value=reply.json()
            if not isinstance(value,dict) or not isinstance(value.get("models"),list): raise ValueError("Invalid capability reply")
        except (HTTPException,ValueError) as exc:
            value={"models":[],"hardware":{"nvidia_available":False},"error":getattr(exc,"detail",str(exc))}
        self._whisper_options=(time.monotonic() - (28 if "error" in value else 0),value)
        return value

    def backend(self, slug):
        spec = BACKENDS[slug]
        service = self.service_lookup(spec["service"]) if self.service_lookup else {}
        service = service or {}
        base = str(service.get("base_url") or spec["url"]).rstrip("/")
        parts = urlsplit(base)
        if parts.scheme not in {"http", "https"} or not parts.hostname or parts.username or parts.password:
            raise HTTPException(503, "The local audio backend URL is invalid. An administrator must correct it.")
        # A listen address is not a destination; do not ask a remote client to use it.
        if parts.hostname in {"0.0.0.0", "::"}:
            parts = parts._replace(netloc="127.0.0.1" + (":" + str(parts.port) if parts.port else ""))
        base = urlunsplit(parts)
        if not base.endswith("/v1"):
            base += "/v1"
        config = service.get("config") or {}
        key = service.get("api_key") or config.get("api_key") or ""
        return base, ({"Authorization": "Bearer " + str(key)} if key else {})

    def models(self):
        result = []
        for slug, spec in BACKENDS.items():
            service = (self.service_lookup(spec["service"]) or {}) if self.service_lookup else {}
            result.append({"id": spec["id"], "label": spec["label"], "object": "model", "created": 0,
                           "name": spec["label"],
                           "owned_by": spec["service"], "capability": spec["capability"], "default": False,
                           "ready": service.get("last_status") == "online" if service.get("last_status") else None,
                           "installed": bool(service.get("installed")),
                           "service_status": service.get("last_status") or "unknown",
                           "api_base_path": "/" + slug + "/v1"})
        return result

    async def upstream(self, slug, tail, *, method="GET", **kwargs):
        base, headers = self.backend(slug)
        timeout = httpx.Timeout(float(self.audio.values()["worker_timeout_seconds"]), connect=10)
        try:
            async with httpx.AsyncClient(timeout=timeout, follow_redirects=False, trust_env=False) as client:
                async with client.stream(method, base + "/" + tail, headers=headers, **kwargs) as reply:
                    chunks, total = [], 0
                    async for chunk in reply.aiter_bytes():
                        total += len(chunk)
                        if total > 200 * 1024 * 1024:
                            raise HTTPException(502, "Audio backend response exceeded 200 MB; no request was repeated.")
                        chunks.append(chunk)
                    return httpx.Response(reply.status_code, headers=reply.headers, content=b"".join(chunks))
        except httpx.TimeoutException as exc:
            raise HTTPException(504, "Local audio backend timed out; the request was not submitted again.") from exc
        except httpx.RequestError as exc:
            raise HTTPException(503, "Local audio backend is unavailable. Start the engine in the router's service settings.") from exc

    async def open_upstream_stream(self, slug, tail, *, method="GET", **kwargs):
        """Open an upstream response without buffering its audio body in memory."""
        base, headers = self.backend(slug)
        timeout = httpx.Timeout(float(self.audio.values()["worker_timeout_seconds"]), connect=10)
        client = httpx.AsyncClient(timeout=timeout, follow_redirects=False, trust_env=False)
        try:
            request = client.build_request(method, base + "/" + tail, headers=headers, **kwargs)
            response = await client.send(request, stream=True)
            return client, response
        except httpx.TimeoutException as exc:
            await client.aclose()
            raise HTTPException(504, "Local audio backend timed out; the request was not submitted again.") from exc
        except httpx.RequestError as exc:
            await client.aclose()
            raise HTTPException(503, "Local audio backend is unavailable. Start the engine in the router's service settings.") from exc

    async def voices(self, slug):
        if slug != "edgetts":
            return []
        reply = await self.upstream(slug, "audio/voices")
        if reply.status_code >= 400:
            raise HTTPException(502, "Edge TTS voice discovery failed (backend HTTP %s)." % reply.status_code)
        try:
            body = reply.json()
            entries = body.get("voices", body.get("data", [])) if isinstance(body, dict) else body
        except ValueError as exc:
            raise HTTPException(502, "Edge TTS returned an invalid voice catalog.") from exc
        result = []
        for item in entries if isinstance(entries, list) else []:
            if isinstance(item, str):
                item = {"id": item, "name": item}
            if not isinstance(item, dict):
                continue
            ident = item.get("id") or item.get("voice_id") or item.get("ShortName") or item.get("name")
            if ident:
                result.append({"id": str(ident), "name": item.get("name") or item.get("FriendlyName") or str(ident),
                               "label": item.get("name") or item.get("FriendlyName") or str(ident),
                               "engine": "edge", "models": ["edge-tts", "tts-1", "tts-1-hd"],
                               "languages": [item.get("language") or item.get("Locale") or ""], "private": False})
        return result

    async def run(self, request, slug, kind, *, owner=None, data=None):
        if not self.audio.values()["enabled"]:
            raise HTTPException(503, "Local audio is disabled. Enable audio in Local inference → Engine settings.")
        uid = self.audio.authenticate(request, False) if owner is None else owner
        if not self.audio.values()["enabled"]:
            raise HTTPException(503, "Local audio is disabled.")
        if (slug == "edgetts" and kind != "speech") or (slug == "whisper" and kind not in {"transcribe", "translate"}):
            raise HTTPException(422, "This engine does not support that audio operation.")
        data = data if data is not None else await self.audio.read_data(request)
        native=getattr(self.audio,"native_localai",None)
        if native and slug=="whisper":return await native.audio(request,kind,"faster-whisper",uid,data)
        spec = BACKENDS[slug]
        model = str(data.get("model") or spec["model"])
        if model in {spec["id"], spec["service"]}:
            model = spec["model"]
        ident = uuid.uuid4().hex
        evidence = {k: str(data[k]) for k in ("input", "voice", "language", "response_format", "speed") if k in data}
        evidence.update(model=model, engine=slug)
        if self.audio.audit:
            ident = self.audio.audit(ident, uid, spec["id"], kind, "started", evidence, request) or ident
        request.state.tank_request_id = ident
        try:
            if kind == "speech":
                payload = dict(data)
                payload.pop("device", None)
                text = str(payload.get("input") or "")
                if not text.strip() or len(text) > self.audio.values()["max_text_chars"]:
                    raise HTTPException(422, "Speech text is empty or exceeds the configured limit.")
                if str(payload.get("voice", "")).startswith("voice-"):
                    raise HTTPException(422, "Edge TTS cannot use cloned voices. Select Moonshine or Pocket TTS.")
                payload["model"] = model
                if not payload.get("voice"):
                    settings = self.audio.values()
                    payload["voice"] = settings["voice"] if settings["tts_model"] == "edge-tts" else "alloy"
                if self.audio.audit:
                    self.audio.audit(ident, uid, spec["id"], kind, "progress", {"phase":"waiting_for_speech_service"}, request)
                client, reply = await self.open_upstream_stream(slug, "audio/speech", method="POST", json=payload)
                if reply.status_code >= 400:
                    try:
                        content = await reply.aread()
                    finally:
                        await reply.aclose()
                        await client.aclose()
                    detail = content[:3000].decode("utf-8", errors="replace")
                    if reply.status_code in {401, 403}:
                        detail = "The local backend rejected its service credential. Your router key was not forwarded to it."
                    raise HTTPException(reply.status_code, detail)
                if not reply.headers.get("content-type", "").lower().startswith("audio/"):
                    try:
                        body = (await reply.aread())[:3000].decode("utf-8", errors="replace")
                    finally:
                        await reply.aclose()
                        await client.aclose()
                    raise HTTPException(502, "The speech backend returned a non-audio response: " + body)

                if self.audio.audit:
                    self.audio.audit(ident, uid, spec["id"], kind, "progress", {"phase":"receiving_audio"}, request)
                content_type = reply.headers.get("content-type", "audio/mpeg").split(";", 1)[0]
                async def relay_audio():
                    total = 0
                    completed = False
                    try:
                        async for chunk in reply.aiter_bytes():
                            total += len(chunk)
                            if total > 200 * 1024 * 1024:
                                raise RuntimeError("Audio backend response exceeded 200 MB; no request was repeated.")
                            if chunk:
                                yield chunk
                        completed = True
                    except BaseException as exc:
                        if self.audio.audit:
                            self.audio.audit(ident, uid, spec["id"], kind, "failed",
                                {"error": str(exc), "http_status": 502, "streamed_bytes": total}, request)
                        raise
                    finally:
                        await reply.aclose()
                        await client.aclose()
                        if completed and self.audio.audit:
                            self.audio.audit(ident, uid, spec["id"], kind, "completed", {
                                "http_status": reply.status_code, "content_type": content_type,
                                "bytes": total, "voice": payload.get("voice"), "model": model,
                                "streamed": True,
                            }, request)
                audio_ext = {"audio/mpeg":"mp3", "audio/wav":"wav", "audio/flac":"flac",
                             "audio/ogg":"ogg", "audio/aac":"aac", "audio/pcm":"pcm"}.get(content_type, "bin")
                filename = "tankaudio-%s-%s.%s" % (time.strftime("%m%d%y_%H%M%S"), uuid.uuid4().hex[:8], audio_ext)
                return StreamingResponse(relay_audio(), status_code=reply.status_code,
                    media_type=content_type, headers={"X-Request-ID": ident, "Cache-Control": "no-store",
                        "Content-Disposition": f'inline; filename="{filename}"'})
            else:
                upload = data.get("file")
                if not hasattr(upload, "read"):
                    raise HTTPException(422, "An audio file is required.")
                content = await upload.read()
                fields = {k: str(v) for k, v in data.items() if k != "file"}
                settings=self.audio.values()
                if model in {"whisper-1","faster-whisper"} and settings["whisper_model"]!="default":
                    model=settings["whisper_model"]
                fields["model"] = model
                for field in ("device","compute_type"):
                    configured=settings["whisper_"+field]
                    if fields.get(field) in {None,"","default"} and configured!="default": fields[field]=configured
                selected=data.get("whisper_model")
                if selected and selected!="default": fields["model"]=str(selected)
                fields.pop("whisper_model",None)
                reply = await self.upstream(slug, "audio/translations" if kind == "translate" else "audio/transcriptions",
                    method="POST", data=fields, files={"file": ("audio" + Path(upload.filename or ".wav").suffix, content, upload.content_type or "application/octet-stream")})
            if reply.status_code >= 400:
                detail = reply.text[:3000]
                if reply.status_code in {401, 403}:
                    detail = "The local backend rejected its service credential. Your router key was not forwarded to it."
                raise HTTPException(reply.status_code, detail)
            if not reply.content:
                raise HTTPException(502, "The audio engine returned an empty result.")
            if self.audio.audit:
                self.audio.audit(ident, uid, spec["id"], kind, "completed",
                    {"http_status": reply.status_code, "content_type": reply.headers.get("content-type"), "bytes": len(reply.content), "voice": data.get("voice"), "model": model}, request)
            return Response(reply.content, status_code=reply.status_code,
                            media_type=reply.headers.get("content-type", "application/octet-stream"), headers={"X-Request-ID": ident})
        except Exception as exc:
            if self.audio.audit:
                self.audio.audit(ident, uid, spec["id"], kind, "failed", {"error": str(exc), "http_status": getattr(exc, "status_code", 500)}, request)
            raise

    def install_routes(self, app):
        original_count = len(app.router.routes)

        def visible(request):
            token=request.headers.get("authorization","").strip().split() or [""]
            if not any(value.startswith("tank_sk_") for value in (token[-1], request.headers.get("x-api-key","").strip())):
                return None
            return self.audio.visible_models(request)

        def restrict(data,allowed):
            return data if allowed is None else [item for item in data if item["id"].casefold() in allowed]

        async def voice_catalog(request: Request):
            allowed=visible(request)
            try:
                uid = self.audio.authenticate(request, False)
            except HTTPException as exc:
                # Open WebUI calls standard voice discovery without a bearer
                # token. Anonymous discovery returns public voices only.
                if exc.status_code != 401 or request.headers.get("authorization"):
                    raise
                uid = None
            model = request.query_params.get("model") or self.audio.values()["tts_model"]
            if allowed is not None and model.casefold() not in allowed:
                if request.query_params.get("model"):
                    return {"object":"list","data":[],"voices":[]}
                model=next((m for m in ("tts-1","tts-1-hd","edge-tts","moonshine-tts","pocket-tts") if m in allowed),"")
                if not model:
                    return {"object":"list","data":[],"voices":[]}
            if model in {"tts-1","tts-1-hd"}:
                model = self.audio.values()["tts_model"]
            hidden = self.audio.catalog_hidden() if hasattr(self.audio, "catalog_hidden") else set()
            if model in {"edge-tts", "tts-1", "tts-1-hd"}:
                data = await self.voices("edgetts")
            else:
                data = self.audio.public_voices(uid, model=model)
                if not model:
                    try: data += await self.voices("edgetts")
                    except HTTPException as exc:
                        return {"object": "list", "data": data,
                                "voices": [str(item["id"]) for item in data if isinstance(item, dict) and item.get("id")],
                                "warnings": [{"engine": "edgetts", "detail": exc.detail}]}
            data = [v for v in data if model not in hidden and "voice:"+v["id"] not in hidden]
            # Open WebUI's custom TTS discovery consumes `voices` as IDs
            # (strings); keep rich records in `data` for router-native clients.
            return {"object": "list", "data": data,
                    "voices": [str(item["id"]) for item in data if isinstance(item, dict) and item.get("id")]}

        async def audio_models(request: Request):
            allowed=visible(request)
            rows = self.audio.model_list()
            options = await self.whisper_options()
            rows.extend(m for m in options.get("models", []) if m.get("installed") or m.get("loaded"))
            hidden = self.audio.catalog_hidden() if hasattr(self.audio,"catalog_hidden") else set()
            return {"object": "list", "data": [m for m in restrict(rows,allowed) if m["id"] not in hidden]}

        for prefix in ("/v1", "/api/v1"):
            app.add_api_route(prefix + "/audio/voices", voice_catalog, methods=["GET"])
            app.add_api_route(prefix + "/audio/speech/voices", voice_catalog, methods=["GET"])
            app.add_api_route(prefix + "/voices", voice_catalog, methods=["GET"])
            app.add_api_route(prefix + "/audio/models", audio_models, methods=["GET"],
                              operation_id="local_gateway_models_" + prefix.strip("/").replace("/", "_"))

        def endpoint(slug):
            async def routed(request: Request, audio_tail: str):
                tail = audio_tail.strip("/")
                allowed=visible(request) if request.method=="GET" else None
                if request.method == "GET" and tail in {"models", "audio/models"}:
                    if slug in BACKENDS:
                        data = [m for m in self.models() if m["id"] == BACKENDS[slug]["id"]]
                        for name in (("tts-1", "tts-1-hd") if slug == "edgetts" else ("whisper-1",)):
                            data.append({**data[0], "id": name})
                        if slug=="whisper":
                            options=await self.whisper_options()
                            data.extend(options.get("models",[]))
                    else:
                        data = [m for m in self.audio.model_list() if m["id"] in LOCAL_SLUGS[slug]]
                    return {"object": "list", "data": restrict(data,allowed)}
                if request.method == "GET" and tail in {"voices", "audio/voices", "audio/speech/voices"}:
                    engines={"edgetts":{"edge-tts"},"whisper":{"faster-whisper"},**{k:set(v) for k,v in LOCAL_SLUGS.items()}}
                    if allowed is not None and not allowed.intersection(engines.get(slug,set())):
                        return {"object":"list","data":[],"voices":[]}
                    # Voice names are public catalog data. Some clients call
                    # this discovery route without forwarding the API key (or
                    # send a provider key instead of the Tank key), even when
                    # their subsequent speech request is authenticated. Never
                    # expose user-owned cloned voices from an anonymous or
                    # invalid-key lookup.
                    try:
                        uid = self.audio.authenticate(request, False)
                    except HTTPException as exc:
                        if exc.status_code != 401:
                            raise
                        uid = None
                    data = await self.voices(slug) if slug in BACKENDS else self.audio.public_voices(uid, models=[m for m in LOCAL_SLUGS[slug] if allowed is None or m in allowed])
                    return {"object": "list", "data": data,
                            "voices": [str(item["id"]) for item in data if isinstance(item, dict) and item.get("id")]}
                try:
                    uid = self.audio.authenticate(request, False)
                except HTTPException as exc:
                    # Inference and all other private routes still require a
                    # valid Tank credential.
                    if exc.status_code != 401 or request.headers.get("authorization"):
                        raise
                    uid = None
                kind = {"audio/speech": "speech", "audio/transcriptions": "transcribe", "audio/translations": "translate"}.get(tail)
                if request.method != "POST" or not kind:
                    raise HTTPException(404, "Unknown audio endpoint.")
                if hasattr(self.audio,"authorize_model"):
                    auth_data = await self.audio.read_data(request)
                    target = str(auth_data.get("model") or (BACKENDS[slug]["id"] if slug in BACKENDS else LOCAL_SLUGS[slug][0]))
                    try:
                        if slug=="edgetts":
                            target="edge-tts"
                        elif slug=="whisper":
                            choice=auth_data.get("whisper_model")
                            if choice and choice!="default":
                                target=str(choice)
                            if target in ("whisper-1","local-whisper"):
                                target="faster-whisper"
                            if target!="faster-whisper":
                                models=await self.whisper_options()
                                if not any(m["id"]==target and (m.get("loaded") or m.get("installed")) for m in models["models"]):
                                    target="faster-whisper"
                        elif target in ("whisper-1","tts-1","tts-1-hd") or not auth_data.get("model"):
                            target="moonshine-en" if kind=="transcribe" else ("pocket-tts" if slug=="pockettts" else "moonshine-tts")
                        self.audio.authorize_model(request,target)
                    except PermissionError as exc:
                        raise HTTPException(403,str(exc)) from exc
                if slug in BACKENDS:
                    return await self.run(request, slug, kind, owner=uid)
                data = await self.audio.read_data(request)
                requested = str(data.get("model") or "")
                default = "moonshine-en" if kind == "transcribe" else ("pocket-tts" if slug == "pockettts" else "moonshine-tts")
                selected = default if requested in {"", "whisper-1", "tts-1", "tts-1-hd"} else requested
                if selected not in LOCAL_SLUGS[slug] or kind == "translate":
                    raise HTTPException(422, "Select a model supported by this audio engine.")
                return await self.audio.maybe_handle(request, kind, owner=uid, model_override=selected)
            return routed

        for slug in (*BACKENDS, *LOCAL_SLUGS, *ALIASES):
            handler = endpoint(ALIASES.get(slug, slug))
            for method in ("GET", "POST"):
                app.add_api_route("/" + slug + "/v1/{audio_tail:path}", handler, methods=[method],
                                  operation_id="local_gateway_" + slug.replace("-", "_") + "_" + method.lower())
        # These explicit local slugs must precede older generic provider routes.
        app.router.routes[:] = app.router.routes[original_count:] + app.router.routes[:original_count]
