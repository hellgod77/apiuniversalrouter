import asyncio,base64,io,pytest
from types import SimpleNamespace as Obj
from PIL import Image
from cryptography.fernet import Fernet
from fastapi import HTTPException
from routing_rules import input_candidates
from result_bridge import ResultBridge
from tool_program import evaluate

def test_readback(tmp_path):
    box=Fernet(Fernet.generate_key())
    db=Obj(path=tmp_path/"app.db",secret_box=Obj(encrypt_bytes=box.encrypt,decrypt_bytes=box.decrypt),
           image_artifact_preferences=lambda _:{"retain_image_artifacts":False})
    req=Obj(state=Obj(tank_router_user_id=3,tank_router_key_id=12))
    media=ResultBridge(db)
    b=io.BytesIO()
    Image.new("RGB",(44,23),"purple").save(b,format="PNG")
    v={"tank_result_id":"abc","data":[{"b64_json":base64.b64encode(b.getvalue()).decode()}]}
    media.store(req,v)
    for _ in range(3):
        assert ResultBridge(db).get(req,"abc")== (b.getvalue(),"image/png",(44,23))
    req.state.tank_router_key_id=13
    with pytest.raises(HTTPException):media.get(req,"abc")
    req.state.tank_router_key_id=12
    media.store(req,v,-1)
    with pytest.raises(HTTPException):media.get(req,"abc")

def test_routing():
    profiles=[dict(id=i,provider_model=m) for i,m in enumerate(["text-to-video","image-to-video","text-to-video-lora"])]
    for i,data in enumerate([{"prompt":"test"},{"image":"src"},{"loras":["x"]}]):
        async def payload():return data
        r=Obj(headers={"content-type":"application/json"},json=payload)
        assert asyncio.run(input_candidates(r,"video.generate",profiles,{"input_routes":{"video.generate:0":"auto"}}))==[profiles[i]]

def test_expression():
    assert evaluate('"Fix "+text.strip()'," hello ")=="Fix hello"
    for src in ("open('file')","text.__class__","1*2","import os"):
        with pytest.raises(ValueError):evaluate(src,"")
