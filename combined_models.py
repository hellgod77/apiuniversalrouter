"""Create or update a public model and its capability bindings together."""
import hashlib
import json

CAPABILITIES = (
    "chat", "responses", "completions", "vision", "embeddings", "images.generate", "images.edit",
    "video.generate", "video.edit", "audio.speech", "audio.transcribe", "audio.translate", "decisions",
)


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
                    match = connection.execute("""
                        SELECT id,query_controls_json FROM model_profiles WHERE user_id=? AND provider_account_id=?
                        AND provider_model=? AND capability=? AND enabled=1
                        AND (image_key=? OR ?='') ORDER BY id LIMIT 1
                    """,(owner,account,upstream,profile_capability,key,key)).fetchone()
                    if match and capability=="vision" and json.loads(match["query_controls_json"]).get("vision_input") is not True:
                        match = None
                    if match:
                        profile_id = match["id"]
                    else:
                        fingerprint = hashlib.sha256(json.dumps(
                            [account,upstream,profile_capability,key,descriptor.get("vision")],separators=(",",":")
                        ).encode()).hexdigest()[:24]
                        alias = "binding-"+fingerprint
                        prepared = database.save_model_profile(actor,owner,{
                            "provider_account_id":account,"public_id":alias,"provider_model":upstream,
                            "capability":profile_capability,"image_key":key,"enabled":True,
                            "query_controls":{"router_component":True,**(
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
    return next(row for row in database.list_model_routers(owner) if row["id"]==profile["id"])
