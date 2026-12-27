"""Create or update a public model and its capability bindings together."""
import re
import hashlib

def delivery_fields(source):
    mode=source.get("mode","auto")
    if mode not in ("auto","sync","async"):
        raise ValueError("Choose a delivery mode.")
    options={"mode":mode,"manual":source.get("manual") is True}
    for name in ("endpoint_path","poll_path"):
        path=str(source.get(name) or "").strip()
        if path:
            path="/"+path if not path.startswith("/") else path
            test=path.replace("{id}","42") if name=="poll_path" else path
            if not re.fullmatch(r"/[a-zA-Z0-9_./~-]{1,360}",test) or "//" in test or set(test.split("/"))&{".",".."}:
                raise ValueError("Enter a relative path on the selected provider, e.g. /images/edit.")
            if name=="poll_path" and (mode!="async" or "{id}" not in path):
                raise ValueError("A background job path must include {id}.")
        options[name]=path
    return options

import json

CAPABILITIES = (
    "chat", "responses", "completions", "vision", "embeddings", "images.generate", "images.edit",
    "video.generate", "video.edit", "audio.speech", "audio.transcribe", "audio.translate", "decisions",
)


def snapshot_routes(conn,router_id,actor):
    import time
    row=dict(conn.execute("SELECT * FROM model_routers WHERE id=?",(router_id,)).fetchone())
    row["links"]=dict(conn.execute("SELECT capability,slug FROM model_links WHERE router_id=?",(router_id,)).fetchall())
    conn.execute("INSERT INTO route_backups(router_id,saved_at,actor,snapshot) VALUES(?,?,?,?)",
                 (router_id,time.time(),actor,json.dumps(row)))
    conn.execute("DELETE FROM route_backups WHERE router_id=? AND id NOT IN (SELECT id FROM route_backups WHERE router_id=? ORDER BY id DESC LIMIT 10)",(router_id,router_id))

def restore_routes(db,actor,owner,router_id):
    with db.connect() as conn:
        conn.execute("BEGIN IMMEDIATE")
        row=conn.execute("""SELECT b.snapshot,r.public_id FROM route_backups b JOIN model_routers r ON r.id=b.router_id
            WHERE r.user_id=? AND r.id=? ORDER BY b.id DESC LIMIT 1""",(owner,router_id)).fetchone()
        if not row:raise ValueError("No previous mapping exists for this model.")
        old=json.loads(row[0])
        # Keep the live alias and grants to avoid pointing other keys at a renamed model.
        old.update(public_id=row[1],bindings=json.loads(old["bindings_json"]),policy=json.loads(old["policy_json"]),
                   skills=json.loads(old["skills_json"]))
        db.save_model_router(actor,owner,old,connection=conn)
        conn.execute("DELETE FROM model_links WHERE router_id=?",(router_id,))
        for cap,slug in old["links"].items():
            conn.execute("INSERT INTO model_links VALUES(?,?,?)",(slug,cap,router_id))
        db._audit_in_connection(conn,actor,"model.mapping.restore","model_router",str(router_id),{"owner":owner},"")
    return {"message":"Previous mapping restored. Name and key grants preserved."}

def save_combined(database, actor, owner, payload, sources):
    with database.connect() as connection:
        connection.execute("BEGIN IMMEDIATE")
        existing = {}
        if payload.get("id"):
            row = connection.execute("SELECT * FROM model_routers WHERE id=? AND user_id=?",
                                     (int(payload["id"]),owner)).fetchone()
            if not row:
                raise PermissionError("This router model belongs to another account.")
            existing = dict(row)
            existing["skills"] = json.loads(existing.pop("skills_json"))
        previous_bindings=json.loads(existing.get("bindings_json") or "{}")
        bindings = {}
        triggers={}
        for capability, selections in sources.items():
            many=isinstance(selections,list)
            bindings[capability]=[]
            for descriptor in (selections if many else [selections]):
                if capability not in CAPABILITIES or not isinstance(descriptor,dict):
                    raise ValueError("Choose a supported endpoint and model.")
                if descriptor.get("profile_id"):
                    profile_id = descriptor["profile_id"]
                else:
                    profile_capability = descriptor["capability"]
                    upstream = descriptor["provider_model"]
                    account = descriptor["provider_account_id"]
                    key = descriptor.get("image_key") or ""
                    options=delivery_fields(descriptor)
                    transport={k:options[k] for k in ("mode","poll_path") if options[k] and options[k]!="auto"}
                    match = connection.execute("""
                        SELECT id,query_controls_json FROM model_profiles WHERE user_id=? AND provider_account_id=?
                        AND provider_model=? AND capability=? AND enabled=1 AND endpoint_path='' AND json_extract(query_controls_json,'$.router_component')=1
                        AND (image_key=? OR ?='') ORDER BY id LIMIT 1
                    """,(owner,account,upstream,profile_capability,key,key)).fetchone()
                    if options["endpoint_path"] or transport or (match and json.loads(match["query_controls_json"]).get("proxy")):
                        match=None
                    if match and capability=="vision" and json.loads(match["query_controls_json"]).get("vision_input") is not True:
                        match = None
                    if match:
                        profile_id = match["id"]
                    else:
                        fingerprint = hashlib.sha256(json.dumps(
                            [account,upstream,profile_capability,key,descriptor.get("vision"),options["endpoint_path"],transport],separators=(",",":")
                        ).encode()).hexdigest()[:24]
                        alias = "binding-"+fingerprint
                        cached=connection.execute("SELECT id FROM model_profiles WHERE user_id=? AND public_id=? AND capability=? AND json_extract(query_controls_json,'$.router_component')=1",(owner,alias,profile_capability)).fetchone()
                        prepared = database.save_model_profile(actor,owner,{
                            "id":cached[0] if cached else None,"endpoint_path":options["endpoint_path"],
                            "provider_account_id":account,"public_id":alias,"provider_model":upstream,
                            "capability":profile_capability,"image_key":key,"enabled":True,
                            "query_controls":{"router_component":True,"proxy":transport,**(
                                {"vision_input":descriptor["vision"]} if isinstance(descriptor.get("vision"),bool) else {}
                            )},
                        },connection=connection)
                        profile_id = prepared["id"]
                if str(profile_id) in map(str,bindings[capability]):
                    raise ValueError("This model is already selected for "+capability)
                bindings[capability].append(profile_id)
                triggers[capability+":"+str(profile_id)]=descriptor.get("when","auto")
            if not many:
                bindings[capability].extend(p for p in previous_bindings.get(capability,[])[1:] if str(p)!=str(profile_id))
        policy=json.loads(existing.get("policy_json") or "{}")
        if any(isinstance(v,list) for v in sources.values()):
            policy["input_routes"]=triggers
        if any(key in payload for key in ("image_attachment_route","image_output_profile")):
            policy["routing_rules"]=[rule for rule in policy.get("routing_rules",[])
                if str(rule["profile_id"]) in {str(source) for source in bindings.get(rule["capability"],[])}]
            for key in ("image_attachment_route","image_output_profile"):
                if key in payload:
                    policy[key]=payload[key]
        profile = database.save_model_router(actor,owner,{
            **existing, "public_id":payload["public_id"], "display_name":payload.get("display_name") or payload["public_id"],
            "id":payload.get("id"), "bindings":bindings, **({"policy":policy} if policy else {}),
            "ai_routing_enabled":bool(payload.get("ai_routing_enabled",existing.get("ai_routing_enabled",False))),
            "cloud_exposed":bool(payload.get("cloud_exposed",existing.get("cloud_exposed",True))),
        },connection=connection)
        before=str(existing.get("public_id") or "").casefold()
        after=str(payload["public_id"]).strip().casefold()
        if before and before!=after:
            grants=connection.execute("""SELECT a.key_id,a.selection FROM key_model_access a
                JOIN router_keys k ON k.id=a.key_id WHERE k.user_id=?""",(owner,)).fetchall()
            for group in connection.execute("SELECT id,models FROM model_groups WHERE user_id=?",(owner,)).fetchall():
                ids=json.loads(group["models"])
                if before in ids:
                    connection.execute("UPDATE model_groups SET models=? WHERE id=?",(json.dumps(sorted(set(ids)-{before}|{after})),group["id"]))
            for grant in grants:
                selected=json.loads(grant["selection"])
                if selected is not None and before in selected:
                    renamed=sorted({after if name==before else name for name in selected})
                    connection.execute("UPDATE key_model_access SET selection=? WHERE key_id=?",
                                       (json.dumps(renamed),grant["key_id"]))
        if "links" in payload:
            links=payload["links"]
            if not isinstance(links,dict) or set(links)-set(bindings):
                raise ValueError("Select an enabled route for every shortcut.")
            connection.execute("DELETE FROM model_links WHERE router_id=?",(profile["id"],))
            for cap,slug in links.items():
                if not re.fullmatch(r"[a-z0-9][a-z0-9_-]{1,63}",slug) or cap=="vision":
                    raise ValueError("Use 2 to 64 lowercase letters, numbers, underscores or dashes for shortcuts.")
                if connection.execute("SELECT 1 FROM model_links WHERE slug=?",(slug,)).fetchone():
                    raise ValueError("That shortcut is already assigned.")
                connection.execute("INSERT INTO model_links VALUES(?,?,?)",(slug,cap,profile["id"]))
        if before and before!=after:
            connection.execute("UPDATE global_model_routes SET public_id=? WHERE router_id=?",(str(payload["public_id"]).strip(),profile["id"]))
        for key in payload.get("grant_keys",[]):
            row=connection.execute("""SELECT a.selection,COALESCE(a.include_global,1) FROM router_keys k
                LEFT JOIN key_model_access a ON k.id=a.key_id WHERE k.user_id=? AND k.id=? AND k.active=1
                AND (k.expires_at IS NULL OR k.expires_at>strftime('%s','now')+0)""",(owner,int(key))).fetchone()
            if not row:raise ValueError("Select an active API key from this account.")
            selected=set(json.loads(row[0] or "[]") or [])
            connection.execute("INSERT OR REPLACE INTO key_model_access VALUES(?,?,?)",
                (key,json.dumps(sorted(selected|{after})),row[1]))
        if payload.get("grant_keys"):
            database._audit_in_connection(connection,actor,"model.grant","model_router",str(profile["id"]),{"keys":payload["grant_keys"]},"")
    return next(row for row in database.list_model_routers(owner) if row["id"]==profile["id"])
