"""Photo handling: validate uploads, shrink them, and keep them out of harm's way.

Only real images are accepted (opened with Pillow, not trusted by file name). Photos are re-encoded as
JPEG/PNG, which also removes camera EXIF data such as GPS location, and large pictures are scaled down.
"""
from __future__ import annotations

import io

from PIL import Image, ImageOps, UnidentifiedImageError

try:  # iPhone HEIC photos, if the optional library is installed
    from pillow_heif import register_heif_opener
    register_heif_opener()
    HEIC = True
except Exception:  # pragma: no cover
    HEIC = False

MAX_UPLOAD_BYTES = 25 * 1024 * 1024
MAX_SIDE = 2400
ACCEPTED = ["jpg", "jpeg", "png", "webp", "gif"] + (["heic", "heif"] if HEIC else [])
Image.MAX_IMAGE_PIXELS = 120_000_000  # refuse decompression bombs


def process_image(data: bytes) -> tuple[bytes, str]:
    """Return (clean image bytes, extension). Raises ValueError for anything that is not a usable picture."""
    if not data:
        raise ValueError("The file is empty.")
    if len(data) > MAX_UPLOAD_BYTES:
        raise ValueError(f"Picture is larger than {MAX_UPLOAD_BYTES // (1024 * 1024)} MB.")
    try:
        with Image.open(io.BytesIO(data)) as probe:
            probe.verify()
        img = Image.open(io.BytesIO(data))
        img = ImageOps.exif_transpose(img)  # respect phone rotation
        img.load()
    except (UnidentifiedImageError, OSError, Image.DecompressionBombError, SyntaxError, ValueError):
        raise ValueError("This file is not a picture I can read.") from None
    img.thumbnail((MAX_SIDE, MAX_SIDE))
    out = io.BytesIO()
    if img.mode in ("RGBA", "LA", "P") and (img.mode != "P" or "transparency" in img.info):
        img.convert("RGBA").save(out, "PNG", optimize=True)
        return out.getvalue(), "png"
    img.convert("RGB").save(out, "JPEG", quality=88, optimize=True)
    return out.getvalue(), "jpg"
