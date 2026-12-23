"""Deterministic, ordered rules over routes already bound to a named model."""

def validate_policy(policy, bindings):
    if not isinstance(policy,dict):
        raise ValueError("Choose model options and routing rules.")
    rows = policy.get("routing_rules") or []
    if not isinstance(rows,list) or len(rows)>20:
        raise ValueError("Use up to 20 routing rules.")
    clean = []
    for row in rows:
        if not isinstance(row,dict):
            raise ValueError("Each routing rule needs a capability and a bound route.")
        capability = str(row.get("capability") or "")
        target = str(row.get("profile_id") or "")
        match = str(row.get("contains") or "").strip()
        instruction = str(row.get("instruction") or "").strip()
        if target not in {str(item) for item in bindings.get(capability,[])}:
            raise ValueError("Select a route that is checked for the rule's capability.")
        if len(match)>200 or len(instruction)>2000:
            raise ValueError("Limit match text to 200 characters and instructions to 2,000.")
        clean.append({"capability":capability,"profile_id":target,"contains":match,"instruction":instruction})
    images = bool({"images.generate","images.edit"}.intersection(bindings))
    attachment_route = policy.get("image_attachment_route","inherit")
    if attachment_route not in ("inherit","edit","generate","require_image"):
        raise ValueError("Choose how this Tank model should handle source images.")
    if attachment_route in ("edit","require_image") and not bindings.get("images.edit"):
        raise ValueError("Select an Image editing endpoint before enabling this image attachment policy.")
    triggers=policy.get("input_routes") or {}
    if not isinstance(triggers,dict) or any(x not in ("auto","default","image","video","audio","lora","text") for x in triggers.values()):
        raise ValueError("Choose a supported input type.")
    allowed={cap+":"+str(i) for cap,ids in bindings.items() for i in ids}
    return {"input_routes":{k:v for k,v in triggers.items() if k in allowed},"routing_rules":clean,
            "image_attachment_route":attachment_route if images else "inherit",
            "image_output_profile":str(policy.get("image_output_profile") or "")[:48] if images else "",
            "technical_repair":images and policy.get("technical_repair") is True,
            "repair_prompt_rewrite":images and policy.get("repair_prompt_rewrite") is True}


def match_rule(policy, capability, prompt, route_ids):
    allowed = {str(item) for item in route_ids}
    prompt = str(prompt or "").casefold()
    for index,row in enumerate(policy.get("routing_rules") or []):
        if row["capability"] == capability and row["profile_id"] in allowed and row["contains"].casefold() in prompt:
            return index,row
    return None,None

async def input_candidates(request,capability,profiles,policy):
    modes=policy.get("input_routes") or {}
    if len(profiles)<2 or not modes:
        return profiles
    kind=request.headers.get("content-type","").lower()
    data=await request.json() if "json" in kind else await request.form() if "form" in kind else {}
    keys={str(k).lower().removesuffix("[]") for k,v in data.items() if v}
    detected=[name for name,fields in (
        ("lora",{"lora","loras","lora_weights","lora_url","lora_scale"}),
        ("video",{"video","videos","video_url","input_video","video_input"}),
        ("audio",{"audio","audio_url","voice_sample","reference_audio","audio_input"}),
        ("image",{"image","images","image_url","image_urls","input_image","input_images","image_input","reference_image","first_frame","start_image"}))
        if fields & keys]
    if not detected:detected=["text"]
    by_kind={}
    for p in profiles:
        mode=modes.get(capability+":"+str(p["id"]),"auto")
        if mode=="auto":
            name=str(p.get("provider_model","")).lower().replace("_","-")
            mode=next((t for t in ["lora","video","image","audio","text"] if (t=="lora" and "lora" in name) or t+"-to-" in name),"default")
        by_kind.setdefault(mode,[]).append(p)
    for mode in detected+["default"]:
        if mode in by_kind:return by_kind[mode]
    raise ValueError("No route matches this input. Select a default or add a matching route.")
