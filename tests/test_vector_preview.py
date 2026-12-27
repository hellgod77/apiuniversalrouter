import asyncio,base64
from types import SimpleNamespace as Obj
from vector_memory import Memory,compact,question
from vector_store import VectorStore
import pytest
from fastapi import HTTPException

class Local:
    def config(self):
        return dict(enabled=True,index_logs=True,compact=True,model="local:minilm")
    async def vectors(self,cfg,owner,texts):
        return [[1.,0.] if 'needle' in t else [0.,1.] for t in texts],{}

def conversation():
    rows=[dict(role='system',content='do this')]
    for n in range(10):
        rows.extend([dict(role='user',content=('needle' if n==5 else str(n))+'x'*750),dict(role='assistant',content='reply'+str(n))])
    return {'messages':rows+[dict(role='user',content='needle?')]}

def test_only_related_whole_turns():
    p=conversation()
    new,removed=asyncio.run(compact(Local(),{},1,p))
    assert removed==8 and new['messages'][-7:]==p['messages'][-7:]
    assert new['messages'][0]==p['messages'][0] and p['messages'][12] in new['messages']
    assert len(p['messages'])==22
    assert not asyncio.run(compact(Local(),{},1,{**p,'tools':[{}]}))
    p['messages'][1]['content']=[dict(type='image_url',image_url='secret')]
    assert not asyncio.run(compact(Local(),{},1,p))

def test_events():
    async def run():
        m=Memory(Local());m.state='Ready'
        request=Obj(state=Obj(tank_request_id="123"))
        user=Obj(user={'id':3,'router_key_id':9})
        assert 'abc' not in question({'input':'Bearer abc'})
        await m.before(request,user,{'prompt':'test','store':False},'images.generate')
        m.finish(request,200)
        assert m.queue.empty()
        await m.before(request,user,conversation(),'chat')
        m.finish(request,429)
        row=m.queue.get_nowait()
        assert row[:3]==(3,9,'123') and row[-2:]==('needle?',429)
    asyncio.run(run())

def test_openai_and_grants():
    store=object.__new__(VectorStore)
    store.config=lambda:{'enabled':True}
    router=Obj(authenticate=lambda req:dict(id=2))
    store.control=Obj(router=router)
    def grant(req,user,alias):
        if not req.allowed:raise HTTPException(403,'denied')
        assert alias=='tank-vector-embed'
    router.require_model=grant
    async def vectors(cfg,uid,texts):
        assert uid==2
        return [[0.]*384 for i in texts],{}
    store.vectors=vectors
    req=Obj(allowed=True,state=Obj())
    for fmt in ['float','base64']:
        result=asyncio.run(store.public_embed(req,dict(input=['abc'],encoding_format=fmt)))
        v=result['data'][0]['embedding']
        assert len(v)==384 if fmt=='float' else len(base64.b64decode(v))==384*4
    req.allowed=False
    with pytest.raises(HTTPException):asyncio.run(store.public_embed(req,dict(input='abc')))

def test_exact_cache_per_owner():
    store=object.__new__(VectorStore)
    cache={};calls=[]
    store.cached_vector=lambda cfg,owner,d:cache.get((owner,d))
    import json
    def save(cfg,owner,d,v):cache[owner,d]=json.loads(v)
    store.save_cache=save
    async def embed(cfg,inputs):
        calls.extend(inputs)
        return [[0.,1.] for _ in inputs],{}
    store.embed=embed
    for uid in [1,1,2]:
        asyncio.run(store.vectors(dict(enabled=True,cache=True,dimensions=2),uid,['x','x']))
    assert calls==['x','x']
