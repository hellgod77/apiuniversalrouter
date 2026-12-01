"""Agent access boundary and non-mutating capture regression tests."""
import asyncio
import json
import time
import pytest
from cryptography.fernet import Fernet
from fastapi import FastAPI, Request, HTTPException
from fastapi.responses import StreamingResponse, Response
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, update
from agent_control import AgentControl
from agent_api import install_agent_api
from mcp_http import install_mcp

@pytest.fixture
def rig(tmp_path):
    users={1:{"id":1,"username":"owner","role":"admin","active":True},
           2:{"id":2,"username":"person","role":"user","active":True},
           3:{"id":3,"username":"other","role":"user","active":True}}
    keys={"admin-key":1,"user-key":2,"other-key":3}
    engine=create_engine("sqlite:///"+str(tmp_path/"control.sqlite"),connect_args={"check_same_thread":False})
    box=Fernet(Fernet.generate_key());app=FastAPI()
    def native(req):
        control=getattr(app.state,"agent_control",None)
        temporary=control.temporary_user(req) if control else None
        if temporary:return temporary
        uid=keys.get(req.headers.get("authorization","").removeprefix("Bearer "))
        if not uid:raise HTTPException(401,"bad key")
        return users[uid]
    def ui(req):
        uid=int(req.cookies.get("test_user","0"))
        if uid not in users:raise HTTPException(401,"login")
        return users[uid]
    (tmp_path/"docs").mkdir()
    (tmp_path/"docs/agent.md").write_text("# Connect {{BASE_URL}} {{BUILD_VERSION}}")
    (tmp_path/"docs/blueprint.md").write_text("# Blueprint\n## 1. Routing\nRoute details\n## 2. Logs\nLog details")
    ctl=AgentControl(engine=engine,authenticate=native,session_auth=ui,native_user=users.get,
        encrypt=box.encrypt,decrypt=box.decrypt,version="test/1",root=tmp_path,
        provider_slugs=lambda:["replicate"],verify_password=lambda u,p:p=="correct")
    ctl.install(app)
    @app.post("/echo")
    async def echo(req:Request):return await req.json()
    @app.post("/replicate/echo")
    async def provider(req:Request):return await req.json()
    @app.get("/stream")
    async def stream():
        async def data():
            yield b"first";await asyncio.sleep(0);yield b"second"
        return StreamingResponse(data())
    @app.get("/owned")
    async def owned(req:Request):
        uid=int(req.cookies.get("test_user","0"))
        return {"owner":uid}
    @app.get("/retained")
    async def retained():return Response(b"original-image-bytes",media_type="image/png")
    operations={"logs.list":("GET","/owned","owned"),"models.save":("POST","/echo","write"),
                "media.get":("GET","/retained","original")}
    install_agent_api(app,version="test/1",operations=operations,authenticate=native,
        open_session=lambda u:({"cookie":"test_user="+str(u["id"])},lambda:None))
    install_mcp(app,version="test/1",operations=operations,authenticate=native)
    client=TestClient(app);yield client,ctl,users
    client.close();engine.dispose()

def invitation(c,user=1,mode="read"):
    c.cookies.set("test_user",str(user))
    r=c.post("/api/agent-control/invitations",headers={"origin":"http://testserver","x-4my-control":"1"},
             json={"mode":mode,"password":"correct","ttl_seconds":600})
    assert r.status_code==200,r.text
    doc=c.get(r.json()["url"]);assert doc.status_code==200,doc.text
    p=json.loads(doc.text.split(chr(96)*3+"json")[-1].split(chr(96)*3)[0])
    c.cookies.clear()
    redeemed=c.post("/api/agent-control/redeem",json=p)
    assert redeemed.status_code==200,redeemed.text
    return r.json(),p,redeemed.json()

def test_public_guide_and_private_boundary(rig):
    c,ctl,_=rig
    assert c.get("/agent.md").status_code==200
    assert c.get("/api/agent-control/logs").status_code==401
    assert c.get("/api/agent-control/capabilities").status_code==200

def test_invitation_single_use_expiry_no_secret_log(rig):
    c,ctl,_=rig
    invitation_data,p,grant=invitation(c)
    assert c.get(invitation_data["url"]).status_code==410
    assert c.post("/api/agent-control/redeem",json=p).status_code==410
    h={"authorization":"Bearer "+grant["access_token"]}
    assert c.get("/api/agent-control/identity",headers=h).json()["access"]=="read"
    events=c.get("/api/agent-control/logs",headers={"authorization":"Bearer admin-key"}).text
    assert p["code"] not in events and grant["access_token"] not in events
    with ctl.engine.begin() as con:con.execute(update(ctl.grants).values(expires=time.time()-1))
    assert c.get("/api/agent-control/identity",headers=h).status_code==401

def test_readonly_enforced_for_rest_and_mcp(rig):
    c,_,_=rig
    _,_,g=invitation(c,user=2)
    h={"authorization":"Bearer "+g["access_token"]}
    assert c.post("/api/agent/logs.list",headers=h,json={}).status_code==200
    assert c.post("/api/agent/models.save",headers=h,json={"body":{"a":1}}).status_code==403
    r=c.post("/mcp",headers=h,json={"jsonrpc":"2.0","id":1,"method":"tools/call","params":{
        "name":"model_router.agent","arguments":{"operation":"models.save","body":{"a":1}}}})
    assert r.json()["result"]["isError"] is True
    assert c.post("/echo",headers=h,json={}).status_code==403

def test_user_isolation_and_admin_target(rig):
    c,_,_=rig
    c.post("/echo",headers={"authorization":"Bearer user-key"},json={"prompt":"user-two-data"})
    c.post("/echo",headers={"authorization":"Bearer other-key"},json={"prompt":"user-three-data"})
    own=c.get("/api/agent-control/logs",headers={"authorization":"Bearer user-key"}).text
    assert "user-two-data" in own and "user-three-data" not in own
    assert c.get("/api/agent-control/logs/system",headers={"authorization":"Bearer user-key"}).status_code==403
    r=c.post("/api/agent/logs.list",headers={"authorization":"Bearer admin-key"},json={"target_user_id":3})
    assert r.json()["owner"]==3
    assert c.post("/api/agent/logs.list",headers={"authorization":"Bearer user-key"},json={"target_user_id":3}).status_code==403

def test_redaction_provider_exclusion_streaming(rig):
    c,_,_=rig
    h={"authorization":"Bearer admin-key"}
    c.post("/echo",headers={**h,"x-provider-key":"header-secret"},json={"password":"secret-value","api_key":"private-key","provider_key":"provider-secret","key":"opaque-secret","prompt":"keep-this"})
    c.post("/replicate/echo",headers=h,json={"prompt":"not-extra-captured"})
    assert c.get("/stream").content==b"firstsecond"
    text=c.get("/api/agent-control/logs",headers=h).text
    assert "secret-value" not in text and "private-key" not in text
    assert "provider-secret" not in text and "opaque-secret" not in text and "header-secret" not in text
    assert "keep-this" in text and "not-extra-captured" not in text
    assert "transport_send_complete" in text

def test_readonly_revoke_and_account_role_change(rig):
    c,ctl,users=rig
    _,_,g=invitation(c)
    users[1]["role"]="user"
    assert c.get("/api/agent-control/identity",headers={"authorization":"Bearer "+g["access_token"]}).status_code==401

def test_settings_need_csrf_and_docs_are_exact(rig):
    c,ctl,_=rig;c.cookies.set("test_user","1")
    assert c.put("/api/agent-control/settings",json={}).status_code==403
    r=c.put("/api/agent-control/settings",headers={"origin":"http://testserver","x-4my-control":"1"},json={"capture_retention_days":3,"auto_diagnose_failures":True})
    assert r.status_code==200
    assert c.get("/api/agent-control/settings",headers={"authorization":"Bearer admin-key"}).json()["auto_diagnose_failures"] is True
    assert c.get("/api/agent-control/docs?section=2.").json()["content"].startswith("## 2.")

def test_assistant_chat_history_and_plain_text_attachments(rig):
    from unittest.mock import patch
    c,ctl,_=rig
    c.cookies.set("test_user","1")
    ctl.assistant_config=lambda:{"enabled":True,"base_url":"https://llm.example/v1","model":"diag-model","api_key":""}
    seen={}
    class Reply:
        status_code=200
        def json(self):return {"choices":[{"message":{"content":"I found the failing field; here is a reversible correction."}}]}
    class Client:
        def __init__(self,**kwargs):pass
        async def __aenter__(self):return self
        async def __aexit__(self,*args):pass
        async def post(self,url,**kwargs):seen.update(url=url,body=kwargs["json"]);return Reply()
    with patch("agent_control.httpx.AsyncClient",Client):
        response=c.post("/api/agent-control/assistant",headers={"origin":"http://testserver","x-4my-control":"1"},json={
            "messages":[{"role":"user","content":"Why did the first request fail?"},
                        {"role":"assistant","content":"I will inspect its logs."},
                        {"role":"user","content":"Now inspect this provider log."}],
            "attachments":[{"name":"provider.log","content":"HTTP 400: max dimensions 4096"}]})
    assert response.status_code==200,response.text
    assert response.json()["answer"].startswith("I found")
    assert [m["role"] for m in seen["body"]["messages"]]==["system","user","assistant","user"]
    assert "max dimensions 4096" in seen["body"]["messages"][-1]["content"]
    events=c.get("/api/agent-control/logs?category=internal-assistant",headers={"authorization":"Bearer admin-key"}).json()["events"]
    assert any(x["data"].get("stage")=="completed" and x["data"].get("attachment_manifest") for x in events)

def test_assistant_rejects_non_text_attachments(rig):
    c,ctl,_=rig;c.cookies.set("test_user","1")
    ctl.assistant_config=lambda:{"enabled":True,"base_url":"https://llm.example/v1","model":"diag-model"}
    r=c.post("/api/agent-control/assistant",headers={"origin":"http://testserver","x-4my-control":"1"},json={
        "message":"inspect","attachments":[{"name":"payload.exe","content":"not executable"}]})
    assert r.status_code==415

def test_mcp_retained_original_is_returned_as_image_content(rig):
    import base64
    c,_,_=rig
    _,_,g=invitation(c,user=2)
    response=c.post("/mcp",headers={"authorization":"Bearer "+g["access_token"]},json={
        "jsonrpc":"2.0","id":1,"method":"tools/call","params":{"name":"model_router.agent",
        "arguments":{"operation":"media.get"}}})
    assert response.status_code==200,response.text
    content=response.json()["result"]["content"][0]
    assert content["type"]=="image" and content["mimeType"]=="image/png"
    assert base64.b64decode(content["data"])==b"original-image-bytes"

def test_capture_store_failure_preserves_response(rig):
    from unittest.mock import patch
    c,ctl,_=rig
    with patch.object(ctl,"settings",side_effect=RuntimeError("capture settings offline")):
        assert c.get("/stream").content==b"firstsecond"
