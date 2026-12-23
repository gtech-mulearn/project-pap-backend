from __future__ import annotations

from django.db import models
from django.db.models import Func
from django.db.models.functions import Now

from .base import Entity


class ServiceAccount(models.Model):
    """The service logins of the system (only the columns report intake needs)."""

    id = models.UUIDField(primary_key=True)
    service_key = models.TextField(null=True)

    class Meta:
        managed = False
        db_table = "user"


class Report(models.Model):
    """A private message from a reader: a correction, right of reply or comment.

    Written only through pap/reader/inbox.py. No contact details: the sender is `reader`
    (empty on the anonymous reports sent before alter 0025).
    """

    id = models.UUIDField(
        primary_key=True, db_default=Func(function="pap_uuidv7", output_field=models.UUIDField())
    )
    created_by = models.UUIDField()
    created_at = models.DateTimeField(db_default=Now())
    updated_by = models.UUIDField(null=True)
    updated_at = models.DateTimeField(null=True)
    submission_key = models.UUIDField(unique=True)
    public_reference = models.TextField(unique=True)
    report_type_code = models.TextField()
    issue_kind_code = models.TextField(null=True)
    page_path = models.TextField(null=True)
    suggested_url = models.TextField(null=True)
    target_entity = models.ForeignKey(
        Entity, models.DO_NOTHING, null=True, related_name="+", db_column="target_entity_id"
    )
    target_claim_state_code = models.TextField(null=True)
    target_claim_id = models.UUIDField(null=True)
    scope_place_id = models.UUIDField(null=True)
    description = models.JSONField()
    workflow_state_code = models.TextField()
    resolution_code = models.TextField(null=True)
    closed_at = models.DateTimeField(null=True)
    reader = models.ForeignKey(
        "db.Reader", models.DO_NOTHING, null=True, related_name="+", db_column="reader_id"
    )
    sender_role_code = models.TextField(null=True)

    class Meta:
        managed = False
        db_table = "report"
