"""Metadata written into delivered images. Originals are retained separately."""
import io
import re
from datetime import datetime
from fractions import Fraction

from PIL import Image

TEXT_FIELDS = {
    "description":270, "make":271, "model":272, "software":305,
    "artist":315, "copyright":33432,
}


def exif_options(values):
    if not isinstance(values, dict):
        return {}
    allowed = {*TEXT_FIELDS, "datetime","aperture","device","location"}
    return {key:str(value).strip()[:512] for key,value in values.items()
            if key in allowed and isinstance(value,(str,int,float)) and str(value).strip()}


def embed_output_exif(raw, options):
    """Return encoded bytes and the fields actually written."""
    with Image.open(io.BytesIO(raw)) as src:
        if src.format not in {"PNG","JPEG","WEBP"} or getattr(src,"n_frames",1) != 1:
            return raw,[]
        exif = src.getexif()
        supplied = exif_options(options)
        if "device" in supplied and "model" not in supplied:
            supplied["model"] = supplied["device"]
        written = []
        for name, tag in TEXT_FIELDS.items():
            if name in supplied:
                exif[tag] = supplied[name]
                written.append(name)
        if supplied.get("location"):
            description = str(exif.get(270) or "").strip()
            exif[270] = (description + " | " if description else "") + supplied["location"]
            written.append("location")
        if supplied.get("datetime"):
            try:
                date = datetime.strptime(supplied["datetime"],"%Y:%m:%d %H:%M:%S").strftime("%Y:%m:%d %H:%M:%S")
            except ValueError:
                date = ""
            if date:
                exif[306] = date
                exif[36867] = date
                written.append("datetime")
        if supplied.get("aperture"):
            match = re.fullmatch(r"(?:f/)?([0-9]+(?:\.[0-9]+)?)",supplied["aperture"],re.I)
            if match and 0 < float(match[1]) <= 128:
                from PIL.TiffImagePlugin import IFDRational
                ratio = Fraction(match[1])
                ifd = exif.get_ifd(34665)
                ifd[33437] = IFDRational(ratio.numerator,ratio.denominator)
                exif[34665] = ifd
                written.append("aperture")
        if not written:
            return raw,[]
        opts = {"exif":exif.tobytes()}
        if src.info.get("icc_profile"):
            opts["icc_profile"] = src.info["icc_profile"]
        if src.format == "JPEG":
            opts.update(quality="keep")
        elif src.format == "WEBP":
            opts.update(lossless=True,method=0)
        result = io.BytesIO()
        src.save(result,format=src.format,**opts)
        return result.getvalue(),written
