"""The connected spreadsheets (settings.LIVE_SHEETS) and downloading one as .xlsx.

Addresses come only from the server's settings, never from a request, and a redirect is
followed only to the provider's own hosts, so nobody can make the server open another address.
"""

from __future__ import annotations

import re
import zipfile
from collections.abc import Callable
from dataclasses import dataclass
from http.client import HTTPMessage
from pathlib import Path
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

from django.conf import settings
from django.core.exceptions import ImproperlyConfigured

from pap.ingest.constants import MAX_WORKBOOK_BYTES

TIMEOUT = 60  # seconds without an answer
CHUNK = 256 * 1024
_GOOGLE_ID = re.compile(r"/spreadsheets/d/([A-Za-z0-9_-]{20,})")
_CODE = re.compile(r"[a-z][a-z0-9_-]{0,40}")
# Where each provider may send us on to for the file itself.
_GOOGLE = ("docs.google.com", ".googleusercontent.com")
_MICROSOFT = (".sharepoint.com", ".live.com", "1drv.ms", ".microsoftpersonalcontent.com")


class SheetError(Exception):
    """The spreadsheet could not be downloaded; the message is for the admin."""


@dataclass(frozen=True)
class Sheet:
    code: str
    name: str
    url: str  # the address people open

    @property
    def download_url(self) -> str:
        found = _GOOGLE_ID.search(self.url)
        if found and urlsplit(self.url).hostname == "docs.google.com":
            return f"https://docs.google.com/spreadsheets/d/{found[1]}/export?format=xlsx"
        return self.url

    @property
    def hosts(self) -> tuple[str, ...]:
        host = (urlsplit(self.download_url).hostname or "").lower()
        for group in (_GOOGLE, _MICROSOFT):
            if _allowed(host, group):
                return group
        return (host,)

    def describe(self) -> dict[str, str]:
        return {"code": self.code, "name": self.name, "url": self.url}


def _allowed(host: str, hosts: tuple[str, ...]) -> bool:
    return any(host == h or (h.startswith(".") and host.endswith(h)) for h in hosts)


def parse(text: str) -> tuple[Sheet, ...]:
    """`code|Name|https://...` entries, separated by `;` or new lines (PAP_LIVE_SHEETS)."""
    found: list[Sheet] = []
    for entry in re.split(r"[;\n]", text):
        if not entry.strip():
            continue
        parts = [p.strip() for p in entry.split("|")]
        if (
            len(parts) != 3
            or not _CODE.fullmatch(parts[0])
            or not parts[1]
            or not parts[2].startswith("https://")
        ):
            raise ImproperlyConfigured(
                "PAP_LIVE_SHEETS holds `code|Name|https://address` entries separated by `;`"
            )
        if parts[0] in {s.code for s in found}:
            raise ImproperlyConfigured(f"PAP_LIVE_SHEETS names {parts[0]!r} twice")
        found.append(Sheet(*parts))
    return tuple(found)


def connected() -> tuple[Sheet, ...]:
    return parse(settings.LIVE_SHEETS)


def find(code: str) -> Sheet | None:
    return next((s for s in connected() if s.code == code), None)


class _SameProvider(HTTPRedirectHandler):
    def __init__(self, hosts: tuple[str, ...]) -> None:
        self.hosts = hosts

    def redirect_request(
        self, req: Request, fp: Any, code: int, msg: str, headers: HTTPMessage, newurl: str
    ) -> Request | None:
        target = urlsplit(newurl)
        if target.scheme != "https" or not _allowed((target.hostname or "").lower(), self.hosts):
            raise SheetError(
                "The spreadsheet asks for a sign-in. Share it as 'Anyone with the link: Viewer', "
                "then load again."
            )
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def download(sheet: Sheet, target: Path, tell: Callable[[int, int], None]) -> None:
    """Save the sheet's current data to `target`. `tell` hears (bytes so far, bytes in all; 0
    when the provider does not say)."""
    # The address comes from the server's settings and is https (parse).
    request = Request(sheet.download_url, headers={"User-Agent": "Mozilla/5.0 (data loader)"})  # noqa: S310
    size = 0
    try:
        with (
            build_opener(_SameProvider(sheet.hosts)).open(request, timeout=TIMEOUT) as answer,
            target.open("wb") as out,
        ):
            total = int(answer.headers.get("Content-Length") or 0)
            while chunk := answer.read(CHUNK):
                size += len(chunk)
                if size > MAX_WORKBOOK_BYTES:
                    limit = MAX_WORKBOOK_BYTES // (1024 * 1024)
                    raise SheetError(f"The spreadsheet is larger than {limit} MB.")
                out.write(chunk)
                tell(size, total)
    except HTTPError as exc:
        if exc.code in (401, 403):
            why = "is not shared. Share it as 'Anyone with the link: Viewer', then load again."
        elif exc.code == 404:
            why = "was not found. It may have been deleted, or its address may have changed."
        else:
            why = f"could not be downloaded (the provider answered {exc.code}). Try again."
        raise SheetError(f"The spreadsheet {why}") from exc
    except (URLError, TimeoutError, OSError) as exc:
        raise SheetError("The spreadsheet could not be reached. Try again in a minute.") from exc
    if not zipfile.is_zipfile(target):
        raise SheetError(
            "The address did not give an .xlsx file. Check that the spreadsheet is shared as "
            "'Anyone with the link: Viewer'."
        )
