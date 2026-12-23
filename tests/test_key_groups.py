"""Offline regression coverage for the r5.20.22 authorization migration."""
import time
from types import SimpleNamespace
import pytest
from fastapi import HTTPException
from control_plane.database import ControlDatabase
from control_plane.model_access import ModelAccess
from control_plane.router import ModelRouter


@pytest.fixture
def accounts(tmp_path,monkeypatch):
    monkeypatch.delenv("TANK_ENCRYPTION_KEY",raising=False)
    monkeypatch.setenv("TANK_ENCRYPTION_KEY_FILE",str(tmp_path/"secret"))
    db=ControlDatabase(tmp_path)
    db.initialize()
    root=db.create_user(None,"administrator","test-password-not-live","admin",allow_first=True)["user"]["id"]
    other=db.create_user(root,"other-user","test-password-not-live","user")["user"]["id"]
    return db,root,other


def test_lifetime_by_owner(accounts):
    db,admin,user=accounts
    assert db.list_router_keys(admin)[0]["expires_at"] is None
    for stamp in (db.list_router_keys(user)[0]["expires_at"],db.create_router_key(admin,user)["expires_at"]):
        assert abs(stamp-time.time()-60*86400)<20
    assert db.create_router_key(admin,user,expires_days=-1)["expires_at"] is None
    assert db.create_router_key(admin,admin)["expires_at"] is None
    assert abs(db.create_router_key(admin,admin,expires_days="18")["expires_at"]-time.time()-18*86400)<15
    for days in (0, False, -2, 1.75, "one", 3651):
        with pytest.raises(ValueError):
            db.create_router_key(admin,user,expires_days=days)


def test_existing_grants_snapshotted_once(accounts):
    db,root,other=accounts
    kid=db.list_router_keys(root)[0]["id"]
    access=ModelAccess(db)
    assert access.pending()
    fresh=db.create_router_key(root,root)
    access.migrate(lambda owner,shared:[{"id":str(owner)},{"id":"First"}])
    assert access.access(kid)["models"]==sorted([str(root),"first"])
    access=ModelAccess(db)
    assert not access.pending()
    access.migrate(lambda *args:[{"id":"new"}])
    assert access.access(fresh["id"])["models"]==[]
    assert "new" not in access.access(kid)["models"]
    assert len(access.groups(root))==1
    assert access.groups(root)[0]["id"]!=access.groups(other)[0]["id"]


def test_groups_owner_and_direct_grants(accounts):
    db,actor,owner=accounts
    access=ModelAccess(db)
    first=access.update_group(owner,actor,None,{"name":"Chat","models":["Text"]},["Text"])
    second=access.update_group(owner,actor,None,{"name":"Voice","models":["Audio"]},["Audio"])
    kid=db.create_router_key(actor,owner,group_ids=[first,second])["id"]
    access.save(kid,["Direct"],True,["Direct"],[first,second])
    assert access.access(kid)["models"]==["audio","direct","text"]
    access.update_group(owner,actor,first,{"name":"Chat","models":["New"]},["New"])
    assert access.access(kid)["models"]==["audio","direct","new"]
    with pytest.raises(KeyError):
        access.delete_group(actor,actor,second)
    with pytest.raises(ValueError):
        db.create_router_key(actor,actor,group_ids=[second])
    assert len(db.list_router_keys(actor))==1
    access.delete_group(owner,actor,first)
    assert access.access(kid)["models"]==["audio","direct"]
    access.save(kid,[],False,[],[])
    assert not access.access(kid)["models"]


def test_unassigned_cannot_run_even_by_exact_id(accounts):
    db,root,owner=accounts
    router=ModelRouter(db)
    router.model_access=ModelAccess(db)
    key=db.create_router_key(root,owner)
    req=SimpleNamespace(state=SimpleNamespace())
    with pytest.raises(HTTPException) as denied:
        router.require_model(req,{"router_key_id":key["id"]},"tank-decisions")
    assert denied.value.status_code==403
    assert denied.value.detail["error"]["code"]=="model_not_allowed"
