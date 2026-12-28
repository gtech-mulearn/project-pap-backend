"""The releases that are published: folders in the public media folder."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from django.conf import settings

from pap.api.releases.constants import CHECKSUMS, FOLDER, PACKAGE, VERSION


def folder() -> Path | None:
    return Path(settings.MEDIA_DIR) / FOLDER if settings.MEDIA_DIR else None


def packages() -> list[dict[str, Any]]:
    """The data package of every release, newest first."""
    root = folder()
    if root is None or not root.is_dir():
        return []
    found = [
        json.loads((path / PACKAGE).read_text(encoding="utf-8"))
        for path in root.iterdir()
        if VERSION.fullmatch(path.name) and (path / PACKAGE).is_file()
    ]
    return sorted(found, key=lambda p: str(p["created"]), reverse=True)


def _url(version: str, path: str) -> str | None:
    base = settings.MEDIA_BASE_URL
    return f"{base}/{FOLDER}/{version}/{path}" if base else None


def card(package: dict[str, Any]) -> dict[str, Any]:
    version = package["version"]
    licence = package["licenses"][0]
    return {
        "version": version,
        "as_of": package["as_of"],
        "previous_version": package["previous_version"],
        "schema_version": package["schema_version"],
        "chain_head": package["chain_head"],
        "licence": {"code": licence["name"], "title": licence["title"], "url": licence["path"]},
        "package_url": _url(version, PACKAGE),
        "checksums_url": _url(version, CHECKSUMS),
        "files": [
            {
                "name": r["name"],
                "title": r["title"],
                "format": r["format"],
                "rows": r["rows"],
                "bytes": r["bytes"],
                "sha256": r["hash"].removeprefix("sha256:"),
                "url": _url(version, r["path"]),
            }
            for r in package["resources"]
        ],
    }
