"""Account-scoped retrieval and exact embedding reuse in PostgreSQL/pgvector."""
import asyncio
import hashlib
import json
import math
import os
from pathlib import Path
import re

import httpx
from fastapi import HTTPException, Request
from starlette.concurrency import run_in_threadpool

MODEL_ALIAS = "tank-vector-embed"


def vector_literal(values, dimensions):
    if not isinstance(values,list) or len(values)!=dimensions:
        raise ValueError("The embedding model returned different dimensions. Select a new index to change models.")
    if any(type(value) not in (int,float) or not math.isfinite(value) for value in values):
        raise ValueError("The embedding contains invalid values.")
    return "[" + ",".join(str(value) for value in values) + "]"


class VectorStore:
    def __init__(self, control):
        self.control = control
        from vector_memory import Memory
        self.memory=Memory(self)
        self.db = control.database
        self.schema = os.getenv("TANK_VECTOR_SCHEMA", "tank_vectors")
        if not re.fullmatch(r"[a-z][a-z0-9_]{0,47}",self.schema):
            raise ValueError("Invalid Tank vector schema name.")
        self.dsn_file = Path(os.getenv("TANK_VECTOR_DSN_FILE") or self.db.path.parent/"vector.dsn")
        with self.db.connect() as connection:
            connection.execute("CREATE TABLE IF NOT EXISTS vector_store_settings (id INTEGER PRIMARY KEY, value_json TEXT NOT NULL)")

    def config(self):
        with self.db.connect() as con:
            row = con.execute("SELECT value_json FROM vector_store_settings WHERE id=1").fetchone()
        return json.loads(row[0]) if row else {"enabled":os.getenv("TANK_VECTOR_MANAGED")=="1","model":"local:minilm","signature":"local:minilm:384","dimensions":384,"cache":True}

    def dsn(self,cfg):
        if cfg.get("dsn_encrypted"):
            return self.db.secret_box.decrypt(cfg["dsn_encrypted"])
        if self.dsn_file.is_file():
            return self.dsn_file.read_text(encoding="utf-8").strip()
        return ""

    def connect(self,cfg):
        import psycopg
        dsn = self.dsn(cfg)
        if not dsn:
            raise ValueError("Enter the PostgreSQL connection string.")
        return psycopg.connect(dsn,connect_timeout=4,options="-c statement_timeout=6000")

    def table(self,name):
        from psycopg import sql
        return sql.Identifier(self.schema,name)

    def initialize(self,cfg):
        from psycopg import sql
        dimensions = int(cfg["dimensions"])
        if not 1<=dimensions<=2000:
            raise ValueError("Select between 1 and 2,000 embedding dimensions.")
        with self.connect(cfg) as con:
            con.execute("SELECT pg_advisory_xact_lock(hashtext(%s))",(self.schema,))
            if not con.execute("SELECT 1 FROM pg_extension WHERE extname='vector'").fetchone():
                raise ValueError("Enable the vector extension in this PostgreSQL database first.")
            con.execute(sql.SQL("CREATE SCHEMA IF NOT EXISTS {}").format(sql.Identifier(self.schema)))
            pin = self.table("index_model")
            con.execute(sql.SQL("CREATE TABLE IF NOT EXISTS {} (id boolean PRIMARY KEY CHECK (id), signature text NOT NULL, dimensions integer NOT NULL)").format(pin))
            con.execute(sql.SQL("INSERT INTO {} VALUES (true,%s,%s) ON CONFLICT DO NOTHING").format(pin),
                        (cfg["signature"],dimensions))
            row = con.execute(sql.SQL("SELECT signature,dimensions FROM {} WHERE id=true").format(pin)).fetchone()
            if row != (cfg["signature"],dimensions):
                raise ValueError("This vector index is pinned to a different embedding model or dimensions. Use a new schema or database.")
            con.execute(sql.SQL("CREATE TABLE IF NOT EXISTS {} (owner bigint NOT NULL, digest text NOT NULL, embedding vector({}) NOT NULL, expires timestamptz NOT NULL, PRIMARY KEY(owner,digest))").format(
                self.table("embedding_cache"),sql.Literal(dimensions)))
            con.execute(sql.SQL("CREATE INDEX IF NOT EXISTS cache_expiry ON {}(expires)").format(self.table("embedding_cache")))
            con.execute(sql.SQL("CREATE TABLE IF NOT EXISTS {} (owner bigint NOT NULL, collection text NOT NULL, id text NOT NULL, content text NOT NULL, embedding vector({}) NOT NULL, PRIMARY KEY(owner,collection,id))").format(
                self.table("documents"),sql.Literal(dimensions)))
            con.execute(sql.SQL("CREATE INDEX IF NOT EXISTS documents_cosine ON {} USING hnsw (embedding vector_cosine_ops)").format(self.table("documents")))

    def cached_vector(self,cfg,owner,digest):
        from psycopg import sql
        with self.connect(cfg) as con:
            row=con.execute(sql.SQL("SELECT embedding::text FROM {} WHERE owner=%s AND digest=%s AND expires>now()").format(
                self.table("embedding_cache")),(owner,digest)).fetchone()
            return json.loads(row[0]) if row else None

    def save_cache(self,cfg,owner,digest,entry):
        from psycopg import sql
        table=self.table("embedding_cache")
        with self.connect(cfg) as con:
            con.execute(sql.SQL("DELETE FROM {} WHERE expires < now()").format(table))
            con.execute(sql.SQL("INSERT INTO {} VALUES (%s,%s,%s::vector,now()+interval '1 day') ON CONFLICT (owner,digest) DO UPDATE SET embedding=excluded.embedding,expires=excluded.expires").format(table),
                        (owner,digest,entry))

    def put_document(self,cfg,owner,collection,ident,content,entry):
        from psycopg import sql
        with self.connect(cfg) as con:
            con.execute(sql.SQL("INSERT INTO {} VALUES (%s,%s,%s,%s,%s::vector) ON CONFLICT(owner,collection,id) DO UPDATE SET content=excluded.content,embedding=excluded.embedding").format(
                self.table("documents")),(owner,collection,ident,content,entry))

    def search(self,cfg,owner,collection,entry,limit):
        from psycopg import sql
        with self.connect(cfg) as con:
            con.execute("SET LOCAL hnsw.iterative_scan = strict_order")
            # Rank within the authenticated collection, even when HNSW would filter its results.
            query=sql.SQL("SELECT id,content,embedding <=> %s::vector AS distance FROM {} WHERE owner=%s AND collection=%s ORDER BY distance LIMIT %s").format(self.table("documents"))
            return [{"id":ident,"content":content,"score":1-distance} for ident,content,distance in con.execute(query,(entry,owner,collection,limit))]

    def model_source(self,cfg):
        chosen = str(cfg["model"])
        if chosen=="local:minilm":
            return None,"local:minilm:384"
        owner = cfg.get("model_owner")
        profile = self.db.resolve_model_profile_by_id(int(owner),int(chosen))
        if not profile or profile.get("capability")!="embeddings":
            raise ValueError("Choose an enabled embeddings profile.")
        from control_plane.router import RouterContext, _join_provider_url
        ctx=RouterContext(user={"id":owner},profile=profile,database=self.db)
        url=_join_provider_url(ctx.base_url,profile.get("endpoint_path") or "embeddings")
        signature = hashlib.sha256(json.dumps([url,ctx.provider_model,profile.get("provider_params") or {}],sort_keys=True).encode()).hexdigest()
        return (url,ctx.provider_model,ctx.provider_secret,profile.get("provider_params") or {}),signature

    async def embed(self,cfg,texts):
        source,signature=self.model_source(cfg)
        if cfg.get("signature")!=signature:
            raise ValueError("The selected embedding profile changed. Restore it or create a new vector index.")
        if source is None:
            runtime=self.control.local_embeddings
            data=await run_in_threadpool(runtime.embed,{"model":runtime.MODEL_ID,"input":texts})
        else:
            endpoint,model,secret,params=source
            headers={"Authorization":"Bearer "+secret} if secret else {}
            async with httpx.AsyncClient(timeout=30,follow_redirects=False) as client:
                reply=await client.post(endpoint,headers=headers,json={**params,"model":model,"input":texts,"encoding_format":"float"})
                reply.raise_for_status()
                data=reply.json()
        rows = sorted(data.get("data") or [],key=lambda item:item.get("index",0))
        vectors = [row["embedding"] for row in rows]
        if len(vectors)!=len(texts):
            raise ValueError("The embedding model did not return a vector per input.")
        for vector in vectors:
            vector_literal(vector,cfg["dimensions"])
        return vectors,data.get("usage") or {}

    async def vectors(self,cfg,owner,texts):
        if len(texts)>32:
            result=[]
            for i in range(0,len(texts),32):
                batch,_=await self.vectors(cfg,owner,texts[i:i+32])
                result.extend(batch)
            return result,{}
        if not cfg.get("enabled"):
            raise HTTPException(503,"Configure and enable Vector storage in Admin.")
        if not cfg.get("cache"):
            vectors,usage=await self.embed(cfg,texts)
            return vectors,usage
        keys=[hashlib.sha256(text.encode()).hexdigest() for text in texts]
        vectors={}
        for digest in set(keys):
            vector=await run_in_threadpool(self.cached_vector,cfg,owner,digest)
            if vector is not None:
                vectors[digest]=vector
        missing={digest:text for digest,text in zip(keys,texts) if digest not in vectors}
        usage={"prompt_tokens":0,"total_tokens":0}
        if missing:
            generated,usage=await self.embed(cfg,list(missing.values()))
            for digest,vector in zip(missing,generated):
                await run_in_threadpool(self.save_cache,cfg,owner,digest,vector_literal(vector,cfg["dimensions"]))
                vectors[digest]=vector
        return [vectors[digest] for digest in keys],usage

    async def public_embed(self,request,payload):
        user=self.control.router.authenticate(request)
        self.control.router.require_model(request,user,MODEL_ALIAS)
        texts=payload.get("input")
        if isinstance(texts,str):
            texts=[texts]
        if not isinstance(texts,list) or not 1<=len(texts)<=128 or any(not isinstance(text,str) or len(text)>16000 for text in texts):
            raise HTTPException(422,"Send one to 128 strings, each up to 16,000 characters.")
        fmt=payload.get("encoding_format","float")
        if fmt not in ("float","base64") or payload.get("dimensions",384) not in (None,384):
            raise HTTPException(422,"Choose float or base64 with 384 dimensions.")
        try:
            vectors,usage=await self.vectors(self.config(),int(user["id"]),texts)
        except Exception as exc:
            raise self.api_error(exc) from exc
        request.state.tank_usage_tokens=int(usage.get("total_tokens") or 0)
        if fmt=="base64":
            import base64,struct
            vectors=[base64.b64encode(struct.pack("<384f",*v)).decode("ascii") for v in vectors]
        return {"object":"list","model":MODEL_ALIAS,"usage":usage or {"prompt_tokens":0,"total_tokens":0},
                "data":[{"object":"embedding","index":index,"embedding":value} for index,value in enumerate(vectors)]}

    def api_error(self,exc):
        if isinstance(exc,HTTPException):
            return exc
        if isinstance(exc,ValueError):
            return HTTPException(422,str(exc))
        return HTTPException(503,"The vector database or selected embedding model is unavailable.")

    def install_routes(self,app):
        self.memory.routes(app)
        console="/api/v15/admin/vector-store"
        at="/api/v15/vector/{collection}"
        def auth(request,write=False):
            if request.headers.get("authorization") or request.headers.get("x-api-key"):
                user=self.control.router.authenticate(request)
                if write and user.get("access_scope") in {"read","read_only"}:
                    raise HTTPException(403,"This key has read-only access.")
                return user
            return self.control.session_user(request,roles=("admin","user") if write else None,csrf=request.method!="GET")
        def name(value):
            if not isinstance(value,str) or not re.fullmatch(r"[A-Za-z0-9_.-]{1,96}",value):
                raise HTTPException(422,"Use a collection or document ID with letters, numbers, dots, underscores or hyphens.")
            return value

        @app.get(console)
        async def configuration(request: Request):
            admin=self.control.session_user(request,roles=("admin",))
            cfg=self.config()
            models=[{"id":"local:minilm","label":"Local MiniLM · CPU","dimensions":384}]
            return {"enabled":cfg["enabled"],"model":cfg["model"],"dimensions":cfg["dimensions"],
                    "cache":cfg.get("cache",True),"configured":bool(self.dsn(cfg)),"schema":self.schema,
                    "models":models,"alias":MODEL_ALIAS,"state":self.memory.state,
                    "index_logs":cfg.get("index_logs",False),"compact":cfg.get("compact",False),
                    "indexed":self.memory.count,"errors":self.memory.errors,"removed":self.memory.removed}

        @app.post(console)
        async def configure(request: Request):
            admin=self.control.session_user(request,roles=("admin",),csrf=True)
            body=await request.json()
            old=self.config()
            model=str(body.get("model") or old["model"])
            try:
                dimensions=384 if model=="local:minilm" else int(body.get("dimensions"))
                if not 1<=dimensions<=2000:
                    raise ValueError("Select between 1 and 2,000 embedding dimensions.")
                cfg={**old,"enabled":bool(body.get("enabled")),"model":model,"dimensions":dimensions,
                     "model_owner":int(admin["id"]),"cache":bool(body.get("cache",True))}
                if model!="local:minilm":raise ValueError("Use the built-in MiniLM model in this preview.")
                cfg.update(index_logs=bool(body.get("index_logs")),compact=bool(body.get("compact")))
                if body.get("dsn"):
                    dsn=str(body["dsn"]).strip()
                    if not dsn.startswith(("postgresql://","postgres://")) or len(dsn)>3000:
                        raise ValueError("Enter a valid PostgreSQL URL.")
                    cfg["dsn_encrypted"]=self.db.secret_box.encrypt(dsn)
                _,cfg["signature"]=self.model_source(cfg)
                if cfg["enabled"]:
                    await self.memory.ready(cfg)
                else:self.memory.state="Off"
                with self.db.connect() as con:
                    con.execute("INSERT INTO vector_store_settings VALUES (1,?) ON CONFLICT(id) DO UPDATE SET value_json=excluded.value_json",
                                (json.dumps(cfg),))
                self.db.audit(int(admin["id"]),"vector.settings",detail={"enabled":cfg["enabled"],"model":model,"dimensions":dimensions})
                return {"enabled":cfg["enabled"],"schema":self.schema,"message":"Vector settings saved and verified." if cfg["enabled"] else "Vector settings saved."}
            except Exception as exc:
                raise self.api_error(exc) from exc

        @app.put(at+"/documents/{document}")
        async def upsert(request: Request,collection: str,document: str):
            user=auth(request,True)
            body=await request.json()
            text=body.get("text")
            if not isinstance(text,str) or not 1<=len(text)<=16000:
                raise HTTPException(422,"Enter document text up to 16,000 characters.")
            owner=int(user["id"])
            collection,document=name(collection),name(document)
            cfg=self.config()
            try:
                vectors,_=await self.vectors(cfg,owner,[text])
                await run_in_threadpool(self.put_document,cfg,owner,collection,document,text,
                                        vector_literal(vectors[0],cfg["dimensions"]))
            except Exception as exc:
                raise self.api_error(exc) from exc
            return {"id":document,"collection":collection}

        @app.post(at+"/search")
        async def query(request: Request,collection: str):
            user=auth(request)
            body=await request.json()
            text=body.get("text")
            if not isinstance(text,str) or not 1<=len(text)<=16000:
                raise HTTPException(422,"Enter search text up to 16,000 characters.")
            owner=int(user["id"])
            collection=name(collection)
            cfg=self.config()
            try:
                limit=max(1,min(25,int(body.get("limit",5))))
                vectors,_=await self.vectors(cfg,owner,[text])
                rows=await run_in_threadpool(self.search,cfg,owner,collection,vector_literal(vectors[0],cfg["dimensions"]),limit)
            except Exception as exc:
                raise self.api_error(exc) from exc
            return {"items":rows}
