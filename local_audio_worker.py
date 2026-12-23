"""Isolated local audio worker. Optional engines never import into the router."""
import array
import contextlib
import dataclasses
import json
import os
import subprocess
import sys
import time
import wave
from pathlib import Path

STT = {}
TTS = {}
VOICES = {}
PROTOCOL = sys.stdout


def progress(stage):
    print("4MY_PROGRESS " + stage, file=PROTOCOL, flush=True)

def wav_samples(path):
    from moonshine_voice import load_wav_file
    return load_wav_file(str(path))

def run(job):
    operation = job["operation"]
    if operation == "catalog":
        import moonshine_voice as mv
        value={"stt_languages": mv.supported_languages(), "tts_languages": mv.list_tts_languages(),
               "tts_voices": mv.get_tts_voice_catalog()}
        return json.loads(json.dumps(value,default=lambda item: dataclasses.asdict(item) if dataclasses.is_dataclass(item) else str(item)))
    if operation == "transcribe":
        from moonshine_voice import Transcriber, get_model_for_language
        language = job.get("language") or "en"
        if job.get("report_progress", True): progress("recognizing_speech")
        model_load_started = time.perf_counter()
        if language not in STT:
            for old in STT.values(): old.close()
            STT.clear()
            path, arch = get_model_for_language(language)
            STT[language] = Transcriber(model_path=path, model_arch=arch)
        model_load_ms = round((time.perf_counter() - model_load_started) * 1000, 2)
        audio_load_started = time.perf_counter()
        audio, rate = wav_samples(job["path"])
        audio_load_ms = round((time.perf_counter() - audio_load_started) * 1000, 2)
        inference_started = time.perf_counter()
        transcript = STT[language].transcribe_without_streaming(audio, sample_rate=rate)
        inference_ms = round((time.perf_counter() - inference_started) * 1000, 2)
        return {"text": " ".join(line.text.strip() for line in transcript.lines).strip(),
                "language": language, "duration": len(audio) / rate,
                "timings_ms": {"model_load": model_load_ms, "audio_decode": audio_load_ms,
                               "inference": inference_ms},
                "segments": [{"start": line.start_time, "end": line.start_time + line.duration, "text": line.text}
                             for line in transcript.lines]}
    engine, language, voice = job.get("engine", "moonshine"), job.get("language") or "en", job.get("voice") or "kokoro_af_heart"
    device = job.get("device", "cpu")
    if device not in {"cpu", "cuda"}: raise ValueError("Choose CPU or NVIDIA GPU.")
    if engine == "moonshine" and device != "cpu": raise ValueError("The bundled Moonshine runtime uses CPU; select Pocket TTS for optional NVIDIA acceleration.")
    cache_key = (engine, language, voice, job.get("voice_id", ""), device)
    if engine == "moonshine":
        from moonshine_voice import TextToSpeech
        model_load_started = time.perf_counter()
        if cache_key not in TTS:
            for old in TTS.values():
                if hasattr(old, "close"): old.close()
            TTS.clear()
            transcript = str(job.get("reference_text") or "").strip()
            if job.get("reference_path") and not transcript:
                progress("transcribing_voice_reference")
                reference = run({"operation": "transcribe", "language": language,
                                 "path": job["reference_path"], "report_progress": False})
                transcript = reference["text"].strip()
                if not transcript:
                    raise ValueError("No speech was recognized in the reference clip. Use a clear sample with its spoken words.")
            progress("loading_voice")
            synth = TextToSpeech().language(language)
            if job.get("reference_path"):
                synth.cloning().load()
                synth.clone_from(job["reference_path"], transcript=transcript)
            else:
                synth.voice(voice).load()
            TTS[cache_key] = synth
        model_load_ms = round((time.perf_counter() - model_load_started) * 1000, 2)
        synthesis_started = time.perf_counter()
        progress("synthesizing_speech")
        samples, rate = TTS[cache_key].synthesize(job["text"], speed=job.get("speed", 1.0))
        synthesis_ms = round((time.perf_counter() - synthesis_started) * 1000, 2)
    elif engine == "pocket":
        import torch
        from pocket_tts import TTSModel
        torch.set_num_threads(int(os.environ.get("OMP_NUM_THREADS", "2")))
        if device == "cuda" and not torch.cuda.is_available():
            raise ValueError("NVIDIA is not available in the Pocket TTS runtime. Choose CPU or install a compatible CUDA-enabled PyTorch runtime.")
        model_load_started = time.perf_counter()
        if cache_key not in TTS:
            TTS.clear(); VOICES.clear()
            progress("loading_voice")
            model = TTSModel.load_model(language=language)
            if device == "cuda": model = model.to("cuda")
            TTS[cache_key] = model
            VOICES[cache_key] = model.get_state_for_audio_prompt(job.get("reference_path") or voice)
        model_load_ms = round((time.perf_counter() - model_load_started) * 1000, 2)
        model = TTS[cache_key]
        synthesis_started = time.perf_counter()
        progress("synthesizing_speech")
        samples = model.generate_audio(VOICES[cache_key], job["text"]).detach().cpu().tolist()
        synthesis_ms = round((time.perf_counter() - synthesis_started) * 1000, 2)
        rate = model.sample_rate
    else:
        raise ValueError("Unsupported local audio engine")
    pcm = array.array("h", (max(-32768, min(32767, int(float(value) * 32767))) for value in samples))
    if sys.byteorder != "little": pcm.byteswap()
    with wave.open(job["output_path"], "wb") as output:
        output.setnchannels(1); output.setsampwidth(2); output.setframerate(rate); output.writeframes(pcm.tobytes())
    return {"sample_rate": rate, "duration": len(samples) / rate, "engine": engine,
            "timings_ms": {"model_load": model_load_ms, "synthesis": synthesis_ms}}

if __name__ == "__main__":
    if "--capabilities" in sys.argv:
        value={"pocket_nvidia_available":False,"moonshine_nvidia_available":False,
               "pocket_cuda_diagnostic":"PyTorch is not installed.","moonshine_processor":"CPU"}
        try:
            import torch
            value["pocket_nvidia_available"]=bool(torch.cuda.is_available())
            if value["pocket_nvidia_available"]:
                value["pocket_cuda_diagnostic"]=""
            elif not torch.version.cuda:
                value["pocket_cuda_diagnostic"]="Pocket TTS is installed with CPU-only PyTorch."
            else:
                value["pocket_cuda_diagnostic"]=f"PyTorch CUDA {torch.version.cuda} cannot access a compatible NVIDIA device."
            value["nvidia_names"]=[torch.cuda.get_device_name(i) for i in range(torch.cuda.device_count())] if value["pocket_nvidia_available"] else []
        except ImportError: pass
        print(json.dumps(value));sys.exit(0)
    for line in sys.stdin:
        try:
            with contextlib.redirect_stdout(sys.stderr):
                result = run(json.loads(line))
            reply = {"ok": True, "result": result}
        except Exception as exc:
            print(type(exc).__name__ + ": " + str(exc), file=sys.stderr, flush=True)
            reply = {"ok": False, "error": type(exc).__name__ + ": " + str(exc)}
        print("4MY_RESULT " + json.dumps(reply, default=str), flush=True)
