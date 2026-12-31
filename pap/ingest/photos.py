"""Portrait photos supplied by the research team as a folder of image files.

Each file is named for the person it shows ("Hibi Eden.webp"). The importer stores the file
once, keyed by its SHA-256 (rule 2), as a source record with no licence and
`publishable = false` (decision D1 in db_models.md: collectors supply the image only; the
licence, credit and permission are recorded later). Nothing here is published.
"""

from __future__ import annotations

import hashlib
import logging
import re
import shutil
from dataclasses import dataclass
from pathlib import Path

from pap.ingest.constants import MAX_PHOTO_BYTES, MEDIA_TYPES
from pap.util import portraits

logger = logging.getLogger(__name__)

_TITLES = re.compile(r"^(shri|smt|adv|dr|prof)\b\.?\s*")


def match_key(name: str) -> str:
    """Letters only, lower case, leading titles dropped: "Shri T .J. Vinod" -> "tjvinod"."""
    text = name.lower().strip()
    while (stripped := _TITLES.sub("", text)) != text:
        text = stripped.strip()
    return re.sub(r"[^a-z]", "", text)


@dataclass(frozen=True)
class PhotoFile:
    path: Path
    sha256: str
    media_type: str
    size_bytes: int

    @property
    def archive_key(self) -> str:
        return f"{self.sha256}{self.path.suffix.lower()}"


def read_photos(folder: Path) -> tuple[dict[str, PhotoFile], list[str]]:
    """Return {match_key: file} and a list of problems (nothing is copied yet)."""
    photos: dict[str, PhotoFile] = {}
    problems: list[str] = []
    for path in sorted(folder.iterdir()):
        if not path.is_file():
            continue
        media_type = MEDIA_TYPES.get(path.suffix.lower())
        if media_type is None:
            problems.append(f"{path.name}: not a jpg, png or webp image")
            continue
        data = path.read_bytes()
        if not 0 < len(data) <= MAX_PHOTO_BYTES:
            problems.append(f"{path.name}: empty or larger than {MAX_PHOTO_BYTES} bytes")
            continue
        key = match_key(path.stem)
        if key in photos:
            problems.append(f"{path.name}: two files for the same person")
            continue
        photos[key] = PhotoFile(path, hashlib.sha256(data).hexdigest(), media_type, len(data))
    return photos, problems


def find_photo(photos: dict[str, PhotoFile], person_name: str) -> PhotoFile | None:
    key = match_key(person_name)
    if key in photos:
        return photos[key]
    # A file name that repeats the name ("Shibu TheckumpuramShibu Theckumpuram.jpg").
    hits = [p for k, p in photos.items() if len(key) >= 6 and (key in k or k in key)]
    return hits[0] if len(hits) == 1 else None


def store(photo: PhotoFile, media_dir: Path) -> None:
    """Copy the file into the media folder under its hash name (never overwrites), and make
    its small copy."""
    media_dir.mkdir(parents=True, exist_ok=True)
    target = media_dir / photo.archive_key
    if not target.exists():
        shutil.copyfile(photo.path, target)
    if (media_dir / portraits.small_name(photo.archive_key)).exists():
        return
    try:
        small = portraits.small_copy(target.read_bytes())
    except portraits.UnreadableImage as error:
        # The page shows the file as supplied, as it did before small copies.
        logger.warning("no small copy of portrait %s: %s", photo.path.name, error)
        return
    if small is not None:
        portraits.write_small(media_dir, photo.archive_key, small)
