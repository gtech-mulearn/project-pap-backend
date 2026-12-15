"""Staff upload of a filled v2 collection template (the "PAP xl sheet template v2").

POST /staff/v1/collection-uploads     multipart form: `file` (.xlsx), optional `check`
                                      (true: run the whole load and roll it back)
    Authorization: Bearer <PAP_UPLOAD_TOKEN>

It runs the same checked upload as `python manage.py load_collection` (see
pap/ingest/collection/upload.py) and answers its report:

    201  loaded                 the upload passed every check and was kept
    200  checked_only           check=true: what would change; nothing was written
    422  rejected               the file was refused before anything was written
    422  checks_failed          an after-upload check failed; the whole upload was undone
    401  unauthorized           no or wrong token
    503  unavailable            uploads are not set up on this server

This is not part of the public API: the public read zone holds no write credentials. Serve
it only from a staff process that has the `importer` database alias. The token is a stop-gap
until staff sign-in with 2FA exists; every upload is recorded as the importer service
account. Photos are not taken here (use the command's --photos).
"""

from __future__ import annotations

import hmac
import logging
import re
import tempfile
import zipfile
from pathlib import Path
from typing import Any

from django.conf import settings
from rest_framework.parsers import MultiPartParser
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView

from pap.ingest.collection.upload import upload
from pap.ingest.constants import MAX_WORKBOOK_BYTES
from pap.util.constants import NO_STORE
from pap.util.response import ApiError, bad_request, unavailable

log = logging.getLogger(__name__)

MIN_TOKEN_LENGTH = 32
TRUE_WORDS = {"1", "true", "yes", "on"}


def _ready() -> str:
    """The database alias uploads write through; 503 when uploads are not set up."""
    alias = settings.UPLOAD_DATABASE
    if alias not in settings.DATABASES or len(settings.UPLOAD_TOKEN) < MIN_TOKEN_LENGTH:
        raise unavailable("Uploads are not set up on this server.")
    return str(alias)


def _authorise(request: Request) -> None:
    given = request.headers.get("Authorization", "")
    scheme, _, token = given.partition(" ")
    if scheme.lower() != "bearer" or not hmac.compare_digest(
        token.strip().encode(), settings.UPLOAD_TOKEN.encode()
    ):
        raise ApiError(401, "unauthorized", "A valid upload token is required.")


def _safe_name(name: str) -> str:
    """The file's own name without folders or odd characters (shown in the report)."""
    stem = re.sub(r"[^\w.-]+", "_", Path(name).name).strip("._") or "upload"
    return stem if stem.lower().endswith(".xlsx") else f"{stem}.xlsx"


def _check_file(path: Path) -> None:
    """An .xlsx is a zip package; refuse anything else and any file carrying macros."""
    if not zipfile.is_zipfile(path):
        raise bad_request("The file is not an .xlsx workbook.")
    with zipfile.ZipFile(path) as package:
        names = [n.lower() for n in package.namelist()]
    if any(n.endswith("vbaproject.bin") for n in names):
        raise bad_request("Workbooks with macros are not accepted (.xlsx only, no macros).")


class CollectionUploadView(APIView):
    parser_classes = [MultiPartParser]

    def post(self, request: Request) -> Response:
        alias = _ready()
        _authorise(request)
        sent = request.FILES.get("file")
        if sent is None:
            raise bad_request("Send the workbook as the multipart field `file`.")
        if not sent.name.lower().endswith(".xlsx"):
            raise bad_request("Only .xlsx files are accepted (no macros).")
        if sent.size > MAX_WORKBOOK_BYTES:
            raise bad_request(f"The file is larger than {MAX_WORKBOOK_BYTES} bytes.")
        check = str(request.data.get("check", "")).strip().lower() in TRUE_WORDS

        with tempfile.TemporaryDirectory(prefix="pap-upload-") as folder:
            path = Path(folder) / _safe_name(sent.name)
            with path.open("wb") as out:
                for chunk in sent.chunks():
                    out.write(chunk)
            _check_file(path)
            result = upload(path, check=check, using=alias)

        report: dict[str, Any] = result.report()
        log.info(
            "collection upload",
            extra={"sha256": result.found.sha256, "outcome": result.outcome, "check": check},
        )
        if result.rejected:
            raise ApiError(422, "rejected", "The file was refused; nothing was written.", report)
        if result.failed:
            raise ApiError(
                422,
                "checks_failed",
                "An after-upload check failed; the whole upload was undone.",
                report,
            )
        response = Response(report, status=201 if result.written else 200)
        response["Cache-Control"] = NO_STORE
        return response
