"""Report intake: the one write the public site makes (POST /api/v1/reports).

Rules (doc 6, db_models.md "report"):
- no login; the row is written by the report_intake service account;
- no email or phone: the reply-email decision (E10) is open, so the form has no email field
  and any contact detail typed into the text is refused;
- suggested links are stored as text and never fetched;
- a retried submission (same submission_key) returns the same reference, not a second row;
- every report starts as 'received' and goes to an editor; nothing on the site changes.
"""

from __future__ import annotations

import re
import uuid
from typing import Any
from urllib.parse import urlsplit

from django.db import transaction
from django.db.models import IntegerField, Max
from django.db.models.functions import Cast, Substr
from django.utils import timezone

from pap.db.models import Entity, Report, ServiceAccount
from pap.ingest.text import personal_data_error
from pap.util.response import bad_request, unavailable

# The report table is written through its own database role (report_intake) in production.
# Point this at that database alias when it exists; every write below uses it.
REPORT_DB_ALIAS = "default"
INTAKE_SERVICE_KEY = "report_intake"

ISSUE_KINDS = {
    "number_wrong": "correction",
    "wrong_person_or_party": "correction",
    "out_of_date": "correction",
    "record_missing": "missing_source",
    "translation": "correction",
    "other": "correction",
}
FIELDS = (
    "page_path",
    "issue_kind",
    "description",
    "suggested_url",
    "target_id",
    "submission_key",
    "lang",
)
MAX_DESCRIPTION = 2000
MAX_URL = 500
LANGUAGE_TAGS = ("en", "ml")
_PATH = re.compile(r"^/[^?#\s]{0,300}$")
_PATH_HELP = "page_path must be a site path such as /en/kl/ac/2008/77"
# "RPT-2026-" is 9 characters, so the running number starts at the 10th.
_NUMBER_FROM = len("RPT-2026-") + 1


def check_unknown_fields(payload: dict[str, Any]) -> None:
    unknown = set(payload) - set(FIELDS)
    if unknown:
        raise bad_request(f"unknown field(s): {', '.join(sorted(unknown))}")


def clean_issue_kind(value: Any) -> str:
    if value not in ISSUE_KINDS:
        raise bad_request(f"issue_kind must be one of {', '.join(ISSUE_KINDS)}")
    return str(value)


def clean_description(value: Any) -> str:
    if not isinstance(value, str) or not value.strip():
        raise bad_request("description is required: tell us what is wrong")
    text = value.strip()
    if len(text) > MAX_DESCRIPTION:
        raise bad_request(f"description is longer than {MAX_DESCRIPTION} characters")
    if problem := personal_data_error(text):
        raise bad_request(f"description {problem}. Please remove it.")
    return text


def clean_lang(value: Any) -> str:
    if value not in LANGUAGE_TAGS:
        raise bad_request("lang must be en or ml")
    return str(value)


def clean_page_path(value: Any) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str):
        raise bad_request(_PATH_HELP)
    path = value.split("?", 1)[0].split("#", 1)[0]
    if not _PATH.match(path):
        raise bad_request(_PATH_HELP)
    return path


def clean_url(value: Any) -> str | None:
    if value in (None, ""):
        return None
    if not isinstance(value, str) or len(value) > MAX_URL:
        raise bad_request(f"suggested_url must be a link of at most {MAX_URL} characters")
    parts = urlsplit(value)
    if parts.scheme not in ("http", "https") or not parts.netloc:
        raise bad_request("suggested_url must start with http:// or https://")
    return value


def clean_submission_key(value: Any) -> uuid.UUID:
    try:
        return uuid.UUID(str(value or uuid.uuid4()))
    except ValueError as exc:
        raise bad_request("submission_key must be a UUID") from exc


def next_reference() -> str:
    """The next public reference of this year: RPT-2026-0001, RPT-2026-0002, and so on.

    Call it only while holding the intake lock (see store_report), so two reports never
    get the same number.
    """
    year = timezone.localdate().year
    last = (
        Report.objects.using(REPORT_DB_ALIAS)
        .filter(public_reference__startswith=f"RPT-{year}-")
        .aggregate(last=Max(Cast(Substr("public_reference", _NUMBER_FROM), IntegerField())))["last"]
    )
    return f"RPT-{year}-{(last or 0) + 1:04d}"


def store_report(clean: dict[str, Any]) -> tuple[dict[str, Any], bool]:
    """Insert the report (the only write; uses REPORT_DB_ALIAS). Returns (public view, created).

    `clean` holds the validated fields: issue_kind, description, lang, page_path,
    suggested_url, submission_key and the optional target_id. A repeated submission_key
    returns the first report's reference and writes nothing.
    """
    with transaction.atomic(using=REPORT_DB_ALIAS):
        # Locking the intake account's row makes report creation one at a time, so the
        # reference number and the duplicate check cannot race.
        intake = (
            ServiceAccount.objects.using(REPORT_DB_ALIAS)
            .select_for_update()
            .filter(service_key=INTAKE_SERVICE_KEY)
            .first()
        )
        if intake is None:
            raise unavailable("Report intake is not set up yet.")
        existing = (
            Report.objects.using(REPORT_DB_ALIAS)
            .filter(submission_key=clean["submission_key"])
            .values_list("public_reference", flat=True)
            .first()
        )
        if existing:
            return {"reference": existing, "status": "received"}, False
        target = None
        if clean.get("target_id"):
            target = (
                Entity.objects.using(REPORT_DB_ALIAS)
                .filter(public_id=str(clean["target_id"]))
                .first()
            )
            if target is None:
                raise bad_request("target_id is not a record on this site")
        reference = next_reference()
        Report.objects.using(REPORT_DB_ALIAS).create(
            created_by=intake.id,
            submission_key=clean["submission_key"],
            public_reference=reference,
            report_type_code=ISSUE_KINDS[clean["issue_kind"]],
            issue_kind_code=clean["issue_kind"],
            page_path=clean["page_path"],
            suggested_url=clean["suggested_url"],
            target_entity=target,
            description={clean["lang"]: clean["description"]},
            workflow_state_code="received",
        )
    return {"reference": reference, "status": "received"}, True
