"""Upload a filled v2 collection template (the "PAP xl sheet template v2") from the website.

Two steps:

Both steps need a signed-in person holding the extractor role (or admin) for the file's
state (Authorization: Bearer <access token>, see pap/accounts/); a file for another state
answers 403 out_of_scope.

1. POST /staff/v1/collection-uploads/check    multipart form: `file` (.xlsx)
   Checks the sheet against template v2 and runs the whole load inside a transaction that
   is rolled back, so nothing is saved. Always answers 200 with the report in plain words
   (pap/staff/explain.py): a headline, totals, a summary per tab, and every problem with
   where it is (tab, row, column, cell), what it means, what happens and how to fix it.
   `can_upload` says whether the file can be uploaded; if so, `confirm_token` is set.

2. POST /staff/v1/collection-uploads          multipart form: `file` (the same .xlsx) and
                                              `confirm_token` (from step 1)
   The person has read the warnings and confirmed. The same file is checked and loaded
   again (the database may have changed since step 1) and kept if every check passes:
       201  loaded                 saved; the report says what was saved and left out
       400  confirmation_required  no token, a token for another file, or older than a day
       422  rejected               the file was refused; nothing was written
       422  checks_failed          an after-upload check failed; the whole upload was undone

Both steps answer 503 when uploads are not set up on this server (no `importer` database
login) and 429 after too many uploads from one connection (DEFAULT_THROTTLE_RATES
"uploads"). Browsers on the origins in PAP_UPLOAD_ALLOWED_ORIGINS may call them (CORS).

The loaded rows are recorded as the importer service account (only the importer writes
loader claims); the log line names the signed-in person who uploaded. This is not part of the public
read API: serve it only from a process that has the `importer` database alias. Photos are
not taken here (use `load_collection --photos`).
"""

from __future__ import annotations

import hashlib
import logging
import re
import tempfile
import zipfile
from pathlib import Path
from typing import Any

from django.conf import settings
from django.core import signing
from rest_framework.parsers import MultiPartParser
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView

from pap.accounts.authentication import StaffJWTAuthentication
from pap.accounts.permissions import StaffOnly
from pap.api.reports.throttles import ReportRateThrottle
from pap.ingest.collection.upload import OutOfScope, Upload, upload
from pap.ingest.constants import MAX_WORKBOOK_BYTES
from pap.staff import permissions as allowed
from pap.staff.actor import actor
from pap.staff.explain import explain
from pap.util.constants import NO_STORE
from pap.util.response import ApiError, bad_request, unavailable

log = logging.getLogger(__name__)

CONFIRM_SALT = "pap.staff.collection-upload"
CONFIRM_MAX_AGE = 24 * 60 * 60  # seconds a check stays valid for the upload step


class UploadRateThrottle(ReportRateThrottle):
    """One bucket per connection for both steps (a check runs the whole load)."""

    scope = "uploads"


def _ready() -> str:
    """The database alias uploads write through; 503 when uploads are not set up."""
    alias = settings.UPLOAD_DATABASE
    if alias not in settings.DATABASES:
        raise unavailable("Uploads are not set up on this server.")
    return str(alias)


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


def confirm_token(sha256: str) -> str:
    """A signed, dated note that this exact file passed the check step."""
    return signing.dumps({"sha256": sha256}, salt=CONFIRM_SALT)


def _confirmed_sha256(token: str) -> str | None:
    try:
        data = signing.loads(token, salt=CONFIRM_SALT, max_age=CONFIRM_MAX_AGE)
    except signing.BadSignature:  # also covers an expired token
        return None
    return str(data.get("sha256", "")) if isinstance(data, dict) else None


class _UploadView(APIView):
    authentication_classes = [StaffJWTAuthentication]
    permission_classes = [StaffOnly]
    parser_classes = [MultiPartParser]
    throttle_classes = [UploadRateThrottle]
    read_roles: tuple[str, ...] = allowed.ADMIN_ONLY
    write_roles: tuple[str, ...] = allowed.UPLOAD

    def initial(self, request: Request, *args: Any, **kwargs: Any) -> None:
        _ready()  # not set up answers 503 before sign-in is even checked
        super().initial(request, *args, **kwargs)

    def run(self, request: Request, *, check: bool) -> tuple[Upload, dict[str, Any]]:
        """Save the sent file to a temporary folder, check (and load) it, explain it."""
        alias = _ready()
        sent = request.FILES.get("file")
        if sent is None:
            raise bad_request("Send the workbook as the multipart field `file`.")
        if not sent.name.lower().endswith(".xlsx"):
            raise bad_request("Only .xlsx files are accepted (no macros).")
        if sent.size > MAX_WORKBOOK_BYTES:
            raise bad_request(f"The file is larger than {MAX_WORKBOOK_BYTES} bytes.")

        with tempfile.TemporaryDirectory(prefix="pap-upload-") as folder:
            path = Path(folder) / _safe_name(sent.name)
            with path.open("wb") as out:
                for chunk in sent.chunks():
                    out.write(chunk)
            _check_file(path)
            if not check:
                self.require_confirmation(request, path)
            person = actor(request)
            try:
                result = upload(
                    path,
                    check=check,
                    using=alias,
                    allow_state=lambda state: person.covers(state, self.write_roles),
                )
            except OutOfScope as exc:
                raise ApiError(
                    403,
                    "out_of_scope",
                    f"Your role does not cover state {exc.state!r}, which this file is for.",
                    {"state": exc.state},
                ) from exc
            report = explain(result, path)
        log.info(
            "collection upload",
            extra={
                "sha256": result.found.sha256,
                "outcome": result.outcome,
                "check": check,
                "uploaded_by": str(person.id),
            },
        )
        return result, report

    def require_confirmation(self, request: Request, path: Path) -> None:
        token = str(request.data.get("confirm_token", "")).strip()
        confirmed = _confirmed_sha256(token) if token else None
        if confirmed is None or confirmed != hashlib.sha256(path.read_bytes()).hexdigest():
            raise ApiError(
                400,
                "confirmation_required",
                "Check this file first, read its warnings, then upload it with the "
                "confirm_token the check gave (valid for one day, for this exact file).",
            )

    def finalize_response(
        self, request: Request, response: Response, *args: Any, **kwargs: Any
    ) -> Response:
        response = super().finalize_response(request, response, *args, **kwargs)
        response["Cache-Control"] = NO_STORE
        origin = request.headers.get("Origin")
        allowed = settings.UPLOAD_ALLOWED_ORIGINS
        if origin and ("*" in allowed or origin in allowed):
            response["Access-Control-Allow-Origin"] = "*" if "*" in allowed else origin
            response["Access-Control-Allow-Methods"] = "POST, OPTIONS"
            response["Access-Control-Allow-Headers"] = "Authorization, Content-Type"
            response["Access-Control-Max-Age"] = "600"
            if "*" not in allowed:
                response["Vary"] = "Origin"
        return response

    def options(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        """CORS preflight: no body."""
        return Response(status=204)


class CollectionCheckView(_UploadView):
    def post(self, request: Request) -> Response:
        result, report = self.run(request, check=True)
        ready = not (result.rejected or result.failed)
        report["outcome"] = "ready" if ready else result.outcome
        report["can_upload"] = ready
        report["confirm_token"] = confirm_token(result.found.sha256) if ready else None
        return Response(report, status=200)


class CollectionUploadView(_UploadView):
    def post(self, request: Request) -> Response:
        result, report = self.run(request, check=False)
        if result.rejected:
            raise ApiError(422, "rejected", "The file was refused; nothing was written.", report)
        if result.failed:
            raise ApiError(
                422,
                "checks_failed",
                "An after-upload check failed; the whole upload was undone.",
                report,
            )
        return Response(report, status=201)
