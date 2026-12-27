"""Read-only discovery for the selected account. Tokens stay on their configured host."""
import asyncio
from urllib.parse import urlsplit
import httpx
from text_routes import model_vision
from fastapi import HTTPException

TASKS={'text-generation':'chat','image-text-to-text':'chat','text-to-image':'images.generate',
       'image-to-image':'images.edit','text-to-video':'video.generate','video-to-video':'video.edit',
       'text-to-speech':'audio.speech','automatic-speech-recognition':'audio.transcribe','feature-extraction':'embeddings'}

def model_capabilities(row, slug, ident):
    declared = row.get("capabilities") or []
    if isinstance(declared, dict):
        declared = [key for key, enabled in declared.items() if enabled is True]
    elif isinstance(declared, str):
        declared = [declared]
    elif not isinstance(declared, list):
        declared = []
    known = set(TASKS.values()) | {"responses", "completions", "audio.translate", "decisions"}
    caps = [TASKS.get(value, value) for value in declared if isinstance(value, str)]
    aliases = {"chat/completions":"chat","chat.completions":"chat","image_generation":"images.generate",
               "image_edit":"images.edit","audio_transcription":"audio.transcribe","text_to_speech":"audio.speech"}
    caps.extend(aliases[cap] for cap in caps[:] if cap in aliases)
    task = row.get("pipeline_tag") or row.get("type")
    if isinstance(task, str):
        caps.append(TASKS.get(task, task))
    if model_vision(row) is True and not any(cap in {"chat","responses","completions"} for cap in caps):
        if "vision" in caps or task == "image-text-to-text":
            caps.append("chat")
    api = row.get("api_schema")
    schemas = api.get("api_schemas", []) if isinstance(api, dict) else []
    image_fields = []
    for entry in schemas if isinstance(schemas, list) else []:
        if not isinstance(entry, dict) or entry.get("type") != "model_run":
            continue
        schema = entry.get("request_schema")
        props = schema.get("properties") if isinstance(schema, dict) else None
        if not isinstance(props, dict):
            continue
        image_fields = [name for name in props if name in
                        {"image", "images", "image_input", "input_image", "input_images",
                         "image_url", "input_image_url", "reference_images"}]
        media = str(row.get("category") or task or "").lower()
        family = "video" if "video" in media else "images" if "image" in media else ""
        if family and image_fields and not any(str(cap).startswith(family + ".") for cap in caps):
            verb = "edit" if any(key in (schema.get("required") or []) for key in image_fields) else "generate"
            caps.append(f"{family}.{verb}")
            if verb=="generate" and family=="images" and "prompt" in props:
                caps.append("images.edit")
    if slug == "wavespeed" and ident.endswith("/edit") and not any(cap in known for cap in caps):
        caps.append("images.edit")
    if slug=="wavespeed":
        m=ident.lower().replace("_","-")
        if any(t in m for t in ("text-to-video","image-to-video","audio-to-video")):
            caps=[c for c in caps if c!="video.edit"]+["video.generate"]
        elif "video-to-video" in m or "video-edit" in m:
            caps.append("video.edit")
        elif "text-to-image" in m:caps.append("images.generate")
        elif "image-to-image" in m:caps.append("images.edit")
    return sorted(set(caps) & known), image_fields


def hf_rows(secret):
    from huggingface_hub import HfApi
    api=HfApi(token=secret or False)
    models = {}
    for task,cap in TASKS.items():
        for model in api.list_models(pipeline_tag=task,inference_provider="all",limit=200):
            row = models.setdefault(model.id,{"id":model.id,"capabilities":[],"source":"Hugging Face SDK",
                                              "vision":None,"image_fields":[]})
            if cap not in row["capabilities"]:
                row["capabilities"].append(cap)
            if task == "image-text-to-text":
                row["vision"] = True
    return list(models.values())

async def discover(account,secret):
    slug=account['provider_slug']
    custom=str(account['config'].get('base_url') or '').rstrip('/')
    if slug=='huggingface' and not custom:
        return {'items':await asyncio.to_thread(hf_rows,secret)}
    base=custom or account['base_url'].rstrip('/')
    url=base+'/models'
    if not custom:
        url={'replicate':base+'/v1/models','wavespeed':base+'/api/v3/models',
             'imagerouter':'https://api.imagerouter.io/v3/models','venice':base+'/api/v1/models'}.get(slug,url)
    if urlsplit(url).scheme not in ('http','https'):raise HTTPException(422,'Enter the upstream API base URL.')
    origin=urlsplit(url)
    items=[]
    seen=set()
    visited=set()
    async with httpx.AsyncClient(timeout=30,trust_env=False,follow_redirects=False) as client:
        while url and url not in visited and len(items)<5000 and len(visited)<50:
            visited.add(url)
            response=await client.get(url,headers={'Authorization':'Bearer '+secret} if secret else {})
            if not response.is_success:raise HTTPException(response.status_code,'Model discovery returned HTTP '+str(response.status_code)+'. Check this connection and key.')
            body=response.json()
            rows=body if isinstance(body,list) else body.get('data',body.get('results',body.get('models')))
            if not isinstance(rows,list):raise ValueError('Expected an upstream model list.')
            for row in rows:
                if not isinstance(row,dict):continue
                ident=row.get('id') or row.get('model_id') or row.get('name')
                if slug=='replicate' and row.get('owner') and row.get('name'):ident=row['owner']+'/'+row['name']
                if not isinstance(ident,str) or ident in seen:continue
                seen.add(ident)
                caps, fields = model_capabilities(row, slug, ident)
                items.append({"id": ident, "capability": caps[0] if len(caps)==1 else "",
                              "capabilities":caps,"image_fields":fields,"vision":model_vision(row),
                              "source":"Provider model catalog"})
            url=body.get('next') if isinstance(body,dict) else None
            if url and (not isinstance(url,str) or urlsplit(url)[:2]!=origin[:2]):url=None
    return {'items':items,'partial':bool(url)}

async def verify_selection(account, secret, routes):
    """Check access and explicit capabilities with read-only upstream discovery."""
    if not isinstance(routes,list) or not routes or any(not isinstance(route,dict) for route in routes):
        raise ValueError("Select at least one route to verify.")
    try:
        listing = await asyncio.wait_for(discover(account,secret),timeout=14)
    except HTTPException as exc:
        if exc.status_code in {401,403}:
            raise HTTPException(422,"The upstream rejected the saved connection credentials.") from exc
        return {"status":"unverified","message":"The upstream did not provide a model catalog. Check the connection or test in Playground."}
    except (asyncio.TimeoutError,ValueError,ImportError,httpx.HTTPError):
        return {"status":"unverified","message":"Model discovery could not verify this connection. Check the endpoint or test in Playground."}
    models = {row["id"]:row for row in listing.get("items",[])}
    if account.get("provider_slug") in ("replicate","wavespeed"):
        wanted={str(route.get("provider_model") or "") for route in routes}
        targets=[model for model in wanted if not (models.get(model) or {}).get("capabilities")]
        for start in range(0,min(12,len(targets)),4):
            ids=targets[start:start+4]
            results=await asyncio.gather(*(asyncio.wait_for(lookup_model(account,secret,m),14) for m in ids),return_exceptions=True)
            for model,exact in zip(ids,results):
                if isinstance(exact,dict):models[model]=exact
    missing, unspecified = [], []
    for route in routes:
        model,cap = str(route.get("provider_model") or ""),str(route.get("capability") or "")
        row = models.get(model)
        if not row:
            missing.append(model)
        else:
            declared = row.get("capabilities") or []
            if route.get("manual") is True and (
                cap not in declared or route.get("endpoint_path") or route.get("mode","auto")!="auto"
                or (route.get("vision") is True and row.get("vision") is not True)
                or (route.get("image_key") and route["image_key"] not in (row.get("image_fields") or []))
            ):
                unspecified.append(model)
                continue
            if declared and cap not in declared:
                raise HTTPException(422,f"The provider lists {model} without {cap}. Choose a capability that model advertises.")
            if not declared or (route.get("vision") is True and row.get("vision") is None):
                unspecified.append(model)
            if route.get("vision") is True and row.get("vision") is False:
                raise HTTPException(422,f"The provider lists {model} without image inputs.")
            image_key = str(route.get("image_key") or "")
            fields = row.get("image_fields") or []
            if image_key and fields and image_key not in fields:
                raise HTTPException(422,f"{image_key} is absent from the advertised image fields for {model}.")
    if missing or unspecified:
        return {"status":"partial","message":"Connection verified. The catalog did not confirm every selected capability. Use Playground for an inference check."}
    return {"status":"verified","message":"Connection, model and capabilities verified through provider discovery."}


async def lookup_model(account,secret,model_id):
    """Resolve public input schemas and fall back to authenticated discovery."""
    slug=account.get("provider_slug")
    if slug!="replicate":
        import re
        if slug=="wavespeed" and len(model_id)<=240 and re.fullmatch(r"[\w.-]+(?:/[\w.-]+)+",model_id) and not {".",".."}.intersection(model_id.split("/")):
            import image as runtime
            try:
                schema=await asyncio.wait_for(asyncio.to_thread(runtime.wavespeed_input_schema,model_id,secret),timeout=12)
            except asyncio.TimeoutError:
                schema=None
            if schema and schema.get("properties"):
                row={"category":"video" if "video" in model_id else "image" if "image" in model_id or "seedream" in model_id else "",
                    "api_schema":{"api_schemas":[{"type":"model_run","request_schema":schema}]}}
                caps,fields=model_capabilities(row,slug,model_id)
                if caps:return {"id":model_id,"capabilities":caps,"image_fields":fields,"source":"WaveSpeed input schema"}
        items=(await discover(account,secret))["items"]
        return next((m for m in items if m["id"]==model_id),None)
    import re
    if not re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+",model_id) or any(
            part in {".",".."} for part in model_id.split("/")):
        return None
    if account.get("provider_slug")!="replicate":
        return None
    base=str(account["config"].get("base_url") or account["base_url"]).rstrip("/")
    root=base if base.endswith("/v1") else base+"/v1"
    async with httpx.AsyncClient(timeout=8,trust_env=False,follow_redirects=False) as client:
        response=await client.get(root+"/models/"+model_id,
            headers={"Authorization":"Bearer "+secret} if secret else {})
        if response.status_code in {401,403}:
            raise HTTPException(422,"Replicate rejected the saved connection credentials.")
        if response.status_code==404:
            return None
        if not response.is_success:
            raise HTTPException(502,"Replicate could not confirm this model.")
        row=response.json()
    latest=row.get("latest_version") or {}
    inputs=(((latest.get("openapi_schema") or {}).get("components") or {}).get("schemas") or {}).get("Input") or {}
    props=inputs.get("properties") or {}
    fields=[key for key in props if key in {"image","images","input_image","input_images","image_input",
                                         "image_url","input_image_url","reference_images"}]
    caps, _=model_capabilities(row,"replicate",model_id)
    text=str(row.get("description") or "").lower()
    if fields and "prompt" in props and ("image" in text or "seedream" in model_id.lower()) and "video" not in text:
        caps.append("images.edit")
        if not any(key in (inputs.get("required") or []) for key in fields):
            caps.append("images.generate")
    return {"id":model_id,"capabilities":sorted(set(caps)),"image_fields":fields,
            "vision":model_vision(row),"source":"Replicate model schema"}
