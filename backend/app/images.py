"""Upload checks: real image type by content, re-encode to JPEG (drops EXIF), bounded size."""
from __future__ import annotations

import hashlib
import io
from dataclasses import dataclass

from PIL import Image, ImageOps

ALLOWED_FORMATS = {"JPEG", "PNG", "WEBP"}
MAX_SIDE = 1600
MAX_PIXELS = 50_000_000   # refuse decompression bombs before decoding


class ImageError(ValueError):
    pass


@dataclass
class CleanImage:
    data: bytes      # JPEG bytes, no EXIF
    width: int
    height: int
    sha256: str      # of `data`


def clean_image(raw: bytes) -> CleanImage:
    try:
        img = Image.open(io.BytesIO(raw))
        if img.format not in ALLOWED_FORMATS:
            raise ImageError(f"unsupported image type {img.format or 'unknown'}; use JPEG, PNG or WebP")
        if img.width * img.height > MAX_PIXELS:
            raise ImageError("image dimensions too large")
        img.load()
        img = ImageOps.exif_transpose(img)    # keep the visible orientation before EXIF is dropped
        img = img.convert("RGB")
        img.thumbnail((MAX_SIDE, MAX_SIDE))
        out = io.BytesIO()
        img.save(out, format="JPEG", quality=88)   # no exif= argument, so no metadata is written
    except ImageError:
        raise
    except (OSError, ValueError, Image.DecompressionBombError) as e:
        raise ImageError("file is not a readable image") from e
    data = out.getvalue()
    return CleanImage(data=data, width=img.width, height=img.height, sha256=hashlib.sha256(data).hexdigest())
