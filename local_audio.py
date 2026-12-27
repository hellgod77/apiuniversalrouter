"""Database-configured local STT/TTS with isolated, lazy, CPU-only workers."""
from __future__ import annotations
import atexit
import asyncio
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import uuid
import venv
from pathlib import Path
from fastapi import HTTPException, Request
from fastapi.responses import JSONResponse, Response, PlainTextResponse
from starlette.concurrency import run_in_threadpool

DEFAULTS = {"enabled": True, "stt_model": "moonshine-en", "tts_model": "moonshine-tts",
            "stt_language": "en", "tts_language": "en", "voice": "kokoro_af_heart",
            "threads": 2, "max_upload_mb": 25, "max_audio_seconds": 600, "max_text_chars": 4000,
            "worker_timeout_seconds": 900, "tts_device":"cpu", "whisper_model":"default",
            "whisper_device":"default", "whisper_compute_type":"default"}
MODELS = [
    {"id":"moonshine-en","owned_by":"local-moonshine","capability":"audio.transcribe","default":True},
    {"id":"moonshine-tts","owned_by":"local-moonshine","capability":"audio.speech"},
    {"id":"pocket-tts","owned_by":"local-pocket-tts","capability":"audio.speech"},
]
BUILTIN_VOICES = [
    {"id":"kokoro_af_heart","label":"Kokoro Heart","engine":"moonshine"},
    {"id":"zipvoice_american_female","label":"ZipVoice American female","engine":"moonshine"},
    {"id":"zipvoice_american_male","label":"ZipVoice American male","engine":"moonshine"},
    {"id":"alba","label":"Alba","engine":"pocket"},
    {"id":"anna","label":"Anna","engine":"pocket"},
    {"id":"jean","label":"Jean","engine":"pocket"},
    {"id":"jane","label":"Jane","engine":"pocket"},
]

class LocalAudio:
    def __init__(self, root, source, store, authenticate, encrypt, decrypt, audit=None, service_lookup=None):
        self.root, self.source = Path(root), Path(source)
        self.runtime_root = Path(os.environ.get("TANK_LOCAL_AUDIO_SHARED_RUNTIME") or self.root)
        self.runtime_root.mkdir(parents=True, exist_ok=True)
        self.store, self.authenticate = store, authenticate
        self.encrypt, self.decrypt, self.audit = encrypt, decrypt, audit
        from audio_gateway import AudioGateway
        self.gateway = AudioGateway(self, service_lookup)
        self.lock, self.state_lock = threading.Lock(), threading.RLock()
        self.process = None
        self.installing = False
        self.install_error = ""
        self.speech_jobs = {}
        self.speech_purge_at = 0
        self._device_cache = None
        self._device_lock = threading.Lock()
        atexit.register(self.close)
        self.root.mkdir(parents=True, exist_ok=True)
        (self.root / "speech-results").mkdir(exist_ok=True,mode=0o700)
        for name in ("jobs","voices","cache","tmp"): (self.root / name).mkdir(exist_ok=True)

    def values(self):
        return {**DEFAULTS, **self.store().get("settings", {})}

    def python(self):
        return self.runtime_root / ".venv" / ("Scripts/python.exe" if os.name == "nt" else "bin/python")

    def packages(self):
        try: return json.loads((self.runtime_root/"installed.json").read_text(encoding="utf-8"))
        except (OSError, ValueError): return {}

    def installed(self):
        return bool(self.packages().get("moonshine") and self.python().exists())

    def voice_list(self, uid=None):
        catalog = self.store().get("catalog_voices", [])
        by_id = {v["id"]:v for v in BUILTIN_VOICES + catalog}
        for voice in self.store().get("voices", []):
            if voice["user_id"] == uid and not voice.get("deleted_at"): by_id[voice["id"]] = voice
        return list(by_id.values())

    def public_voices(self, uid, *, model="", models=()):
        rows = []
        for voice in self.voice_list(uid):
            item = {k:v for k,v in voice.items() if k not in {"stored_name", "reference_text"}}
            item["models"] = {"moonshine":["moonshine-tts"], "pocket":["pocket-tts"],
                              "custom":["moonshine-tts", "pocket-tts"]}.get(voice["engine"], [])
            if model and model not in item["models"]: continue
            if models and not set(models).intersection(item["models"]): continue
            item.update(name=voice["label"], private=voice["engine"]=="custom")
            rows.append(item)
        return rows

    @staticmethod
    def checked_voice_label(value, state, uid, ignore_id=""):
        label = " ".join(str(value or "").split())
        if not label or len(label)>80: raise HTTPException(422, "Use a voice name between 1 and 80 characters.")
        if any(v["user_id"]==uid and not v.get("deleted_at") and v["id"]!=ignore_id
               and " ".join(v["label"].split()).casefold()==label.casefold() for v in state.get("voices", [])):
            raise HTTPException(409, "You already have a voice with that name. Rename the existing voice or choose another name.")
        return label

    def voice_event(self, request, uid, voice, operation):
        if self.audit:
            data={"voice_id":voice["id"], "voice_name":voice["label"], "operation":operation}
            ident=self.audit(uuid.uuid4().hex,uid,"voice-library",operation,"started",data,request)
            if ident:
                request.state.tank_request_id=ident
                self.audit(ident,uid,"voice-library",operation,"completed",{**data,"http_status":200},request)

    def close(self):
        process = self.process
        if process and process.poll() is None:
            process.terminate()
            try: process.wait(timeout=5)
            except subprocess.TimeoutExpired: process.kill(); process.wait()
        self.process = None

    def model_list(self):
        packages = self.packages()
        enabled = bool(self.values()["enabled"])
        rows = [{"object":"model","created":0,**m,
                 "label":{"moonshine-en":"Moonshine speech recognition", "moonshine-tts":"Moonshine speech", "pocket-tts":"Pocket TTS"}[m["id"]],
                 "name":{"moonshine-en":"Moonshine speech recognition", "moonshine-tts":"Moonshine speech", "pocket-tts":"Pocket TTS"}[m["id"]],
                 "api_base_path":"/pockettts/v1" if m["id"]=="pocket-tts" else "/moonshine/v1",
                 "default":m["id"] in {self.values()["stt_model"],self.values()["tts_model"]},
                 "ready":self.installed() and (m["id"]!="pocket-tts" or bool(packages.get("pocket")))} for m in MODELS] + self.gateway.models()
        for item in rows:
            item["installed"] = bool(item.get("installed", item.get("ready")))
            item["enabled"] = enabled
            item["ready"] = bool(enabled and item.get("ready"))
            item["status"] = "disabled" if not enabled else ("installed" if item["installed"] else "not installed")
        native=getattr(self,"native_localai",None)
        if native:
            from control_plane.localai_manager import ALIASES
            for row in rows:
                info=native.modules.get(ALIASES.get(row["id"]),{})
                row.update(installed=info.get("status") in ("installed","ready"),ready=bool(info.get("healthy")),enabled=bool(info.get("enabled")),status=info.get("status","not installed"))
        return rows

    def public(self, uid):
        conf = self.store()
        voices = self.public_voices(uid)
        return {"settings":self.values(), "models":self.model_list(), "voices":voices,
                "removed_voices":[{k:v for k,v in voice.items() if k not in {"stored_name","reference_text"}}
                                  for voice in conf.get("voices",[]) if voice["user_id"]==uid and voice.get("deleted_at")],
                "huggingface_access":{"configured":bool(conf.get("huggingface_token")),
                                      "cloning_error":conf.get("pocket_cloning_error", ""),
                                      "terms_url":"https://huggingface.co/kyutai/pocket-tts"},
                "installed":self.installed(), "installing":self.installing, "install_error":self.install_error,
                "worker_running":bool(self.process and self.process.poll() is None),
                "ffmpeg":bool(shutil.which("ffmpeg")), "runtime_path":str(self.root)}

    def environment(self):
        env = os.environ.copy()
        env.update(TEMP=str(self.root/"tmp"), TMP=str(self.root/"tmp"),
                   TMPDIR=str(self.root/"tmp"), PYTHONPYCACHEPREFIX=str(self.runtime_root/"cache"/"pycache"),
                   PIP_CACHE_DIR=str(self.runtime_root/"cache"/"pip"), HF_HOME=str(self.runtime_root/"cache"/"huggingface"),
                   MOONSHINE_VOICE_CACHE=str(self.runtime_root/"cache"/"moonshine"),
                   XDG_CACHE_HOME=str(self.runtime_root/"cache"), OMP_NUM_THREADS=str(self.values()["threads"]),
                   OPENBLAS_NUM_THREADS=str(self.values()["threads"]), PYTHONIOENCODING="utf-8")
        credential = self.store().get("huggingface_token")
        if credential:
            env["HF_TOKEN"] = self.decrypt(credential.encode("ascii")).decode("utf-8")
        return env

    def device_options(self):
        with self._device_lock:
            if self._device_cache and time.monotonic()-self._device_cache[0]<60: return self._device_cache[1]
            value={"pocket_nvidia_available":False,"moonshine_nvidia_available":False,"nvidia_names":[]}
            if self.python().is_file():
                try:
                    result=subprocess.run([str(self.python()),str(self.source/"local_audio_worker.py"),"--capabilities"],
                        env=self.environment(),capture_output=True,text=True,timeout=20,
                        **({"creationflags":subprocess.CREATE_NO_WINDOW} if os.name=="nt" else {}))
                    if result.returncode==0: value.update(json.loads(result.stdout.strip().splitlines()[-1]))
                except (OSError,ValueError,IndexError,subprocess.TimeoutExpired): pass
            self._device_cache=(time.monotonic(),value)
            return value

    def install(self, pocket=False):
        with self.state_lock:
            if self.installing: raise HTTPException(409, "An audio installation is already running.")
            self.unload()
            self.installing = True; self.install_error = ""
        def work():
            try:
                if not self.python().exists(): venv.EnvBuilder(with_pip=True).create(self.runtime_root/".venv")
                with (self.root/"install.log").open("ab") as log:
                    def pip(*args):
                        subprocess.run([str(self.python()),"-m","pip","install","--disable-pip-version-check",*args],
                                       env=self.environment(),stdout=log,stderr=log,check=True,timeout=1800)
                    pip("moonshine-voice==0.1.5")
                    if pocket:
                        # Preinstall CPU-only Torch; never pull CUDA runtime packages.
                        pip("torch", "--index-url", "https://download.pytorch.org/whl/cpu")
                        pip("pocket-tts==3.3.0")
                (self.runtime_root/"installed.json").write_text(json.dumps({"moonshine":"0.1.5","pocket":pocket or bool(self.packages().get("pocket"))}),encoding="utf-8")
            except Exception as exc: self.install_error = str(exc)
            finally: self.installing = False
        threading.Thread(target=work, name="4my-audio-install", daemon=True).start()
        return {"installing":True}

    def unload(self):
        if not self.lock.acquire(blocking=False): raise HTTPException(409, "Local audio is processing a request.")
        try:
            if self.process and self.process.poll() is None:
                self.process.terminate()
                try: self.process.wait(timeout=10)
                except subprocess.TimeoutExpired: self.process.kill(); self.process.wait()
            self.process = None
        finally: self.lock.release()

    def call(self, job, on_progress=None):
        if self.installing: raise HTTPException(503, "The local audio engine is being installed. Please retry after installation completes.")
        if not self.installed(): raise HTTPException(503, "Install the local audio engine in Local audio first.")
        if job.get("engine")=="pocket" and not self.packages().get("pocket"):
            raise HTTPException(503, "Install optional Pocket TTS in Local audio first.")
        if on_progress:
            on_progress("queued_audio_worker")
        if not self.lock.acquire(timeout=self.values()["worker_timeout_seconds"]):
            raise HTTPException(503, "The local audio queue is full. No remote request was submitted.")
        try:
            if not self.process or self.process.poll() is not None:
                kwargs = {"creationflags":subprocess.CREATE_NO_WINDOW} if os.name == "nt" else {"start_new_session":True}
                with (self.root/"worker.log").open("ab") as log:
                    self.process = subprocess.Popen([str(self.python()),"-u",str(self.source/"local_audio_worker.py")],
                        stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=log,text=True,encoding="utf-8",
                        env=self.environment(),cwd=self.root,**kwargs)
            process = self.process
            timer = threading.Timer(self.values()["worker_timeout_seconds"], process.kill); timer.daemon=True; timer.start()
            try:
                process.stdin.write(json.dumps(job)+"\n"); process.stdin.flush()
                while True:
                    line = process.stdout.readline()
                    if not line: raise HTTPException(504, "Local audio worker stopped or exceeded its deadline; no remote inference was submitted.")
                    if line.startswith("4MY_PROGRESS ") and on_progress:
                        phase = line.removeprefix("4MY_PROGRESS ").strip()
                        if phase in {"recognizing_speech", "transcribing_voice_reference", "loading_voice", "synthesizing_speech"}:
                            on_progress(phase)
                    if line.startswith("4MY_RESULT "): break
                value = json.loads(line[11:])
                if not value.get("ok"): raise HTTPException(502, value.get("error", "Local audio failed"))
                return value["result"]
            finally: timer.cancel()
        finally: self.lock.release()

    def normalize(self, source, destination):
        import wave
        try:
            with wave.open(str(source), "rb") as wave_file:
                if wave_file.getnchannels()==1 and wave_file.getsampwidth()==2 and wave_file.getframerate()==16000:
                    if wave_file.getnframes()/16000 > self.values()["max_audio_seconds"]: raise HTTPException(413,"Audio is too long.")
                    shutil.copyfile(source,destination); return
        except (wave.Error, EOFError): pass
        binary = shutil.which("ffmpeg")
        if not binary: raise HTTPException(503,"FFmpeg is required for non-16kHz-mono-WAV uploads.")
        result = subprocess.run([binary,"-v","error","-nostdin","-y","-protocol_whitelist","file,pipe",
            "-i",str(source),"-t",str(self.values()["max_audio_seconds"]+1),"-ac","1","-ar","16000","-c:a","pcm_s16le",str(destination)],
            capture_output=True,timeout=90)
        if result.returncode: raise HTTPException(422,"The uploaded audio could not be decoded.")
        with wave.open(str(destination),"rb") as wave_file:
            if wave_file.getnframes()/16000 > self.values()["max_audio_seconds"]: raise HTTPException(413,"Audio is too long.")

    async def upload(self, file, destination):
        if not hasattr(file,"read"): raise HTTPException(422,"An audio file is required.")
        total=0
        with Path(destination).open("wb") as output:
            while chunk := await file.read(1024*1024):
                total+=len(chunk)
                if total > self.values()["max_upload_mb"]*1024*1024: raise HTTPException(413,"Audio upload exceeds the configured limit.")
                output.write(chunk)

    async def read_data(self, request):
        # Bound even chunked bodies; cached bytes preserve remote-model fallback.
        limit = self.values()["max_upload_mb"]*1024*1024 + 1024*1024
        chunks=[]; total=0
        async for chunk in request.stream():
            total+=len(chunk)
            if total>limit: raise HTTPException(413,"Audio request exceeds the configured upload limit.")
            chunks.append(chunk)
        request._body=b"".join(chunks)
        try:
            if "application/json" in request.headers.get("content-type",""):
                data=await request.json()
                if not isinstance(data,dict): raise HTTPException(422,"A JSON object is required.")
                return data
            return await request.form()
        except ValueError: raise HTTPException(400,"Malformed audio request.")

    async def maybe_handle(self, request, kind, owner=None, model_override=None, parsed_data=None):
        uid = owner if owner is not None else self.authenticate(request, False)
        values = self.values()
        if not values["enabled"]: raise HTTPException(503, "Local audio is disabled. Enable audio in Local inference → Engine settings.")
        data = parsed_data if parsed_data is not None else await self.read_data(request)
        default = values["stt_model"] if kind=="transcribe" else values["tts_model"]
        requested = str(model_override or data.get("model") or default)
        if owner is None and hasattr(self,"authorize_model"):
            self.authorize_model(request,requested)
        native=getattr(self,"native_localai",None)
        if native:
            selected={"tts-1":"edge-tts","local-whisper":"faster-whisper","whisper-1":"faster-whisper"}.get(requested,requested)
            result=await native.audio(request,kind,selected,uid,data)
            if result is not None:return result
        external = {"edge-tts":"edgetts", "local-edge-tts":"edgetts", "faster-whisper":"whisper", "local-whisper":"whisper"}.get(requested)
        if kind == "transcribe" and not external and requested not in {m["id"] for m in MODELS}:
            options = await self.gateway.whisper_options()
            if any(m["id"] == requested and (m.get("installed") or m.get("loaded")) for m in options.get("models", [])):
                external = "whisper"
        if external:
            if model_override:
                data = dict(data)
                data["model"] = model_override
            return await self.gateway.run(request, external, kind, owner=uid, data=data)
        model = requested or default
        if model not in {m["id"] for m in MODELS}: return None
        if not values["enabled"]: raise HTTPException(503,"Local audio is disabled.")
        if kind=="transcribe" and model!="moonshine-en": raise HTTPException(422,"This model does not transcribe audio.")
        if kind!="transcribe" and model=="moonshine-en": raise HTTPException(422,"This model does not generate speech.")
        output_format=str(data.get("response_format") or ("json" if kind=="transcribe" else "mp3")).lower()
        allowed_formats={"json","verbose_json","text"} if kind=="transcribe" else {"wav","mp3","flac","opus","aac","pcm"}
        if output_format not in allowed_formats: raise HTTPException(422,"Supported formats: "+", ".join(sorted(allowed_formats)))
        if kind!="transcribe" and output_format not in {"wav","pcm"} and not shutil.which("ffmpeg"):
            raise HTTPException(503,"FFmpeg is needed for this format; request wav.")
        request_id = uuid.uuid4().hex
        request.state.tank_request_id = request_id
        started_at = time.perf_counter()
        timings_ms = {}
        source_file = data.get("file")
        input_file = {
            "filename": str(getattr(source_file, "filename", "") or ""),
            "content_type": str(getattr(source_file, "content_type", "") or ""),
            "declared_bytes": int(getattr(source_file, "size", 0) or 0),
        } if kind == "transcribe" and source_file is not None else None
        if self.audit:
            evidence={"model":model, "input_file":input_file,
                      **{k:str(data[k]) for k in ("voice","input","language","response_format","speed") if k in data}}
            request_id = self.audit(request_id, uid, model, kind, "started", evidence, request) or request_id
            request.state.tank_request_id = request_id
        def progress(phase):
            if self.audit:
                self.audit(request_id,uid,model,kind,"progress",{"phase":phase},request)
        try:
            with tempfile.TemporaryDirectory(prefix="request-",dir=self.root/"jobs") as temporary:
                directory=Path(temporary)
                if kind=="transcribe":
                    if not model.startswith("moonshine"): raise HTTPException(422,"This model does not transcribe audio.")
                    source=directory/"input"; wav=directory/"input.wav"
                    phase_started=time.perf_counter()
                    await self.upload(data.get("file"),source)
                    timings_ms["upload"] = round((time.perf_counter()-phase_started)*1000, 2)
                    input_file = {**(input_file or {}), "bytes": source.stat().st_size}
                    phase_started=time.perf_counter()
                    await run_in_threadpool(self.normalize,source,wav)
                    timings_ms["normalize"] = round((time.perf_counter()-phase_started)*1000, 2)
                    import wave
                    with wave.open(str(wav), "rb") as audio_file:
                        audio_duration = round(audio_file.getnframes()/audio_file.getframerate(), 3)
                    phase_started=time.perf_counter()
                    result=await run_in_threadpool(self.call,{"operation":"transcribe","path":str(wav),"language":str(data.get("language") or values["stt_language"])},progress)
                    timings_ms["worker"] = round((time.perf_counter()-phase_started)*1000, 2)
                    response_format=str(data.get("response_format") or "json")
                    if response_format == "text": response=PlainTextResponse(result["text"])
                    elif response_format in {"json","verbose_json"}:
                        response_value={key:value for key,value in result.items() if key!="timings_ms"}
                        response=JSONResponse(response_value if response_format=="verbose_json" else {"text":result["text"]})
                    else: raise HTTPException(422,"Local STT supports json, verbose_json or text.")
                else:
                    text=str(data.get("input") or "").strip()
                    if not text or len(text)>values["max_text_chars"]: raise HTTPException(422,"Speech text is empty or exceeds the configured limit.")
                    engine="pocket" if model=="pocket-tts" else "moonshine"
                    voice=str(data.get("voice") or values["voice"])
                    available=self.voice_list(uid)
                    if not data.get("voice") and not any(v["id"]==voice and v["engine"] in {engine,"custom"} for v in available):
                        voice="alba" if engine=="pocket" else "kokoro_af_heart"
                    reference=next((v for v in self.store().get("voices",[]) if v["id"]==voice and v["user_id"]==uid and not v.get("deleted_at")),None)
                    try: speed=float(data.get("speed",1.0))
                    except (ValueError,TypeError): raise HTTPException(422,"Speed must be a number.")
                    if engine=="pocket" and speed!=1: raise HTTPException(422,"Pocket TTS currently supports only speed=1.")
                    voice_info=next((v for v in available if v["id"]==voice),{})
                    default_language=(voice_info.get("languages") or [values["tts_language"]])[0]
                    job={"operation":"speak","engine":engine,"language":str(data.get("language") or ("english" if engine=="pocket" else default_language)),
                         "text":text,"voice":voice,"output_path":str(directory/"speech.wav"),"speed":speed}
                    if not .25 <= job["speed"] <= 4: raise HTTPException(422,"Speed must be between 0.25 and 4.")
                    if reference:
                        reference_path=directory/"reference.wav"
                        reference_path.write_bytes(self.decrypt((self.root/"voices"/reference["stored_name"]).read_bytes()))
                        job.update(reference_path=str(reference_path),reference_text=reference.get("reference_text",""),voice_id=voice)
                    elif not any(v["id"]==voice and v["engine"]==engine for v in available):
                        raise HTTPException(422,"Select a registered voice for this engine.")
                    selected_device=str(data.get("device") or "default")
                    job["device"]=(values["tts_device"] if engine=="pocket" else "cpu") if selected_device=="default" else selected_device
                    if job["device"] not in {"cpu","cuda"}: raise HTTPException(422,"Choose CPU or NVIDIA GPU.")
                    if engine=="moonshine" and job["device"]!="cpu": raise HTTPException(422,"The bundled Moonshine engine uses CPU.")
                    if job["device"]=="cuda" and not (await run_in_threadpool(self.device_options))["pocket_nvidia_available"]:
                        raise HTTPException(422,"NVIDIA is unavailable in this speech runtime. Select CPU.")
                    phase_started=time.perf_counter()
                    info=await run_in_threadpool(self.call,job,progress)
                    timings_ms["worker"] = round((time.perf_counter()-phase_started)*1000, 2)
                    output_format=str(data.get("response_format") or "mp3").lower()
                    output=directory/"speech.wav"; mime="audio/wav"
                    formats={"mp3":("libmp3lame","audio/mpeg"),"flac":("flac","audio/flac"),"opus":("libopus","audio/ogg"),"aac":("aac","audio/aac")}
                    phase_started=time.perf_counter()
                    progress("encoding_audio")
                    if output_format=="pcm":
                        import wave
                        with wave.open(str(output),"rb") as wav_file: raw=wav_file.readframes(wav_file.getnframes())
                        mime="audio/pcm"
                    elif output_format=="wav": raw=output.read_bytes()
                    elif output_format in formats:
                        if not shutil.which("ffmpeg"): raise HTTPException(503,"FFmpeg is needed for this format; request wav.")
                        codec,mime=formats[output_format]; target=directory/("speech.ogg" if output_format=="opus" else "speech."+output_format)
                        await run_in_threadpool(subprocess.run,[shutil.which("ffmpeg"),"-v","error","-nostdin","-y","-i",str(output),"-c:a",codec,str(target)],check=True,capture_output=True,timeout=90)
                        raw=target.read_bytes()
                    else: raise HTTPException(422,"Supported speech formats: wav, mp3, flac, opus, aac, pcm.")
                    timings_ms["format_conversion"] = round((time.perf_counter()-phase_started)*1000, 2)
                    audio_ext = {"audio/mpeg":"mp3", "audio/wav":"wav", "audio/flac":"flac",
                                 "audio/ogg":"ogg", "audio/aac":"aac", "audio/pcm":"pcm"}.get(mime, "bin")
                    filename = "tankaudio-%s-%s.%s" % (time.strftime("%m%d%y_%H%M%S"), uuid.uuid4().hex[:8], audio_ext)
                    response=Response(raw,media_type=mime,headers={
                        "X-Audio-Sample-Rate":str(info["sample_rate"]),
                        "Content-Disposition":f'inline; filename="{filename}"'})
                timings_ms["total"] = round((time.perf_counter()-started_at)*1000, 2)
                if self.audit: self.audit(request_id,uid,model,kind,"completed",{
                    "http_status":200,"content_type":response.media_type,"bytes":len(response.body),
                    "model":model,"voice":data.get("voice"),"language":data.get("language"),
                    "response_format":output_format if kind!="transcribe" else response_format,
                    "input_file":input_file,"audio_duration_seconds":audio_duration if kind=="transcribe" else None,
                    "timings_ms":timings_ms,"engine_timings_ms":result.get("timings_ms",{}) if kind=="transcribe" else info.get("timings_ms",{})
                },request)
                response.headers["X-Request-ID"]=request_id
                return response
        except Exception as exc:
            if model=="pocket-tts" and "could not download the weights" in str(exc).lower():
                message="Pocket TTS cloning weights are unavailable. Accept the model terms on Hugging Face, save an authorized read token in Local audio, and unload/reload the engine. Built-in Pocket voices may still work."
                with self.state_lock:
                    state=self.store();state["pocket_cloning_error"]=message;self.store(state)
                exc=HTTPException(503,message)
            if self.audit: self.audit(request_id,uid,model,kind,"failed",{"error":str(exc),"http_status":getattr(exc,"status_code",500)},request)
            raise exc

    def purge_speech_jobs(self):
        cutoff = time.monotonic() - 3600
        for ident, job in list(self.speech_jobs.items()):
            if job["state"] != "running" and job["updated"] < cutoff:
                self.speech_jobs.pop(ident)
                (self.root / "speech-results" / (ident + ".enc")).unlink(missing_ok=True)
        # Old encrypted files from a prior process have no active owner/job.
        if time.monotonic() - self.speech_purge_at < 300:
            return
        self.speech_purge_at = time.monotonic()
        for path in (self.root / "speech-results").glob("*.enc"):
            if path.stem not in self.speech_jobs and path.stat().st_mtime < time.time() - 3600:
                path.unlink(missing_ok=True)

    async def synthesize_background(self, request, owner, data, ident, job):
        try:
            response = await self.maybe_handle(request, "speech", owner=owner, parsed_data=data)
            if response is None:
                raise HTTPException(422,"Select a local speech model.")
            if response.status_code >= 400:
                raise HTTPException(response.status_code,"The speech engine could not prepare audio.")
            raw = getattr(response, "body", None)
            if raw is None:
                pieces, total = [], 0
                async for piece in response.body_iterator:
                    total += len(piece)
                    if total > 32*1024*1024:
                        raise HTTPException(413,"Speech output exceeded the 32 MB preview limit.")
                    pieces.append(piece)
                raw = b"".join(pieces)
            if not raw or len(raw) > 32*1024*1024:
                raise HTTPException(413,"Speech output was empty or exceeded the 32 MB preview limit.")
            path = self.root / "speech-results" / (ident + ".enc")
            await run_in_threadpool(path.write_bytes, self.encrypt(raw))
            job.update(state="complete", media_type=response.media_type or "audio/wav",
                       disposition=response.headers.get("content-disposition") or "inline", updated=time.monotonic())
            trace = getattr(request.state,"tank_request_id","")
            if trace and self.audit:
                self.audit(trace,owner,str(data.get("model") or ""),"speech","result_ready",{},request)
        except Exception as error:
            message = getattr(error,"detail",None) or str(error)
            job.update(state="failed",error=str(message),updated=time.monotonic())
        finally:
            job["request_id"] = getattr(request.state,"tank_request_id","")
            job.pop("request",None)
            job.pop("task",None)

    async def start_speech_job(self, request):
        owner = self.authenticate(request, False)
        if not self.values()["enabled"]:
            raise HTTPException(503,"Local audio is disabled.")
        data = await self.read_data(request)
        if not isinstance(data,dict):
            raise HTTPException(422,"Speech preview requires a JSON request.")
        model = str(data.get("model") or self.values()["tts_model"])
        if hasattr(self,"authorize_model"):
            self.authorize_model(request,model)
        if self.values()["max_text_chars"] < len(str(data.get("input") or "")):
            raise HTTPException(422,"Speech text exceeds the configured limit.")
        self.purge_speech_jobs()
        running = [job for job in self.speech_jobs.values() if job["state"]=="running"]
        if len(running)>=3 or any(job["owner"]==owner for job in running):
            raise HTTPException(429,"Wait for the current speech preview to finish.")
        if len(self.speech_jobs)>=36:
            raise HTTPException(429,"The speech preview store is full. Try again after older previews expire.")
        if sum(job["owner"]==owner for job in self.speech_jobs.values())>=12:
            raise HTTPException(429,"The recent speech preview limit is reached. Try again after older previews expire.")
        ident = uuid.uuid4().hex
        background_request = Request({**request.scope, "state":dict(request.scope.get("state", {}))})
        job = {"owner":owner,"state":"running","updated":time.monotonic(),"request":background_request}
        self.speech_jobs[ident]=job
        job["task"]=asyncio.create_task(self.synthesize_background(background_request,owner,data,ident,job))
        return JSONResponse({"job_id":ident,"state":"running"},status_code=202)

    async def speech_job(self, request, ident, download=False):
        owner = self.authenticate(request,False)
        self.purge_speech_jobs()
        job=self.speech_jobs.get(ident)
        if not job or job["owner"]!=owner:
            raise HTTPException(404,"Speech preview expired or the router restarted.")
        pending = job.get("request")
        trace = job.get("request_id") or (getattr(pending.state,"tank_request_id","") if pending else "")
        if download and job["state"]=="complete":
            path=self.root/"speech-results"/(ident+".enc")
            raw=await run_in_threadpool(lambda: self.decrypt(path.read_bytes()))
            if trace:
                request.state.tank_media_parent_id=trace
            return Response(raw,media_type=job["media_type"],headers={
                "Content-Disposition":job["disposition"],"Cache-Control":"no-store",
                **({"X-Request-ID":trace} if trace else {}),
            })
        return JSONResponse({"state":job["state"],"request_id":trace,"error":job.get("error","")},headers={"Cache-Control":"no-store"})

    async def speech_by_request(self, request, request_id):
        owner = self.authenticate(request,False)
        self.purge_speech_jobs()
        for ident,job in self.speech_jobs.items():
            if job["owner"]==owner and job["state"]=="complete" and job.get("request_id")==request_id:
                return await self.speech_job(request,ident,download=True)
        raise HTTPException(404,"This preview is unavailable or expired.")

    def install_routes(self, app):
        self.gateway.install_routes(app)
        @app.get("/api/local-audio/speech/requests/{request_id}")
        async def get_speech_by_request(request_id: str, request: Request):
            return await self.speech_by_request(request,request_id)
        @app.get("/api/local-audio")
        async def status(request: Request):
            return self.public(self.authenticate(request,False))
        @app.put("/api/local-audio/settings")
        async def settings(request: Request):
            self.authenticate(request,True); body=await request.json()
            if not isinstance(body,dict) or set(body)-set(DEFAULTS): raise HTTPException(422,"Unknown audio setting.")
            values={**self.values(),**body}
            if not isinstance(values["enabled"],bool): raise HTTPException(422,"enabled must be boolean.")
            if values["stt_model"] not in {"moonshine-en","faster-whisper"} or values["tts_model"] not in {"moonshine-tts","pocket-tts","edge-tts"}: raise HTTPException(422,"Unknown default model.")
            if values["tts_device"] not in {"cpu","cuda"} or values["whisper_device"] not in {"default","cpu","cuda","auto"}:
                raise HTTPException(422,"Choose a processor from the dropdown.")
            if values["whisper_compute_type"] not in {"default","auto","int8","int8_float32","int8_float16","float16","float32","bfloat16","int8_bfloat16"}:
                raise HTTPException(422,"Choose a supported memory/precision setting.")
            if not isinstance(values["whisper_model"],str) or len(values["whisper_model"])>128 or any(c in values["whisper_model"] for c in ("/","\\","\0")):
                raise HTTPException(422,"Choose a Whisper model from the model list.")
            for name,low,high in (("threads",1,8),("max_upload_mb",1,100),("max_audio_seconds",1,3600),("max_text_chars",1,20000),("worker_timeout_seconds",30,3600)):
                if not isinstance(values[name],int) or not low<=values[name]<=high: raise HTTPException(422,"Invalid "+name)
            with self.state_lock:
                state=self.store();state["settings"]=values;self.store(state)
            return {"settings":values}
        @app.get("/api/local-audio/options")
        async def audio_options(request: Request):
            self.authenticate(request,False)
            hardware=await run_in_threadpool(self.device_options)
            whisper=await self.gateway.whisper_options()
            return {"models":self.model_list(),"hardware":hardware,"whisper":whisper,
                    "notes":{"moonshine":"Uses CPU in the bundled runtime.","edge":"Online service; no local GPU required.",
                             "pocket":"NVIDIA is optional and experimental; it requires a CUDA-enabled PyTorch runtime."}}
        @app.post("/api/local-audio/install")
        async def install(request: Request):
            self.authenticate(request,True); body=await request.json()
            return self.install(pocket=body.get("pocket") is True)
        @app.post("/api/local-audio/unload")
        async def unload(request: Request):
            self.authenticate(request,True);self.unload();return {"unloaded":True}
        @app.put("/api/local-audio/huggingface-access")
        async def huggingface_access(request: Request):
            self.authenticate(request,True);body=await request.json()
            if not isinstance(body,dict): raise HTTPException(422,"A JSON object is required.")
            token=str(body.get("token") or "").strip()
            if token and (not token.startswith("hf_") or len(token)>512): raise HTTPException(422,"Enter a Hugging Face read token, or leave blank to remove it.")
            self.unload()
            with self.state_lock:
                state=self.store()
                state["huggingface_token"]=self.encrypt(token.encode("utf-8")).decode("ascii") if token else ""
                state.pop("pocket_cloning_error",None);self.store(state)
            return {"configured":bool(token),"note":"Encrypted token saved. Model terms still need to be accepted by its owner."}
        @app.get("/api/local-audio/install-log")
        async def install_log(request: Request):
            self.authenticate(request,True)
            path=self.root/"install.log"
            return {"text":path.read_text(encoding="utf-8",errors="replace")[-16000:] if path.exists() else ""}
        @app.post("/api/local-audio/catalog")
        async def catalog(request: Request):
            self.authenticate(request,True)
            result=await run_in_threadpool(self.call,{"operation":"catalog"})
            voices={}
            for language, entries in result.get("tts_voices",{}).items():
                for entry in entries:
                    if not isinstance(entry,dict) or not entry.get("id"): continue
                    ident=entry["id"]
                    voices.setdefault(ident,{"id":ident,"label":ident.replace("_"," "),"engine":"moonshine","languages":[]})
                    voices[ident]["languages"].append(language)
            with self.state_lock:
                state=self.store();state["catalog_voices"]=list(voices.values());state["catalog"]=result;self.store(state)
            return result
        @app.post("/api/local-audio/voices")
        async def voice_upload(request: Request):
            uid=self.authenticate(request,False); form=await self.read_data(request)
            if str(form.get("consent","")).lower() not in {"true","1","on"}: raise HTTPException(422,"Confirm you own or have permission to use the voice.")
            with self.state_lock:
                label=self.checked_voice_label(form.get("label") or "My voice",self.store(),uid)
            ident="voice-"+uuid.uuid4().hex
            with tempfile.TemporaryDirectory(prefix="voice-",dir=self.root/"jobs") as temporary:
                source=Path(temporary)/"input";wav=Path(temporary)/"reference.wav"
                await self.upload(form.get("file"),source);await run_in_threadpool(self.normalize,source,wav)
                import wave
                with wave.open(str(wav),"rb") as f: duration=f.getnframes()/f.getframerate()
                if not 2<=duration<=30: raise HTTPException(422,"Use a clean 2–30 second voice sample.")
                (self.root/"voices"/(ident+".enc")).write_bytes(self.encrypt(wav.read_bytes()))
            voice={"id":ident,"label":label,"engine":"custom","user_id":uid,
                   "stored_name":ident+".enc","reference_text":str(form.get("reference_text") or "")[:2000],"created_at":time.time()}
            with self.state_lock:
                state=self.store()
                try: self.checked_voice_label(label,state,uid)
                except HTTPException:
                    (self.root/"voices"/(ident+".enc")).unlink(missing_ok=True)
                    raise
                state.setdefault("voices",[]).append(voice);self.store(state)
            self.voice_event(request,uid,voice,"voice.saved")
            return {"id":ident,"label":voice["label"]}
        @app.get("/api/local-audio/voices/{voice_id}")
        async def voice_preview(voice_id: str,request: Request):
            uid=self.authenticate(request,False)
            voice=next((v for v in self.store().get("voices",[]) if v["id"]==voice_id and v["user_id"]==uid and not v.get("deleted_at")),None)
            if not voice: raise HTTPException(404,"Voice not found.")
            return Response(self.decrypt((self.root/"voices"/voice["stored_name"]).read_bytes()),media_type="audio/wav")
        @app.patch("/api/local-audio/voices/{voice_id}")
        async def voice_rename(voice_id: str, request: Request):
            uid=self.authenticate(request,False);body=await request.json()
            if not isinstance(body,dict): raise HTTPException(422,"A JSON object is required.")
            with self.state_lock:
                state=self.store()
                voice=next((v for v in state.get("voices",[]) if v["id"]==voice_id and v["user_id"]==uid and not v.get("deleted_at")),None)
                if not voice: raise HTTPException(404,"Voice not found.")
                voice["label"]=self.checked_voice_label(body.get("label"),state,uid,voice_id);self.store(state)
            self.voice_event(request,uid,voice,"voice.renamed")
            return {"id":voice_id,"label":voice["label"]}
        @app.delete("/api/local-audio/voices/{voice_id}")
        async def voice_remove(voice_id: str, request: Request):
            uid=self.authenticate(request,False)
            with self.state_lock:
                state=self.store()
                voice=next((v for v in state.get("voices",[]) if v["id"]==voice_id and v["user_id"]==uid and not v.get("deleted_at")),None)
                if not voice: raise HTTPException(404,"Voice not found.")
                voice["deleted_at"]=time.time();self.store(state)
            self.voice_event(request,uid,voice,"voice.removed")
            return {"id":voice_id,"deleted":True,"recoverable":True}
        @app.post("/api/local-audio/voices/{voice_id}/restore")
        async def voice_restore(voice_id: str, request: Request):
            uid=self.authenticate(request,False)
            with self.state_lock:
                state=self.store()
                voice=next((v for v in state.get("voices",[]) if v["id"]==voice_id and v["user_id"]==uid and v.get("deleted_at")),None)
                if not voice: raise HTTPException(404,"Removed voice not found.")
                self.checked_voice_label(voice["label"],state,uid,voice_id)
                voice.pop("deleted_at");self.store(state)
            self.voice_event(request,uid,voice,"voice.restored")
            return {"id":voice_id,"restored":True}
        @app.post("/api/local-audio/transcribe")
        async def transcribe(request: Request):
            result=await self.maybe_handle(request,"transcribe")
            if result is None: raise HTTPException(422,"Select a local transcription model from /v1/models.")
            return result
        @app.post("/api/local-audio/speech/jobs")
        async def submit_speech_job(request: Request):
            return await self.start_speech_job(request)

        @app.get("/api/local-audio/speech/jobs/{job_id}")
        async def get_speech_job(job_id: str, request: Request, download: bool = False):
            return await self.speech_job(request,job_id,download)

        @app.post("/api/local-audio/speech")
        async def speak(request: Request):
            result=await self.maybe_handle(request,"speech")
            if result is None: raise HTTPException(422,"Select a local speech model from /v1/models.")
            return result
