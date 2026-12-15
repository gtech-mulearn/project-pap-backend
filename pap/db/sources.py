from __future__ import annotations

from django.contrib.postgres.fields import ArrayField
from django.db import models

from .base import CurrentProjection, Entity, entity_key, ref


class SourceCurrent(CurrentProjection):
    """A source record as shown on the record page (a link now, a stored file later)."""

    entity = entity_key("source_current")
    hash12 = models.TextField(null=True)
    record_type_code = models.TextField(null=True)
    title = models.JSONField(null=True)
    issuer_name = models.JSONField(null=True)
    official_reference = models.TextField(null=True)
    document_on = models.DateField(null=True)
    original_url = models.TextField(null=True)
    page_count = models.IntegerField(null=True)
    language_tags = ArrayField(models.TextField(), null=True)
    licence_code = models.TextField(null=True)
    sha256_hex = models.TextField(null=True)
    collected_at = models.DateTimeField(null=True)
    is_archived = models.BooleanField(null=True)

    class Meta(CurrentProjection.Meta):
        db_table = "source_current"


class SourceRecord(models.Model):
    """Only the flag that decides whether a claim may be published."""

    id = models.OneToOneField(Entity, models.DO_NOTHING, db_column="id", primary_key=True)
    publishable = models.BooleanField()

    class Meta:
        managed = False
        db_table = "source_record"


class Claim(models.Model):
    """One value of one field of one record, with its source (the claims ledger)."""

    id = models.UUIDField(primary_key=True)
    state_code = models.TextField()
    entity = models.ForeignKey(Entity, models.DO_NOTHING, related_name="claims")
    field_key = models.TextField()
    value = models.JSONField()
    valid_from = models.DateField()
    valid_to = models.DateField(null=True)
    source_record = ref(null=False)
    source_locator = models.JSONField()
    supersedes_claim_id = models.UUIDField(null=True)
    supersession_reason = models.JSONField(null=True)
    publishable = models.BooleanField()
    chain_seq = models.BigIntegerField()
    created_at = models.DateTimeField()

    class Meta:
        managed = False
        db_table = "claim"


class ClaimEvent(models.Model):
    """Something that happened to a claim; 'verified' means a checker confirmed it."""

    id = models.UUIDField(primary_key=True)
    state_code = models.TextField()
    claim_id = models.UUIDField()
    event_type_code = models.TextField()
    created_by = models.UUIDField()
    created_at = models.DateTimeField()

    class Meta:
        managed = False
        db_table = "claim_event"
