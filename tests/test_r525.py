import asyncio, json, pytest, time
from types import SimpleNamespace
from fastapi import HTTPException
from control_plane.database import ControlDatabase
from control_plane.model_access import ModelAccess
from control_plane.router import ModelRouter
from combined_models import delivery_fields, save_combined
from mount_path import MountPathMiddleware
from release_admin import purge
import cloud_discovery

@pytest.fixture
def store(tmp_path,monkeypatch):
    monkeypatch.delenv("TANK_ENCRYPTION_KEY",raising=False)
    monkeypatch.setenv("TANK_ENCRYPTION_KEY_FILE",str(tmp_path/"secret"))
    db=ControlDatabase(tmp_path)
    db.initialize()
    admin=db.create_user(None,"administrator","test-password-not-live","admin",allow_first=True)["user"]["id"]
    user=db.create_user(admin,"test-user","test-password-not-live","user")["user"]["id"]
    access=ModelAccess(db)
    access.migrate(lambda *x:[])
    return db,admin,user,access

def test_cross_provider(store):
    db,owner,user,access=store
    a,b=[db.save_provider_account(owner,owner,{"provider_slug":p,"secret":"fake"})["id"] for p in ("replicate","wavespeed")]
    kid=db.list_router_keys(owner)[0]["id"]
    routes={k:[dict(provider_account_id=n,provider_model="sample/"+k,capability=k,endpoint_path=path,manual=True)] for n,k,path in [(a,"images.generate",""),(b,"images.edit","/images/edit")]}
    alias=save_combined(db,owner,owner,{"public_id":"studio","grant_keys":[kid],"image_attachment_route":"edit"},routes)
    assert set(alias["bindings"])==set(routes)
    assert db.model_catalog(owner)==[]
    assert access.access(kid)["models"]==["studio"]
    router=ModelRouter(db)
    router.model_access=access
    other={"id":user,"router_key_id":db.list_router_keys(user)[0]["id"]}
    def check(model):router.require_model(SimpleNamespace(state=SimpleNamespace()),other,model)
    with pytest.raises(HTTPException):check("studio")
    access.publish(owner,alias["id"],True)
    check("studio")
    with pytest.raises(HTTPException):check("sample/images.edit")
    access.publish(owner,alias["id"],False)
    with pytest.raises(HTTPException):check("studio")
    from combined_models import restore_routes
    save_combined(db,owner,owner,{"id":alias["id"],"public_id":"studio"},{"images.edit":routes["images.edit"]})
    assert len(db.list_model_routers(owner)[0]["bindings"])==1
    restore_routes(db,owner,owner,alias["id"])
    assert len(db.list_model_routers(owner)[0]["bindings"])==2
    assert {p["endpoint_path"] for p in db.list_model_profiles(owner)}=={"","/images/edit"}
    with pytest.raises(ValueError):save_combined(db,owner,owner,{"public_id":"bad","grant_keys":[other["router_key_id"]]},routes)
    assert len(db.list_model_routers(owner))==1
    purge(db,user,"connections")
    assert all(p["enabled"] for p in db.list_provider_accounts(owner))
    purge(db,owner,"connections")
    assert not any(p["enabled"] for p in db.list_provider_accounts(owner))

def test_events(store):
    db,owner,user,_=store
    with db.connect() as c:c.execute("INSERT INTO event_options VALUES(1,'problems')")
    for code in [401,500]+[200]*15:
        db.record_api_request(user_id=user,method="GET",path="/mcp",status_code=code,elapsed_ms=1,outcome="success" if code==200 else "failed")
    with db.connect() as c:assert c.execute("SELECT count(*) FROM api_request_events").fetchone()[0]==12

def test_manual(monkeypatch):
    async def listing(*args):return {"items":[dict(id="model",capabilities=["images.generate"])]}
    monkeypatch.setattr(cloud_discovery,"discover",listing)
    route=dict(provider_model="model",capability="images.edit",manual=True)
    assert asyncio.run(cloud_discovery.verify_selection({},"",[route]))["status"]=="partial"
    route["manual"]=False
    with pytest.raises(HTTPException):asyncio.run(cloud_discovery.verify_selection({},"",[route]))

def test_paths():
    for raw in ["//evil.example","https://example.com","/../admin","/a?key=secret"]:
        with pytest.raises(ValueError):delivery_fields(dict(endpoint_path=raw))
    assert delivery_fields(dict(mode="async",poll_path="jobs/{id}"))["poll_path"]=="/jobs/{id}"
    async def echo(scope,*args):return scope["path"]
    async def run(path):
        result=[]
        async def collect(scope,*args):result.append(scope["path"])
        await MountPathMiddleware(collect)({"type":"http","path":path},None,None)
        return result[0]
    for p in ["/v1/images/edits","/api/v1/images/edit","/api/images/edits"]:
        assert asyncio.run(run(p))=="/v1/images/edits"
    assert asyncio.run(run("/api/v15/admin/updates/status"))=="/api/v15/admin/updates/status"

def test_http_dispatch(store):
    from fastapi import FastAPI,Request
    from fastapi.testclient import TestClient
    from release_admin import install_routes
    db,root,user,access=store
    acct=db.save_provider_account(root,root,{"provider_slug":"replicate","secret":"fake"})["id"]
    kid=db.list_router_keys(root)[0]["id"]
    routes={k:[dict(provider_account_id=acct,provider_model=m,capability=k)] for k,m in [
        ("images.generate","demo/generate"),("images.edit","demo/edit")]}
    save_combined(db,root,root,{"public_id":"art","grant_keys":[kid],"links":{"images.generate":"create"},"image_attachment_route":"edit"},routes)
    app=FastAPI()
    router=ModelRouter(db)
    router.model_access=access
    install_routes(app,SimpleNamespace(database=db))
    @app.post("/v1/images/generations")
    async def generate(request:Request):
        data=await request.json()
        ctx=await router.resolve_request(request,data.get("model",""),"images.generate",image_source=lambda *args:"image" in data,auto_edit=True)
        return {"model":ctx.provider_model}
    client=TestClient(MountPathMiddleware(app))
    key=db.reveal_router_key(root)["router_key"]
    hdr={"authorization":"Bearer "+key}
    for path in ["/api/r/create","/api/v1/r/create","/api/images/generations","/api/v1/images/generations","/v1/images/generations"]:
        args={} if "/r/" in path else {"model":"art"}
        assert client.post(path,json=args).status_code==401
        assert client.post(path,json=args,headers=hdr).json()=={"model":"demo/generate"}
        assert client.post(path,json=dict(args,image="fixture"),headers=hdr).json()=={"model":"demo/edit"}

def test_restart_rollback(monkeypatch,tmp_path):
    import update,sqlite3
    from pathlib import Path
    from contextlib import closing
    old=tmp_path/"old"
    new=tmp_path/"new"
    new.mkdir()
    (old/".venv/bin").mkdir(parents=True)
    (old/".venv/bin/python").touch()
    for p in (old,new):(p/"requirements.txt").touch()
    db=tmp_path/"control.sqlite3"
    with closing(sqlite3.connect(db)) as conn:
        conn.execute("CREATE TABLE state(name)")
        conn.execute("INSERT INTO state VALUES('original')")
        conn.commit()
    folder=tmp_path/"service"
    folder.mkdir()
    unit="example.service"
    drop=folder/(unit+".d")/("z"*30+"-mdlrtr.conf")
    drop.parent.mkdir()
    drop.write_text("prior")
    calls=[]
    def run(command,check):
        calls.append(command[1])
        if command[1]=="restart" and calls.count("restart")==1:
            with closing(sqlite3.connect(db)) as conn:
                conn.execute("UPDATE state SET name='failed-migration'")
                conn.commit()
    monkeypatch.setattr(update.shutil,"which",lambda _:None)
    monkeypatch.setattr(update,"Path",lambda p:folder if p=="/etc/systemd/system" else Path(p))
    monkeypatch.setattr(update,"standard_path",lambda _:True)
    monkeypatch.setattr(Path,"symlink_to",lambda *args,**kwargs:None)
    monkeypatch.setattr(update.subprocess,"check_output",lambda *args,**kwargs:str(old))
    monkeypatch.setattr(update.subprocess,"run",run)
    monkeypatch.setattr(update.time,"sleep",lambda *args:None)
    def failed(*args,**kwargs):raise OSError("health check fixture")
    monkeypatch.setattr(update.urllib.request,"urlopen",failed)
    with pytest.raises(RuntimeError,match="Health check failed"):
        update.activate(unit,old,new,"fixture",8766,{"db":str(db)})
    assert drop.read_text()=="prior" and calls.count("restart")==2
    with closing(sqlite3.connect(db)) as conn:
        assert conn.execute("SELECT name FROM state").fetchone()[0]=="original"

@pytest.mark.parametrize("payload",[
    {"image[]":["fixture"]},{"image[0]":"fixture"},{"init_image":"fixture"},
    {"messages":[{"role":"user","content":[{"type":"image_url","image_url":{"url":"fixture"}}]}]},
    {"input":[{"type":"message","content":[{"type":"input_image","image_url":"fixture"}]}]},
    {"attachments":[{"file":{"data":"fixture"}}]},{"reference_image_url":"fixture"},
    {"images":json.dumps(["fixture"])}])
def test_attached_sources(payload):
    from image_repair import unwrap_sources,image_values
    unwrap_sources(payload)
    unwrap_sources(payload)
    assert list(image_values(payload["images"]))==["fixture"]

def test_client_file_id_is_not_a_generation():
    from image_repair import unwrap_sources,ImagePreflightError
    with pytest.raises(ImagePreflightError):unwrap_sources({"attachments":[{"file_id":"local-file"}]})
    body={"prompt":"test","size":"1024x1024"}
    unwrap_sources(body)
    assert "images" not in body

def test_httpx_form():
    from control_plane.router import _form_mapping
    import httpx
    body=_form_mapping([("image[]","one"),("image[]","two"),("model","upstream")])
    req=httpx.Request("POST","https://example.invalid/images/edits",data=body,files=[("image",("sample.png",b"bytes","image/png"))])
    assert req.read().count(b'name="image[]"')==2
