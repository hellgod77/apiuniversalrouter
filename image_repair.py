"""Image request normalization and actionable pre-submission errors."""
from fastapi import HTTPException


class ImagePreflightError(HTTPException):
    def __init__(self, code, message, *, retry_after=0, repair_id=""):
        error = {"code":code,"type":"provider_validation_error","message":message,
                 "submitted":False,"retryable":bool(retry_after)}
        if repair_id:
            error["repair_id"] = repair_id
        headers = {"Retry-After":str(retry_after)} if retry_after else {}
        super().__init__(503 if retry_after else 422,{"error":error},headers)


def image_values(value, depth=0):
    """Read image fields without downloading, decoding, or walking arbitrary objects."""
    if depth >= 5:
        return
    if isinstance(value,(bytes,bytearray,memoryview,str)):
        if value.strip() if isinstance(value,str) else len(value):
            yield value
    elif isinstance(value,(list,tuple)):
        for item in value:
            yield from image_values(item,depth+1)
    elif isinstance(value,dict):
        for key in ("url","image_url","input_image_url","image","images","b64_json","base64","data","source_url"):
            if key in value:
                yield from image_values(value[key],depth+1)


# Applied only to image endpoints. Never infer attachments from prompt prose.
SOURCE_ALIASES = ("image[]","images[]","image_urls","init_image","init_images","source_image",
                  "source_images","source_image_url","reference_image_url","reference_image_urls",
                  "input_image[]","input_images[]","image_inputs","input_image_base64","image_data",
                  "image_base64","image_b64","b64_json","file","files","file[]","files[]")
def unwrap_sources(body):
    import json,re
    if not isinstance(body,dict):return
    found=[]
    def collect(value,level=0):
        if level>6:raise ImagePreflightError("invalid_attachment","Image input is nested too deeply.")
        if isinstance(value,str) and value.lstrip().startswith(("[","{")):
            try:value=json.loads(value)
            except (ValueError,RecursionError):pass
        if isinstance(value,list):
            for part in value:collect(part,level+1)
            return
        if isinstance(value,dict):
            for k in ("image_url","input_image_url","image","images","url","source","file","file_data","b64_json","base64","data","src"):
                if k in value and value[k]:
                    collect(value[k],level+1)
                    return
            raise ImagePreflightError("missing_image_data","An attachment arrived without readable image data. Send the image file, base64 or an accessible image URL.")
        if not isinstance(value,str) or value.strip().lower() in ("","null","undefined","[object file]") or value.startswith(("blob:","file:","file-")):
            raise ImagePreflightError("missing_image_data","Attach the actual image or send an accessible image URL. A client-local reference cannot be edited.")
        found.append(value)
    def parts(value,depth=0):
        if depth>5:raise ImagePreflightError("invalid_attachment","Image input is nested too deeply.")
        if isinstance(value,list):
            return [r for p in value if (r:=parts(p,depth+1)) is not None]
        if not isinstance(value,dict):return value
        mime=str(value.get("mime_type") or value.get("content_type") or value.get("type") or "")
        if mime.startswith("image/") or value.get("type") in ("image","input_image","image_url","input_image_url") or "image_url" in value:
            collect(value)
            return None
        if isinstance(value.get("content"),(list,dict)):
            nested=parts(value["content"],depth+1)
            return {**value,"content":nested} if nested else None
        return value
    for field in list(body):
        value=body[field]
        if field in ("image_id","image_file_id","file_id") and value and not any(body.get(k) for k in ("image","images","image_url")):
            raise ImagePreflightError("missing_image_data","A file ID alone cannot supply image pixels. Send the source image or its URL.")
        if value is None or value=="" or value==[]:continue
        if field in SOURCE_ALIASES or re.fullmatch(r"(?:image|images|input_images)\[\d+\]",field):
            collect(body.pop(field))
        elif field in ("image","images","input_image","input_images","image_url","image_input","input_image_url"):
            if isinstance(value,(dict,list)) or isinstance(value,str) and value.lstrip().startswith(("[","{","blob:","file:","file-")):
                count=len(found)
                collect(value)
                vals=found[count:]
                del found[count:]
                body[field]=vals if isinstance(value,list) or len(vals)!=1 else vals[0]
        elif field in ("messages","input","attachments","content"):
            serialized=isinstance(value,str) and value.lstrip().startswith(("[","{"))
            if serialized:
                try:value=json.loads(value)
                except (ValueError,RecursionError):continue
            old=len(found)
            if field=="input" and isinstance(value,str) and value.startswith("data:image/"):
                collect(value)
                rest=None
            elif field=="attachments":
                collect(value)
                rest=None
            elif field=="input" and isinstance(value,dict) and ("image" in value or "images" in value):
                rest=dict(value)
                for k in ("image","images"):
                    if k in rest:collect(rest.pop(k))
            else:
                rest=parts(value)
            if len(found)!=old:
                if rest:body[field]=json.dumps(rest) if serialized else rest
                else:body.pop(field,None)
    if found:
        previous=body.pop("images",None)
        if previous:found=list(image_values(previous))+found
        if body.get("image"):found=list(image_values(body.pop("image")))+found
        body["images"]=found
