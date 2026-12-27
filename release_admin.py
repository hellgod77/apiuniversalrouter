"""Account maintenance and operator-initiated signed releases."""
import asyncio, json, os, shutil, sqlite3, time
from contextlib import closing
from pathlib import Path
from fastapi import HTTPException, Request

def purge(db,owner,kind):
    folder=db.path.parent
    if kind=="media":
        root=folder/"retained"/str(int(owner))
        if root.is_symlink() or root.parent.is_symlink():raise ValueError("Unexpected retained media path")
        if root.exists():shutil.rmtree(root)
        if (folder/"delivered.sqlite3").exists():
            with closing(sqlite3.connect(folder/"delivered.sqlite3")) as conn,conn:
                conn.execute("DELETE FROM delivered WHERE owner=?",(owner,))
        with db.connect() as c:
            c.execute("DELETE FROM request_artifacts WHERE user_id=?",(owner,))
    elif kind=="connections":
        with db.connect() as c:
            c.execute("UPDATE provider_accounts SET secret_encrypted='', config_json='{}', enabled=0 WHERE user_id=?",(owner,))
    else:raise ValueError("Choose media or connections")
    db.audit(owner,"account.purge."+kind,detail={"account":owner})

def install_routes(app,control):
    from control_plane.router import CAPABILITY_PATHS
    from fastapi.responses import JSONResponse

    @app.middleware("http")
    async def shortcuts(request:Request,call_next):
        path=request.scope["path"]
        if request.method=="POST" and path.startswith(("/api/r/","/api/v1/r/","/v1/r/")):
            slug=path.split("/r/",1)[1]
            with control.database.connect() as c:
                link=c.execute("""SELECT l.capability,r.public_id,r.id FROM model_links l
                    JOIN model_routers r ON r.id=l.router_id WHERE slug=? AND r.enabled=1""",(slug,)).fetchone()
            if not link or link[0] not in CAPABILITY_PATHS:
                return JSONResponse({"error":{"message":"Unknown model shortcut."}},404)
            request.state.tank_shortcut=(link[1],link[2])
            path="/v1"+CAPABILITY_PATHS[link[0]]
            request.scope.update(path=path,raw_path=path.encode())
        return await call_next(request)

    @app.post("/api/v15/account/purge")
    async def clear(request:Request):
        user=control.session_user(request,csrf=True)
        body=await request.json()
        if body.get("confirm")!="PURGE" or body.get("kind") not in ("media","connections"):
            raise HTTPException(422,"Confirm which account data to erase.")
        await asyncio.to_thread(purge,control.database,int(user["id"]),body["kind"])
        return {"message":"Cleared the selected data from your account."}

    @app.get("/api/v15/admin/event-options")
    @app.post("/api/v15/admin/event-options")
    async def log_policy(request:Request):
        write=request.method=="POST"
        user=control.session_user(request,roles=("admin",),csrf=write)
        body=await request.json() if write else {}
        with control.database.connect() as c:
            if write:
                if body.get("level") not in ("all","problems"):raise HTTPException(422,"Invalid logging choice.")
                c.execute("INSERT OR REPLACE INTO event_options VALUES(1,?)",(body["level"],))
                control.database._audit_in_connection(c,user["id"],"event.policy","logs","1",{"level":body["level"]},"")
            row=c.execute("SELECT level FROM event_options WHERE id=1").fetchone()
        return {"level":row[0] if row else "all"}

    @app.get("/api/v15/admin/updates/status")
    async def status(request:Request):
        control.session_user(request,roles=("admin",))
        status=control.database.path.parent/"updates"/"status.json"
        return json.loads(status.read_text()) if status.is_file() else {}

    @app.post("/api/v15/admin/updates/prepare")
    async def prepare(request:Request):
        import bundle_update as b, update
        user=control.session_user(request,roles=("admin",),csrf=True)
        form=await request.form()
        upload=form.get("archive")
        url=str(form.get("url") or "").strip()
        expected=str(form.get("apply") or "")
        try:
            if getattr(upload,"filename",None):
                data=await upload.read(b.LIMIT+1)
            else:
                if not url:
                    meta=await asyncio.to_thread(update.index,update.DEFAULT,"v15")
                    url=update.DEFAULT+"/"+meta["archive"]
                data=await asyncio.to_thread(update.read,url,b.LIMIT)
            manifest=await asyncio.to_thread(b.inspect_zip,data)
            old=json.loads((b.ROOT/b.META).read_text())["sha256"]
            new=manifest["sha256"]
            changed=[n for n in new if new[n]!=old.get(n)]
            removed=sorted(set(old)-set(new))
            digest=update.digest(data)
            if not expected:
                return {"release":manifest["release"],"changed":changed,"removed":removed,"digest":digest}
            if expected!=digest:raise ValueError("The package changed. Preview it again.")
            cfg=dict(old=str(b.ROOT),db=str(control.database.path),unit=os.getenv("TANK_SERVICE_UNIT"),
                     port=int(os.getenv("PORT","8766")),base=os.getenv("TANK_PUBLIC_BASE_PATH",""))
            await asyncio.to_thread(b.queue,data,cfg)
            control.database.audit(user["id"],"update.queued",detail={"release":manifest["release"],"digest":digest})
            return {"message":"Update queued. After restart, check Admin for the result."}
        except Exception as e:
            msg=str(e) if isinstance(e,ValueError) else "Check the signed ZIP, HTTPS source or pending update."
            folder=control.database.path.parent/"updates"
            folder.mkdir(exist_ok=True,mode=0o700)
            if not (folder/"pending").exists():b.notify(folder,"Update refused. "+msg[:240])
            raise HTTPException(422,msg[:240]) from e
