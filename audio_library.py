"""Account-owned Playground results, separate from expiring speech jobs."""
import sqlite3
import time
import uuid

from fastapi import HTTPException, Request
from fastapi.responses import Response

TYPES = {"audio/mpeg": "mp3", "audio/wav": "wav", "audio/x-wav": "wav", "audio/ogg": "ogg",
         "audio/flac": "flac", "audio/aac": "aac", "audio/mp4": "m4a", "audio/webm": "webm",
         "text/plain": "txt"}
MAX_ITEM = 32 * 1024 * 1024
MAX_ACCOUNT = 256 * 1024 * 1024


def install_audio_library(app, control):
    database = control.database
    audio = control.local_audio
    with database.connect() as conn:
        conn.execute("""CREATE TABLE IF NOT EXISTS audio_outputs (
            id TEXT PRIMARY KEY, user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            created REAL NOT NULL, model TEXT NOT NULL, label TEXT NOT NULL, mime TEXT NOT NULL,
            size INTEGER NOT NULL, request_id TEXT NOT NULL, ciphertext BLOB NOT NULL)""")
        conn.execute("CREATE INDEX IF NOT EXISTS audio_outputs_owner ON audio_outputs(user_id,created DESC)")

    @app.get("/api/v15/audio-library")
    def library(request: Request):
        owner = control.session_user(request)["id"]
        with database.connect() as conn:
            rows = conn.execute("""SELECT id,created,model,label,mime,size,request_id FROM audio_outputs
                                   WHERE user_id=? ORDER BY created DESC""", (owner,)).fetchall()
        return {"items": [dict(row) for row in rows]}

    @app.post("/api/v15/audio-library")
    async def store(request: Request):
        from starlette.concurrency import run_in_threadpool
        owner = control.session_user(request, roles=("admin","user"), csrf=True)["id"]
        form = await request.form()
        job_id = str(form.get("job") or "")
        model = str(form.get("model") or "Playground").strip()[:160]
        label = str(form.get("label") or model).strip()[:120]
        trace = str(form.get("request_id") or "")[:80]
        if job_id:
            result = await audio.speech_job(request, job_id, download=True)
            if result.media_type == "application/json":
                raise HTTPException(409,"Wait for your speech preview to complete.")
            data = result.body
            mime = str(result.media_type or "").split(";")[0]
            trace = result.headers.get("x-request-id","")
        elif "transcript" in form:
            data = str(form["transcript"]).strip().encode()
            mime = "text/plain"
        else:
            upload = form.get("file")
            if not hasattr(upload, "read"):
                raise HTTPException(422,"Select a completed audio run to save.")
            try:
                data = await upload.read(MAX_ITEM+1)
                mime = str(upload.content_type or "").split(";")[0]
            finally:
                await upload.close()
            if not mime.startswith("audio/"):
                raise HTTPException(422,"Choose an audio file.")
        if not data or len(data)>MAX_ITEM or mime not in TYPES:
            raise HTTPException(422,"Choose a supported audio output or transcript up to 32 MB.")
        ident = uuid.uuid4().hex
        def persist():
            ciphertext = audio.encrypt(data)
            with database.connect() as conn:
                conn.execute("BEGIN IMMEDIATE")
                count, used = conn.execute("SELECT COUNT(*),COALESCE(SUM(size),0) FROM audio_outputs WHERE user_id=?", (owner,)).fetchone()
                if count>=200 or used+len(data)>MAX_ACCOUNT:
                    raise HTTPException(409,"Your output library is full. Remove an older item in Workspace and save again.")
                conn.execute("INSERT INTO audio_outputs VALUES(?,?,?,?,?,?,?,?,?)",
                             (ident,owner,time.time(),model,label,mime,len(data),trace,ciphertext))
        await run_in_threadpool(persist)
        return {"id":ident}

    @app.get("/api/v15/audio-library/{ident}")
    def retrieve(ident: str, request: Request, download: bool=False):
        owner = control.session_user(request)["id"]
        with database.connect() as conn:
            row = conn.execute("SELECT mime,ciphertext FROM audio_outputs WHERE id=? AND user_id=?", (ident,owner)).fetchone()
        if not row:
            raise HTTPException(404,"Output unavailable.")
        mime = row["mime"]
        disposition = "attachment" if download else "inline"
        return Response(audio.decrypt(row["ciphertext"]),media_type=mime,headers={
            "Cache-Control":"private, no-store", "X-Content-Type-Options":"nosniff",
            "Content-Disposition":f'{disposition}; filename="playground-{ident}.{TYPES[mime]}"'})

    @app.delete("/api/v15/audio-library/{ident}")
    def remove(ident: str, request: Request):
        owner = control.session_user(request,roles=("admin","user"),csrf=True)["id"]
        with database.connect() as conn:
            if not conn.execute("DELETE FROM audio_outputs WHERE id=? AND user_id=?", (ident,owner)).rowcount:
                raise HTTPException(404,"Output unavailable.")
        return {"deleted":True}
