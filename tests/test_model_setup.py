"""Run against disposable accounts without remote providers."""
import logging
from unittest.mock import MagicMock
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from control_plane.app import ControlPlane


@pytest.fixture
def setup(tmp_path,monkeypatch):
    monkeypatch.delenv("TANK_CONTROL_DB",raising=False)
    monkeypatch.delenv("TANK_ADMIN_PASSWORD",raising=False)
    monkeypatch.delenv("TANK_ENCRYPTION_KEY",raising=False)
    monkeypatch.setenv("TANK_ENCRYPTION_KEY_FILE",str(tmp_path/"secret"))
    plane=ControlPlane()
    plane.initialize(tmp_path,"test","test","test",MagicMock(),logging.getLogger("test"))
    plane.dashboard.operational_settings.return_value={}
    db=plane.database
    root=db.create_user(None,"administrator","test-password-not-live","admin",allow_first=True)["user"]["id"]
    owner=db.create_user(root,"owner","test-password-not-live","user")["user"]["id"]
    return plane,root,owner


def test_link_preserves_groups_and_unrelated_grants(setup):
    plane,actor,owner=setup
    plane.dashboard.operational_settings.return_value={}
    db=plane.database
    access=plane.model_access
    group=access.update_group(owner,actor,None,{"name":"Studio","models":["Text"]},["Text"])
    key=db.create_router_key(actor,owner)["id"]
    access.save(key,["voice"],True,["voice"],[group])
    with pytest.raises(ValueError):
        access.link_model(actor,key,"new",True)
    assert access.link_model(owner,key,"New",True)["models"]==["new","text","voice"]
    assert access.link_model(owner,key,"new",False)==dict(models=["text","voice"],direct=["voice"],group_ids=[group],include_global=True)


def test_exact_playground_key_no_fallback(setup):
    plane,actor,owner=setup
    access=plane.model_access
    make=lambda scope:plane.database.create_router_key(actor,owner,access_scope=scope)
    first,second,readonly=make("full"),make("full"),make("read")
    for key in [first,second,readonly]:
        access.link_model(owner,key["id"],"new",True)
    for key in [first,second]:
        assert access.playground_credentials(owner,"New",str(key["id"]))==key["router_key"]
    access.link_model(owner,first["id"],"new",False)
    for user,key in [(actor,second),(owner,first),(owner,readonly)]:
        with pytest.raises(ValueError):
            access.playground_credentials(user,"new",str(key["id"]))


def test_builder_to_key_api(setup,monkeypatch):
    plane,root,owner=setup
    app=FastAPI()
    plane.mount(app)
    client=TestClient(app,base_url="https://testserver")
    login=client.post("/api/v15/auth/login",json={"username":"owner","password":"test-password-not-live"})
    client.headers["x-csrf-token"]=login.json()["csrf_token"]
    async def verify(account,secret,routes):
        return {"status":"verified"}
    monkeypatch.setattr("cloud_discovery.verify_selection",verify)
    accounts=[]
    for label in ("a","b"):
        result=client.post("/api/v15/provider-accounts",json={"provider_slug":"cloud","label":label,"secret":"fixture",
            "config":{"base_url":"https://example.invalid/v1"}})
        assert result.is_success,result.text
        accounts.append(result.json()["id"])
    sources={cap:[dict(provider_account_id=acc,provider_model=cap+"-test")] for cap,acc in zip(("chat","images.generate"),accounts)}
    sources["decisions"]=[{"profile_id":"local:decisions:rules"}]
    response=client.post("/api/v15/combined-models",json=dict(public_id="studio",sources=sources))
    assert response.is_success,response.text
    assert set(response.json()["bindings"])==set(sources)
    key=plane.database.create_router_key(root,owner)["id"]
    url=f"/api/v15/router-keys/{key}/link"
    link=dict(model="studio",enabled=True)
    assert not client.put(url+"?user_id="+str(root),json=link).is_success
    assert client.put(url,json=dict(model="missing",enabled=True)).status_code==422
    assert client.put(url,json=link).json()["access"]["models"]==["studio"]
    keys=client.get("/api/v15/router-keys").json()["items"]
    assert next(k for k in keys if k["id"]==key)["grants"]["direct"]==["studio"]
    assert client.put(url,json=dict(model="studio",enabled=False)).json()["access"]["models"]==[]


def test_playground_dispatch_uses_chosen_key_and_vision(setup):
    # The production loader executes route modules in a shared namespace. Load
    # just the callback here so the test never installs SDKs or starts workers.
    import ast
    import httpx
    import json
    import typing
    from pathlib import Path
    from fastapi import Request, Response, HTTPException
    from control_plane.router import CAPABILITY_PATHS
    plane,root,owner=setup
    app=FastAPI()
    path=Path(__file__).resolve().parents[1]/"tank_modules"/"17_routes.py"
    node=next(n for n in ast.parse(path.read_text(encoding="utf8")).body
              if getattr(n,"name",None)=="run_control_plane_playground")
    plane.dashboard.record_request_started.return_value="fixture"
    scope=dict(vars(typing),tank_dashboard=plane.dashboard,tank_control_plane=plane,app=app,httpx=httpx,json=json,
               CAPABILITY_PATHS=CAPABILITY_PATHS,Request=Request,Response=Response,HTTPException=HTTPException)
    exec(compile(ast.Module(body=[node],type_ignores=[]),str(path),"exec"),scope)
    plane.playground_callback=scope[node.name]
    plane.mount(app)
    calls=[]
    async def receive(request,context,capability):
        assert context.provider_model=="vision-fixture"
        identity=plane.database.authenticate_router_key(request.headers["authorization"].split(" ")[1])
        data=await request.json()
        calls.append((identity["router_key_id"],data["model"]))
        return Response('{"text":"ok"}',media_type="application/json",headers={"x-request-id":"fixture"})
    plane.forward_budgeted=receive
    client=TestClient(app,base_url="https://testserver")
    login=client.post("/api/v15/auth/login",json={"username":"administrator","password":"test-password-not-live"})
    client.headers["x-csrf-token"]=login.json()["csrf_token"]
    account=plane.database.save_provider_account(root,owner,{"provider_slug":"cloud","label":"fixture",
            "config":{"base_url":"https://example.invalid/v1"},"secret":"fixture"})
    from combined_models import save_combined
    row=save_combined(plane.database,root,owner,{"public_id":"look"},{"vision":[{
        "provider_account_id":account["id"],"provider_model":"vision-fixture","capability":"chat","vision":True}]})
    first,second=[plane.database.create_router_key(root,owner)["id"] for i in range(2)]
    for k in [first,second]:
        plane.model_access.link_model(owner,k,"look",True)
    url=f"/api/v15/playground/run?user_id={owner}&profile_id=router:{row['id']}&key_id="
    payload={"_playground_capability":"vision","messages":[{"role":"user","content":[{"type":"image_url","image_url":{"url":"data:image/png;base64,AA=="}}]}]}
    assert client.post(url+str(first),json=payload).status_code==200
    assert client.post(url+str(second),json=dict(payload,messages=[])).status_code==422
    plane.model_access.link_model(owner,first,"look",False)
    assert client.post(url+str(first),json=payload).status_code==403
    response=client.post(url+str(second),json=payload)
    assert response.status_code==200,response.text
    assert calls==[(first,"look"),(second,"look")]


@pytest.mark.parametrize("path",["/v1/chat/completions","/api/v1/chat/completions",
                                 "/cloud/v1/audio/speech","/api/cloud/v1/audio/speech"])
def test_discovery_and_direct_access_agree(setup,path):
    from fastapi import Request,HTTPException
    plane,root,owner=setup
    key=plane.database.create_router_key(root,owner)
    def request():
        return Request({"type":"http","method":"POST","path":path,"query_string":b"",
                        "headers":[(b"authorization",("Bearer "+key["router_key"]).encode())]})
    for enable in (False,True,False):
        plane.model_access.link_model(owner,key["id"],"tank-decisions",enable)
        assert bool(plane.router.models(request())["data"])==enable
        req=request()
        user=plane.router.authenticate(req)
        if enable:
            plane.router.require_model(req,user,"tank-decisions")
        else:
            with pytest.raises(HTTPException) as denied:
                plane.router.require_model(req,user,"tank-decisions")
            assert denied.value.status_code==403
