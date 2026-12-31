"""Where uploaded files are kept: a folder on the server's own disk for now.

Owner decision, 17 Dec 2026: files stay on the server until object storage (Cloudflare R2 or
similar) is chosen; only this module knows where they go, so moving them later changes one
class. Each file is stored once under its SHA-256 and extension (rule 2), is never
overwritten, and is written only when the database transaction that records it commits: a
check run (?check=1), a refused upload or a rolled-back write leaves no file behind.

Two places:
- media (settings.MEDIA_DIR): public, served read-only by the media site; images only.
- archive (settings.ARCHIVE_DIR): private, never listed or served; source documents.
"""

from __future__ import annotations

import os
import re
import tempfile
from pathlib import Path

from django.conf import settings
from django.db import transaction

from pap.staff.edits import EditError

_KEY = re.compile(r"[0-9a-f]{64}(\.small)?\.[a-z0-9]{2,8}")  # .small: pap/util/portraits.py


class DiskStore:
    """A flat folder of files named `<sha256>.<ext>`."""

    def __init__(self, root: Path) -> None:
        self.root = root

    def path(self, key: str) -> Path:
        if not _KEY.fullmatch(key):
            raise ValueError(f"not a stored file name: {key!r}")
        return self.root / key

    def exists(self, key: str) -> bool:
        return self.path(key).is_file()

    def save(self, key: str, data: bytes) -> None:
        """Write the file unless it is there already (same name = same bytes)."""
        target = self.path(key)
        if target.is_file():
            return
        self.root.mkdir(parents=True, exist_ok=True)
        # Written beside the target, then renamed: a reader never sees half a file.
        handle, temp = tempfile.mkstemp(dir=self.root, prefix=".upload-")
        try:
            with os.fdopen(handle, "wb") as out:
                out.write(data)
            Path(temp).chmod(0o644)
            Path(temp).replace(target)
        except BaseException:
            Path(temp).unlink(missing_ok=True)
            raise

    def save_on_commit(self, key: str, data: bytes, using: str) -> None:
        self.path(key)  # refuse a bad name now, not after the commit
        transaction.on_commit(lambda: self.save(key, data), using=using)


def _store(folder: str, what: str) -> DiskStore:
    if not folder:
        raise EditError(503, "unavailable", f"{what} uploads are not set up on this server.")
    return DiskStore(Path(folder))


def media() -> DiskStore:
    return _store(settings.MEDIA_DIR, "Image")


def archive() -> DiskStore:
    return _store(settings.ARCHIVE_DIR, "Document")
