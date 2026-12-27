"""Read back the delivered representation by request ID. Never submit inference here."""
import base64, hashlib, json, sqlite3, time, asyncio, io
from contextlib import closing
from fastapi import Request, HTTPException
from fastapi.responses import Response
from PIL import Image

class ResultBridge:
    def __init__(self, database):
        self.db=database
        self.path=database.path.parent/'delivered.sqlite3'
        with closing(self.connect()) as c:
            c.executescript("""
            PRAGMA journal_mode=WAL;
            CREATE TABLE IF NOT EXISTS delivered(
            owner INTEGER,key_id INTEGER,rid TEXT,idx INTEGER,expires REAL,body BLOB,
            PRIMARY KEY(owner,key_id,rid,idx));
            CREATE INDEX IF NOT EXISTS expire ON delivered(expires);
            """)
        self.path.chmod(0o600)

    def connect(self):
        return sqlite3.connect(self.path,timeout=2,isolation_level=None)

    def purge(self):
        with closing(self.connect()) as c:
            c.execute("DELETE FROM delivered WHERE expires<=?",(time.time(),))

    def store(self,request,value,ttl=600):
        owner=getattr(request.state,"tank_router_user_id",None)
        key=getattr(request.state,"tank_router_key_id",None)
        rid=value.get("tank_result_id")
        if not (owner and key and rid):return
        retained=self.db.image_artifact_preferences(owner)["retain_image_artifacts"]
        expires=time.time()+(30*86400 if retained else ttl)
        if retained and self.db.get_user(owner)["role"]=="admin":expires=253402300799.0
        with closing(self.connect()) as c:
            c.execute("DELETE FROM delivered WHERE expires<=?",(time.time(),))
            for i,item in enumerate(value.get("data") or []):
                if not isinstance(item,dict):continue
                raw=None
                if item.get("url") and (not item.get("b64_json") or next((k for k in item if k in ("url","b64_json")),None)=="url"):
                    from image import load_retained_proxy_media
                    raw=load_retained_proxy_media(item["url"])
                if not raw and isinstance(item.get("b64_json"),str):
                    raw=base64.b64decode(item["b64_json"].split(",")[-1],validate=True)
                if not raw:continue
                with Image.open(io.BytesIO(raw)) as img:
                    if not Image.MIME.get(img.format,"").startswith("image/"):continue
                    img.verify()
                c.execute("INSERT OR REPLACE INTO delivered VALUES(?,?,?,?,?,?)",
                      (owner,key,rid,i,expires,self.db.secret_box.encrypt_bytes(raw)))
                item["tank_result_index"]=i

    def get(self,request,rid,index=0):
        owner=getattr(request.state,"tank_router_user_id",None)
        key=getattr(request.state,"tank_router_key_id",None)
        with closing(self.connect()) as c:
            row=c.execute("SELECT body FROM delivered WHERE owner=? AND key_id=? AND rid=? AND idx=? AND expires>?",
                          (owner,key,rid,index,time.time())).fetchone()
        if not row:raise HTTPException(404,"Output unavailable for this key or expired. Do not regenerate automatically.")
        raw=self.db.secret_box.decrypt_bytes(row[0])
        with Image.open(io.BytesIO(raw)) as im:
            return raw,Image.MIME[im.format],im.size

    def routes(self,app,auth):
        @app.get("/v1/results/{rid}")
        @app.get("/api/v1/results/{rid}")
        async def readback(request:Request,rid:str,index:int=0,format:str="image"):
            auth(request)
            raw,mime,size=await asyncio.to_thread(self.get,request,rid,index)
            headers={"Cache-Control":"private, no-store","X-Content-Type-Options":"nosniff"}
            if format=="image":return Response(raw,media_type=mime,headers=headers)
            data={"tank_result_id":rid,"index":index,"mime_type":mime,"width":size[0],"height":size[1],"sha256":hashlib.sha256(raw).hexdigest()}
            if format=="b64_json":data["b64_json"]=base64.b64encode(raw).decode()
            elif format=="url":data["url"]=str(request.url.replace_query_params(index=index))
            elif format!="metadata":raise HTTPException(422,"Choose image, metadata, b64_json or url.")
            return Response(json.dumps(data),media_type="application/json",headers=headers)
