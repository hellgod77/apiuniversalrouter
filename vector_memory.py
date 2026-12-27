"""WSL preview. Memory is local, opt-in and bounded by authenticated key."""
import asyncio
import hashlib
import math
import re
import time
import uuid
from fastapi import HTTPException,Request

def clean(text):
    text=re.sub(r'(?i)\b(?:bearer\s+\S+|(?:tank_sk_|sk-|hf_|ghp_)[\w.-]+|data:\S+;base64,\S+)','[removed]',text)
    return re.sub(r'(?i)\b(password|api[_-]?key|access[_-]?token|secret)\s*[:=]\s*\S+',r'\1=[removed]',text).strip()[:1200]

def question(payload):
    if not isinstance(payload,dict):return ''
    rows=payload.get('messages') or payload.get('input') or payload.get('prompt')
    if isinstance(rows,str):return clean(rows)
    if isinstance(rows,list):
        for m in reversed(rows):
            if isinstance(m,dict) and m.get('role')=='user':
                v=m.get('content')
                if isinstance(v,list):v=' '.join(str(p.get('text','')) for p in v if isinstance(p,dict) and p.get('type') in ('text','input_text'))
                return clean(v) if isinstance(v,str) else ''
    return ''

async def compact(store,cfg,uid,payload):
    # Only rank whole pairs supplied in this request. Never add a different conversation.
    if any(k in payload for k in ('tools','functions','previous_response_id','conversation')):return
    field='messages' if 'messages' in payload else 'input'
    rows=payload.get(field)
    if not isinstance(rows,list) or not 15<=len(rows)<=129:return
    if any(not isinstance(m,dict) or not isinstance(m.get('content'),str) or
           set(m)-{'role','content','type'} or m.get('type','message')!='message' for m in rows):return
    start=0
    while start<len(rows) and rows[start]['role'] in ('system','developer'):start+=1
    chain=rows[start:]
    if len(chain)<15 or len(chain)%2!=1 or any(m['role']!=('user' if i%2==0 else 'assistant') for i,m in enumerate(chain)):return
    if sum(len(m['content']) for m in chain)<6000:return
    pairs=[chain[i:i+2] for i in range(0,len(chain)-7,2)]
    if len(pairs)<4:return
    vecs,_=await store.vectors(cfg,uid,[clean(chain[-1]['content'])]+[clean(p[0]['content']+' '+p[1]['content']) for p in pairs])
    def cosine(x,y):
        return sum(a*b for a,b in zip(x,y))/max(1e-12,math.hypot(*x)*math.hypot(*y))
    best=sorted(range(len(pairs)),key=lambda i:cosine(vecs[0],vecs[i+1]),reverse=True)[:3]
    keep=rows[:start]+[m for i in sorted(best) for m in pairs[i]]+chain[-7:]
    return {**payload,field:keep},len(rows)-len(keep)

class Memory:
    def __init__(self,store):
        self.store=store
        self.queue=asyncio.Queue(maxsize=64)
        self.state='Off'
        self.count=self.errors=self.removed=0
        self.busy=asyncio.Lock()
    def create(self,cfg):
        from psycopg import sql
        self.store.initialize(cfg)
        with self.store.connect(cfg) as con:
            con.execute(sql.SQL("""CREATE TABLE IF NOT EXISTS {} (owner bigint, key_id bigint,
            request_id text, created timestamptz default now(), model text, status int, capability text,
            excerpt text, embedding vector(384), primary key(owner,key_id,request_id))""").format(self.store.table("request_memory")))
            con.execute(sql.SQL("CREATE INDEX IF NOT EXISTS memory_expiry ON {}(created)").format(self.store.table("request_memory")))
    async def ready(self,cfg):
        if cfg.get("model")!="local:minilm":raise ValueError("This preview uses local MiniLM only.")
        await asyncio.to_thread(self.create,cfg)
        await self.store.embed(cfg,["Tank vector health"])
        self.state="Ready"
    async def boot(self):
        cfg=self.store.config()
        if not cfg.get('enabled'):return
        self.state='Starting local model'
        try:await self.ready(cfg)
        except Exception as e:
            self.state='Check failed · '+type(e).__name__
            self.store.control.logger.warning("Local vector setup failed (%s)",type(e).__name__)
    async def before(self,request,context,payload,cap):
        try:
            cfg=self.store.config()
            if not cfg.get('enabled') or self.state!='Ready' or cfg.get('model')!='local:minilm':return
            if cap not in ('chat','completions','responses','images.generate','images.edit','video.generate','video.edit'):return
            uid=int(context.user['id']);kid=int(context.user['router_key_id'])
            q=question(payload)
            if not q:return
            if cfg.get('index_logs') and payload.get('store') is not False:
                request.state.vector_event=(uid,kid,str(getattr(request.state,'tank_request_id',None) or uuid.uuid4().hex),str(payload.get('model',''))[:150],cap,q)
            if cfg.get('compact') and cap in ('chat','responses') and not getattr(request.state,'tank_prepared_payload',None) and payload.get('store') is not False:
                if self.busy.locked():return
                async with self.busy:
                    result=await asyncio.wait_for(compact(self.store,cfg,uid,payload),timeout=3)
                if result:
                    request.state.tank_prepared_payload,n=result
                    request.state.tank_context_compaction={'removed_messages':n,'strategy':'local-semantic'}
                    self.removed+=n
        except Exception:self.errors+=1
    def finish(self,request,status):
        item=getattr(request.state,'vector_event',None)
        if item:
            try:self.queue.put_nowait((*item,status))
            except asyncio.QueueFull:self.errors+=1
    def save(self,cfg,event,vec):
        from psycopg import sql
        uid,kid,rid,model,cap,q,status=event
        value=self.store.db.secret_box.encrypt(q)
        with self.store.connect(cfg) as con:
            con.execute(sql.SQL("INSERT INTO {}(owner,key_id,request_id,model,capability,excerpt,status,embedding) VALUES (%s,%s,%s,%s,%s,%s,%s,%s::vector) ON CONFLICT DO NOTHING").format(self.store.table("request_memory")),(uid,kid,rid,model,cap,value,status,str(vec)))
    def purge(self,cfg):
        from psycopg import sql
        with self.store.connect(cfg) as con:
            con.execute(sql.SQL("DELETE FROM {} WHERE created < now()-interval '7 days'").format(self.store.table("request_memory")))
            con.execute(sql.SQL("DELETE FROM {} WHERE expires<=now()").format(self.store.table("embedding_cache")))
    async def worker(self):
        await self.boot()
        due=0
        while True:
            try:
                if self.state=='Ready' and time.monotonic()>=due:
                    due=time.monotonic()+900
                    await asyncio.to_thread(self.purge,self.store.config())
                event=await asyncio.wait_for(self.queue.get(),60)
                try:
                    cfg=self.store.config()
                    if cfg.get('enabled') and cfg.get('index_logs') and self.state=='Ready':
                        async with self.busy:
                            vectors,_=await self.store.vectors(cfg,event[0],[event[5]])
                        await asyncio.to_thread(self.save,cfg,event,vectors[0])
                        self.count+=1
                finally:self.queue.task_done()
            except asyncio.TimeoutError:continue
            except Exception:self.errors+=1
    def find(self,cfg,owner,key,vec):
        from psycopg import sql
        with self.store.connect(cfg) as con:
            rows=con.execute(sql.SQL("""SELECT request_id,model,status,capability,excerpt,created FROM {}
                WHERE owner=%s AND key_id=%s AND created>now()-interval '7 days'
                ORDER BY embedding <=> %s::vector LIMIT 6""").format(self.store.table('request_memory')),(owner,key,str(vec)))
            return [dict(request_id=r,model=m,status=s,capability=c,prompt=self.store.db.secret_box.decrypt(q),created=t.isoformat()) for r,m,s,c,q,t in rows]
    def routes(self,app):
        @app.post('/api/v16/memory/search')
        async def search(request:Request):
            user=self.store.control.router.authenticate(request)
            self.store.control.router.require_model(request,user,'tank-vector-embed')
            cfg=self.store.config()
            if not cfg.get('enabled') or not cfg.get('index_logs') or self.state!='Ready':raise HTTPException(503,'Request indexing is off or unavailable.')
            text=(await request.json()).get('text')
            if not isinstance(text,str) or not text.strip() or len(text)>1200:raise HTTPException(422,'Supply a short search phrase.')
            vecs,_=await self.store.vectors(cfg,int(user['id']),[clean(text)])
            return {'matches':await asyncio.to_thread(self.find,cfg,int(user['id']),int(user['router_key_id']),vecs[0])}
