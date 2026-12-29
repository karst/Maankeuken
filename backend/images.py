"""Photos: opened, turned upright and made smaller before anything else happens with them."""

import io
import uuid
from pathlib import Path

import pytesseract
from PIL import Image, ImageOps, UnidentifiedImageError

Image.MAX_IMAGE_PIXELS = 80_000_000


class BadImage(Exception):
    pass


def open_image(data: bytes) -> Image.Image:
    try:
        with Image.open(io.BytesIO(data)) as image:
            return ImageOps.exif_transpose(image).convert("RGB")
    except (UnidentifiedImageError, OSError, ValueError, Image.DecompressionBombError):
        raise BadImage from None


def as_jpeg(image: Image.Image, longest: int = 1568) -> bytes:
    small = image.copy()
    small.thumbnail((longest, longest))
    out = io.BytesIO()
    small.save(out, "JPEG", quality=85)
    return out.getvalue()


def store(image: Image.Image, folder: Path) -> str:
    name = f"{uuid.uuid4().hex}.webp"
    small = image.copy()
    small.thumbnail((1200, 1200))
    small.save(folder / name, "WEBP", quality=80)
    return name


def read_text(image: Image.Image, languages: str) -> str:
    # psm 6: one block of text, which keeps a name and its price on one line.
    return pytesseract.image_to_string(image.convert("L"), lang=languages, config="--psm 6")
