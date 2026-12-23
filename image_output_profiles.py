"""Named image output settings used by previews and live image delivery."""
import base64
import io
import re
from urllib.parse import urlsplit

import requests
from PIL import Image, ImageFilter, ImageOps

from image_exif import TEXT_FIELDS, embed_output_exif, exif_options

FORMATS = {"png":"PNG","jpeg":"JPEG","webp":"WEBP"}
CAMERAS = {"iphone":{"make":"Apple","model":"iPhone"},
           "samsung":{"make":"Samsung","model":"Samsung Galaxy"}}


def starter_profiles():
    return [
        {"id":"keep-dimensions","label":"Keep original dimensions"},
        {"id":"match-request","label":"Match requested size without cropping","resize":"pad"},
        {"id":"square-1024","label":"Square 1024 × 1024","resize":"crop",
         "size_source":"fixed","width":1024,"height":1024},
        {"id":"portrait-1080","label":"Portrait 1080 × 1350","resize":"pad",
         "size_source":"fixed","width":1080,"height":1350,"format":"jpeg","quality":90},
        {"id":"landscape-1536","label":"Landscape 1536 × 1024","resize":"pad",
         "size_source":"fixed","width":1536,"height":1024,"format":"webp","quality":90},
    ]


def validated_profiles(rows):
    if not isinstance(rows,list) or len(rows)>24:
        raise ValueError("Use up to 24 image presets.")
    result, used = [], set()
    for row in rows:
        if not isinstance(row,dict):
            raise ValueError("Each image preset must have fields.")
        ident = str(row.get("id") or "").strip().lower()
        label = str(row.get("label") or "").strip()
        if not re.fullmatch(r"[a-z0-9][a-z0-9_-]{0,47}",ident) or not label or len(label)>72 or ident in used:
            raise ValueError("Give each image preset a unique name and a short ID using letters, numbers or hyphens.")
        clean = {"id":ident,"label":label}
        for key, choices, default in (
            ("resize",{"none","contain","pad","crop","stretch"},"none"),
            ("size_source",{"request","fixed"},"request"),
            ("sharpen",{"off","light","strong"},"off"),
            ("format",{"inherit",*FORMATS},"inherit"),
            ("engine",{"pillow","endpoint"},"pillow"),
            ("camera",{"off","iphone","samsung","custom"},"off"),
        ):
            value = row.get(key,default)
            if value not in choices:
                raise ValueError(f"{label}: choose a supported {key} option.")
            clean[key] = value
        quality = row.get("quality",95)
        if type(quality) is not int or not 1 <= quality <= 100:
            raise ValueError(f"{label}: quality must be from 1 to 100.")
        clean["quality"] = quality
        clean["allow_upscale"] = row.get("allow_upscale",True) is not False
        background = str(row.get("background") or "")
        if background and not re.fullmatch(r"#[0-9a-fA-F]{6}",background):
            raise ValueError(f"{label}: choose a valid padding color.")
        clean["background"] = background
        width,height = (row.get(key,0) for key in ("width","height"))
        if clean["size_source"] == "fixed" and clean["resize"] != "none":
            if any(type(value) is not int or not 1<=value<=12_000 for value in (width,height)) or width*height>16_000_000:
                raise ValueError(f"{label}: enter a width and height within the 16-megapixel limit.")
        clean["width"],clean["height"] = width or 0,height or 0
        endpoint = str(row.get("endpoint") or "").strip()
        if clean["engine"] == "endpoint":
            url = urlsplit(endpoint)
            if url.scheme not in {"http","https"} or not url.hostname or url.username or url.password or url.query or url.fragment:
                raise ValueError(f"{label}: enter a complete HTTP(S) upscaler URL without embedded credentials.")
            if clean["resize"] == "none":
                raise ValueError(f"{label}: choose a resizing mode for the upscaler.")
        else:
            endpoint = ""
        clean["endpoint"] = endpoint
        clean["exif"] = exif_options(row.get("exif"))
        used.add(ident)
        result.append(clean)
    return result


def select_profile(settings, ident):
    if ident == "off":
        return None
    ident = ident or settings.get("default_image_output_profile")
    if not ident:
        return None
    return next((row for row in settings.get("image_output_profiles") or []
                 if isinstance(row,dict) and row.get("id")==ident),None)


def profile_exif(profile):
    if not profile or profile["camera"] == "off":
        return {}
    return {**CAMERAS.get(profile["camera"],{}), **profile["exif"]}


def target_size(values):
    if not isinstance(values,dict):
        return (0,0)
    text = str(values.get("size") or "").strip()
    pair = re.fullmatch(r"(\d{1,5})\s*[xX*×]\s*(\d{1,5})",text)
    try:
        if pair:
            return (int(pair[1]),int(pair[2]))
        return (int(values.get("width") or 0),int(values.get("height") or 0))
    except (TypeError,ValueError,OverflowError):
        return (0,0)


def fetch_upscale(raw, width, height, endpoint):
    with requests.post(endpoint,files={"image":("output",raw,"application/octet-stream")},
                       data={"width":width,"height":height},timeout=(4,40),
                       allow_redirects=False,stream=True) as reply:
        if reply.status_code != 200 or not reply.headers.get("content-type","").startswith("image/"):
            raise ValueError(f"Upscaler returned HTTP {reply.status_code} or a non-image response.")
        chunks = bytearray()
        for chunk in reply.iter_content(65536):
            chunks.extend(chunk)
            if len(chunks)>32_000_000:
                raise ValueError("Upscaler output exceeds 32 MB.")
        return bytes(chunks)


def process_image(raw, size, profile, *, use_endpoint=True):
    width,height = ((profile.get("width",0),profile.get("height",0))
                    if profile.get("size_source") == "fixed" else size)
    if min(width,height)<1 or max(width,height)>12_000 or width*height>16_000_000:
        width,height = 0,0
    resize, sharpen, format_id = (profile[key] for key in ("resize","sharpen","format"))
    with Image.open(io.BytesIO(raw)) as opened:
        origin_size, origin_format = opened.size, opened.format
        if getattr(opened,"n_frames",1)!=1 or opened.width*opened.height>32_000_000:
            return raw,{"processing":"skipped","reason":"Animated image or source exceeds 32 MP"}
    do_resize = resize!="none" and bool(width and height) and (width,height)!=origin_size
    prevent_upscale = not profile.get("allow_upscale",True)
    if do_resize and prevent_upscale:
        ratios = width/origin_size[0],height/origin_size[1]
        if resize == "contain":
            do_resize = min(ratios) < 1
        elif resize != "pad":
            do_resize = max(ratios) <= 1
    if not do_resize and sharpen=="off" and format_id=="inherit":
        return raw,{"processing":"unchanged"}
    source = raw
    external = "off"
    if do_resize and not prevent_upscale and profile["engine"]=="endpoint" and use_endpoint and (width>origin_size[0] or height>origin_size[1]):
        try:
            candidate = fetch_upscale(raw,width,height,profile["endpoint"])
            with Image.open(io.BytesIO(candidate)) as image:
                if image.width*image.height>32_000_000:
                    raise ValueError("Upscaler output exceeds 32 MP.")
                image.verify()
            source,external = candidate,"applied"
        except (requests.RequestException,OSError,ValueError):
            external = "fallback_to_pillow"
    with Image.open(io.BytesIO(source)) as opened:
        image = ImageOps.exif_transpose(opened)
        image = image.convert("RGBA" if "A" in image.getbands() or "transparency" in image.info else "RGB")
        if do_resize:
            box = (width,height)
            resample = Image.Resampling.LANCZOS
            if resize=="contain":
                image=ImageOps.contain(image,box,resample)
            elif resize=="pad":
                color=profile.get("background") or image.getpixel((0,0))
                if prevent_upscale:
                    image.thumbnail(box,resample)
                    canvas=Image.new(image.mode,box,color)
                    canvas.paste(image,((width-image.width)//2,(height-image.height)//2))
                    image=canvas
                else:
                    image=ImageOps.pad(image,box,resample,color=color)
            elif resize=="crop":
                image=ImageOps.fit(image,box,resample)
            else:
                image=image.resize(box,resample)
        if sharpen!="off":
            image=image.filter(ImageFilter.UnsharpMask(radius=1.25,percent=65 if sharpen=="light" else 115,threshold=3))
        fmt = FORMATS.get(format_id) or (origin_format if origin_format in FORMATS.values() else "PNG")
        if fmt=="JPEG":
            image=image.convert("RGB")
        output=io.BytesIO()
        image.save(output,fmt,**({"quality":profile.get("quality",95)} if fmt in {"JPEG","WEBP"} else {}))
        return output.getvalue(),{"processing":"applied","width":image.width,"height":image.height,
                                 "format":fmt,"resize":resize,"sharpen":sharpen,"upscaler":external}


def preview_profile(row, *, test_endpoint=False):
    clean = validated_profiles([row])[0]
    with io.BytesIO() as buffer:
        sample = Image.new("RGB",(240,160),"#cbd5e1")
        from PIL import ImageDraw
        draw=ImageDraw.Draw(sample)
        draw.rectangle((20,20,220,140),fill="#10273b")
        draw.rectangle((35,35,205,82),fill="#4ad6d7")
        draw.ellipse((50,70,120,126),fill="#ffc753")
        draw.text((132,108),"Tank",fill="#ffffff")
        sample.save(buffer,"PNG")
        raw,info=process_image(buffer.getvalue(),(320,240),clean,use_endpoint=test_endpoint)
    options=profile_exif(clean)
    raw,written=embed_output_exif(raw,options)
    with Image.open(io.BytesIO(raw)) as image:
        actual={name:image.getexif().get(tag) for name,tag in TEXT_FIELDS.items() if name in written}
        if "datetime" in written:
            actual["datetime"]=image.getexif().get(306)
        if "aperture" in written:
            actual["aperture"]="f/"+str(float(image.getexif().get_ifd(34665)[33437]))
        return {"image":"data:"+Image.MIME[image.format]+";base64,"+base64.b64encode(raw).decode("ascii"),
                "width":image.width,"height":image.height,"format":image.format,"written":actual,**info}
