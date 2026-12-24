"""Checks shared by every reader message (pap/reader/inbox.py).

- any contact detail typed into the text is refused (the sender's own is kept elsewhere,
  encrypted);
- suggested links are stored as text and never fetched;
- a message's reference number is given here (RPT-2026-0001).
"""

from __future__ import annotations

import re
import uuid
from typing import Any
from urllib.parse import urlsplit

from django.db.models import IntegerField, Max
from django.db.models.functions import Cast, Substr
from django.utils import timezone

from pap.api.reports.constants import ISSUE_KINDS, MAX_DESCRIPTION, MAX_URL
from pap.db.models import Report
from pap.ingest.text import personal_data_error
from pap.shared.constants import LANGUAGES
from pap.util.response import bad_field

_PATH = re.compile(r"^/[^?#\s]{0,300}$")
_PATH_HELP = "page_path must be a site path such as /en/kl/ac/2008/77"
# "RPT-2026-" is 9 characters, so the running number starts at the 10th.
_NUMBER_FROM = len("RPT-2026-") + 1


def clean_issue_kind(value: Any) -> str:
    if not isinstance(value, str) or value not in ISSUE_KINDS:
        raise bad_field("issue_kind", f"issue_kind must be one of {', '.join(ISSUE_KINDS)}")
    return value


def clean_text(value: Any) -> str:
    """The message itself. Readers see these errors as they are, so they name no field."""
    if not isinstance(value, str) or not value.strip():
        raise bad_field("text", "Write your message.")
    text = value.strip()
    if len(text) > MAX_DESCRIPTION:
        raise bad_field("text", f"Your message is longer than {MAX_DESCRIPTION:,} characters.")
    if problem := personal_data_error(text):
        what, _, why = problem.partition("; ")
        raise bad_field("text", f"Your message {what}. Please remove it: {why}.")
    if "\x00" in text:
        raise bad_field("text", "Your message has a character that cannot be stored.")
    return text


def clean_lang(value: Any) -> str:
    if value not in LANGUAGES:
        raise bad_field("lang", "lang must be en or ml")
    return str(value)


def clean_page_path(value: Any) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str):
        raise bad_field("page_path", _PATH_HELP)
    path = value.split("?", 1)[0].split("#", 1)[0]
    if not _PATH.match(path):
        raise bad_field("page_path", _PATH_HELP)
    return path


def clean_url(value: Any) -> str | None:
    if value in (None, ""):
        return None
    if not isinstance(value, str) or len(value) > MAX_URL:
        raise bad_field("document_url", f"The link must be at most {MAX_URL} characters.")
    parts = urlsplit(value)
    if parts.scheme not in ("http", "https") or not parts.netloc:
        raise bad_field("document_url", "The link must start with http:// or https://.")
    return value


def clean_submission_key(value: Any) -> uuid.UUID:
    try:
        return uuid.UUID(str(value or uuid.uuid4()))
    except ValueError as exc:
        raise bad_field("submission_key", "submission_key must be a UUID") from exc


def next_reference(alias: str) -> str:
    """The next public reference of this year: RPT-2026-0001, RPT-2026-0002, and so on.

    Call it only while holding the reader-messages lock (see inbox.send), so two reports never
    get the same number.
    """
    year = timezone.localdate().year
    last = (
        Report.objects.using(alias)
        .filter(public_reference__startswith=f"RPT-{year}-")
        .aggregate(last=Max(Cast(Substr("public_reference", _NUMBER_FROM), IntegerField())))["last"]
    )
    return f"RPT-{year}-{(last or 0) + 1:04d}"
