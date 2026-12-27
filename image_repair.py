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
