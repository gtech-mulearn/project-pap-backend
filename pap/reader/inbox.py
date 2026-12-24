"""Private messages from readers: comments on works, error reports and rights of reply.

Only staff read them (/staff/v1/reports); the sender sees their own and the replies. Contact
details typed into the text are refused, and links are stored but never fetched. Nothing on
the site changes because of a message: an editor acts on it.
"""

from __future__ import annotations

from datetime import timedelta
from typing import Any
from urllib.parse import urlsplit

from django.db import transaction
from django.utils import timezone

from pap.api.reports import helpers as checks
from pap.api.reports.constants import ISSUE_KINDS
from pap.db.models import Entity, Reader, Report, ReportReply, ServiceAccount
from pap.reader import service, switches
from pap.reader.constants import (
    INTAKE_SERVICE_KEY,
    MESSAGES_PER_HOUR,
    SENDER_ROLES,
    TARGETS,
    TYPE_COMMENT,
    TYPE_ERROR,
    TYPE_RIGHT_OF_REPLY,
)
from pap.util.response import ApiError, bad_field, bad_request, unavailable

_SWITCH = {
    TYPE_ERROR: switches.ERROR_REPORTS,
    TYPE_COMMENT: switches.COMMENTS,
    TYPE_RIGHT_OF_REPLY: switches.RIGHT_OF_REPLY,
}
_COMMON = {"type", "text", "lang", "target_id", "page_path", "submission_key"}
_EXTRA = {
    TYPE_ERROR: {"issue_kind", "document_url"},
    TYPE_COMMENT: set[str](),
    TYPE_RIGHT_OF_REPLY: {"sender_role", "document_url"},
}


def _link(value: Any) -> str | None:
    link = checks.clean_url(value)
    # https://official-site@other-site/ opens other-site: refused, staff will click these.
    if link and ("@" in urlsplit(link).netloc or any(ch.isspace() for ch in link)):
        raise bad_field("document_url", "This is not a plain web link.")
    return link


def _clean(body: Any) -> dict[str, Any]:
    """The checked message, in the columns of `report`. Plain-English 400 on any problem."""
    if not isinstance(body, dict):
        raise bad_request("send a JSON object")
    kind = body.get("type")
    if not isinstance(kind, str) or kind not in _SWITCH:
        raise bad_field("type", f"type must be one of {', '.join(_SWITCH)}")
    if unknown := set(body) - _COMMON - _EXTRA[kind]:
        names = sorted(unknown)
        raise bad_request(f"unknown field(s): {', '.join(names)}", {"fields": names})
    issue = checks.clean_issue_kind(body.get("issue_kind")) if kind == TYPE_ERROR else None
    text = checks.clean_text(body.get("text"))
    role = None
    if kind == TYPE_RIGHT_OF_REPLY:
        role = body.get("sender_role")
        if role not in SENDER_ROLES:
            raise bad_field("sender_role", f"sender_role must be one of {', '.join(SENDER_ROLES)}")
        if not body.get("document_url"):
            raise bad_field(
                "document_url", "A right of reply needs a link to an official document."
            )
    if TARGETS[kind] and not body.get("target_id"):
        raise bad_field("target_id", "target_id is required: the record this is about")
    return {
        "report_type_code": ISSUE_KINDS[issue] if issue else kind,
        "issue_kind_code": issue,
        "sender_role_code": role,
        "description": {checks.clean_lang(body.get("lang", "en")): text},
        "page_path": checks.clean_page_path(body.get("page_path")),
        "suggested_url": _link(body.get("document_url")),
        "submission_key": checks.clean_submission_key(body.get("submission_key")),
    }


def _target(db: str, kind: str, public_id: Any) -> Entity | None:
    if not public_id:
        return None
    # Named columns only: the reader login may not read the rest of the registry.
    found = (
        Entity.objects.using(db)
        .only("id", "public_id", "entity_type_code")
        .filter(public_id=str(public_id))
        .first()
    )
    if found is None:
        raise bad_field("target_id", "target_id is not a record on this site")
    allowed = TARGETS[kind]
    if allowed and found.entity_type_code not in allowed:
        raise bad_field(
            "target_id", f"This kind of message is only about a {' or '.join(allowed)}."
        )
    return found


def send(reader: Reader, body: Any) -> tuple[dict[str, Any], bool]:
    """Store the message. Returns (receipt, created); the same submission_key is stored once."""
    db = service.alias()
    clean = _clean(body)
    service.may_send(reader, _SWITCH[body["type"]])
    target = _target(db, body["type"], body.get("target_id"))
    reports = Report.objects.using(db)
    with transaction.atomic(using=db):
        # One message at a time, so numbers never repeat and a double click is seen.
        service.lock(db, "reader-messages")
        earlier = reports.filter(submission_key=clean["submission_key"]).first()
        if earlier is not None:
            if earlier.reader_id != reader.id:
                raise ApiError(409, "exists", "This submission_key was used already.")
            return {"reference": earlier.public_reference, "status": "received"}, False
        hour_ago = timezone.now() - timedelta(hours=1)
        if reports.filter(reader_id=reader.id, created_at__gt=hour_ago).count() >= (
            MESSAGES_PER_HOUR
        ):
            raise ApiError(
                429, "too_many_requests", "You have sent many messages. Try again in an hour."
            )
        intake = (
            ServiceAccount.objects.using(db)
            .filter(service_key=INTAKE_SERVICE_KEY)
            .values_list("id", flat=True)
            .first()
        )
        if intake is None:
            raise unavailable("Messages are not set up on this server.")
        reference = checks.next_reference(db)
        reports.create(
            created_by=intake,
            reader_id=reader.id,
            public_reference=reference,
            target_entity=target,
            workflow_state_code="received",
            **clean,
        )
        service.used(db, reader)
    return {"reference": reference, "status": "received"}, True


def mine(reader: Reader, limit: int, offset: int) -> tuple[list[dict[str, Any]], int]:
    """One page of the reader's own messages, newest first, with the replies (no staff names),
    and how many messages there are in all."""
    db = service.alias()
    sent = Report.objects.using(db).filter(reader_id=reader.id)
    found = list(
        sent.order_by("-created_at", "-id").values(
            "id",
            "public_reference",
            "report_type_code",
            "issue_kind_code",
            "description",
            "page_path",
            "suggested_url",
            "target_entity__public_id",
            "workflow_state_code",
            "created_at",
        )[offset : offset + limit]
    )
    replies: dict[Any, list[dict[str, Any]]] = {}
    for report_id, body, at in (
        ReportReply.objects.using(db)
        .filter(report_id__in=[row["id"] for row in found])
        .order_by("created_at", "id")
        .values_list("report_id", "body", "created_at")
    ):
        replies.setdefault(report_id, []).append({"text": body, "sent_at": at.isoformat()})
    page = [
        {
            "reference": row["public_reference"],
            "type": row["report_type_code"]
            if row["report_type_code"] in (TYPE_COMMENT, TYPE_RIGHT_OF_REPLY)
            else TYPE_ERROR,
            "issue_kind": row["issue_kind_code"],
            "text": next(iter(row["description"].values()), ""),
            "page_path": row["page_path"],
            "document_url": row["suggested_url"],
            "record_id": row["target_entity__public_id"],
            "state": row["workflow_state_code"],
            "sent_at": row["created_at"].isoformat(),
            "replies": replies.get(row["id"], []),
        }
        for row in found
    ]
    return page, sent.count()
