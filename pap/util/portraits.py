"""Small copies of portraits, for the pages.

The file as supplied is the source document: it is kept unchanged under its SHA-256 (rule 2).
Pages show a portrait at about 44 pixels, so one over SMALL_BYTES also gets a small WebP copy
beside it, named after the original: `<sha256>.jpg` -> `<sha256>.small.webp`. The copy can be
made again at any time (`manage.py shrink_portraits`), and carries none of the original's
metadata, such as the place or camera of a photo.
"""

from __future__ import annotations

import io
from pathlib import Path

from PIL import Image, ImageOps

SMALL_BYTES = 50_000
SMALL_WIDTH = 400
# Tried in this order until the copy is small enough; the last one is used in any case.
_TRIES = ((SMALL_WIDTH, 82), (SMALL_WIDTH, 70), (SMALL_WIDTH, 55), (240, 55), (160, 40))
_FORMATS = ("JPEG", "PNG", "WEBP")
# A small file can unpack to a huge picture; more than this is refused before unpacking.
MAX_PIXELS = 50_000_000


class UnreadableImage(ValueError):
    """The file is not a picture we can open."""


def small_name(file: str) -> str:
    return f"{file.partition('.')[0]}.small.webp"


def small_copy(data: bytes) -> bytes | None:
    """The small copy, or None when the portrait is small enough as it is."""
    if len(data) <= SMALL_BYTES:
        return None
    try:
        with Image.open(io.BytesIO(data), formats=_FORMATS) as opened:
            if opened.width * opened.height > MAX_PIXELS:
                raise UnreadableImage("the picture has too many pixels")
            # Turned the way the camera noted; that note is not in the copy.
            turned = ImageOps.exif_transpose(opened)
            picture = turned.convert("RGBA" if turned.has_transparency_data else "RGB")
    except UnreadableImage:
        raise
    except (OSError, SyntaxError, ValueError, Image.DecompressionBombError) as error:
        raise UnreadableImage("the picture cannot be read") from error
    out = b""
    for width, quality in _TRIES:
        copy = picture.copy()
        copy.thumbnail((width, width * 3))  # keeps the proportions, never enlarges
        file = io.BytesIO()
        copy.save(file, "WEBP", quality=quality, method=6)
        out = file.getvalue()
        if len(out) <= SMALL_BYTES:
            break
    return out


def write_small(folder: Path, file: str, copy: bytes) -> None:
    """Put the copy beside the original; a reader never sees half a file."""
    target = folder / small_name(file)
    part = target.with_suffix(".part")
    part.write_bytes(copy)
    part.chmod(0o644)
    part.replace(target)


def shown_file(file: str, media_dir: str) -> str:
    """The file a page links to: the small copy when there is one, else the original."""
    if not media_dir:
        return file
    small = small_name(file)
    return small if (Path(media_dir) / small).is_file() else file
