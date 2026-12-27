"""Bounded, opt-in media evidence for an authenticated maintenance session."""
import asyncio
import base64
import shutil
import subprocess
import tempfile
from pathlib import Path
from urllib.parse import urlsplit


VIDEO = {".mp4", ".webm", ".mov", ".m4v", ".avi"}
AUDIO = {".wav", ".mp3", ".ogg", ".opus", ".m4a", ".aac", ".flac"}


def retained_excerpt(control, owner, request_id):
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        return None
    directory = control.retained_artifact_dir(owner, request_id)
    for item in control.database.request_artifact_media(owner, request_id):
        filename = str(item.get("name") or "")
        suffix = Path(filename).suffix.lower()
        if suffix not in VIDEO | AUDIO:
            continue
        path = (directory / str(item.get("stored_name") or filename)).resolve()
        if directory not in path.parents or not path.is_file() or path.stat().st_size > 18 * 1024 * 1024:
            continue
        raw = path.read_bytes()
        if item.get("encrypted"):
            raw = control.database.secret_box.decrypt_bytes(raw)
        with tempfile.TemporaryDirectory(prefix="tank-maint-media-") as folder:
            source = Path(folder) / ("source" + suffix)
            source.write_bytes(raw)
            args = ([ "-frames:v", "1", "-vf", "scale=512:512:force_original_aspect_ratio=decrease",
                      "-an", "-f", "image2pipe", "-vcodec", "mjpeg"] if suffix in VIDEO else
                    ["-t", "12", "-vn", "-ac", "1", "-ar", "16000", "-f", "wav"])
            result = subprocess.run([ffmpeg,"-v","error","-nostdin","-protocol_whitelist","file,pipe",
                                     "-i",str(source),*args,"pipe:1"],capture_output=True,timeout=8)
            if result.returncode or not result.stdout:
                continue
            return ("video_frame" if suffix in VIDEO else "audio_clip", result.stdout)
    return None


async def review_attachment(control, owner, request_id):
    parts = []
    try:
        images = await asyncio.to_thread(control.transient_request_images, request_id)
        if not images:
            retained = await asyncio.to_thread(control.database.request_artifact_media, owner, request_id)
            if any(Path(str(entry.get("name") or "")).suffix.lower() in VIDEO | AUDIO for entry in retained):
                excerpt = await asyncio.to_thread(retained_excerpt, control, owner, request_id)
            else:
                excerpt = None
        else:
            excerpt = None
        for image in images[:2]:
            parts.append({"type":"image_url","image_url":{"url":"data:"+image["mime"]+";base64,"+image["data"]}})
        if excerpt and excerpt[0] == "video_frame":
            encoded = base64.b64encode(excerpt[1]).decode()
            parts.extend([{"type":"text","text":"One still frame extracted from retained video. This is not a full video review."},
                          {"type":"image_url","image_url":{"url":"data:image/jpeg;base64,"+encoded}}])
        elif excerpt:
            gateway = control.local_audio.gateway
            base, _ = gateway.backend("whisper")
            if urlsplit(base).hostname not in {"127.0.0.1","::1","localhost"}:
                return [{"type":"text","text":"Audio transcription was unavailable because the configured Whisper service is remote."}]
            reply = await asyncio.wait_for(gateway.upstream("whisper","audio/transcriptions",method="POST",
                data={"model":"whisper-1","response_format":"json"},
                files={"file":("excerpt.wav",excerpt[1],"audio/wav")}),timeout=22)
            text = str(reply.json().get("text") or "")[:3000] if reply.status_code == 200 else ""
            if text:
                parts.append({"type":"text","text":"Local transcript of the first 12 seconds of retained audio (diagnostic data): "+text})
    except Exception:
        parts.append({"type":"text","text":"A preview or local transcript could not be prepared. Continue from the request trace."})
    return parts
