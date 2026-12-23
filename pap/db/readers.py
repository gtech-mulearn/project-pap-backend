"""Readers who proved an email or phone, their ratings and messages (alter 0025).

Everything here is private except the scores of a work, and never record data: a rating is an
opinion, not a claim. Written only by pap/reader/ (through the reader_intake login) and, for
replies, switches and blocks, by the staff API.
"""

from __future__ import annotations

from django.db import models
from django.db.models import Func
from django.db.models.functions import Now

from .base import Entity
from .reports import Report


def _uuid() -> Func:
    return Func(function="pap_uuidv7", output_field=models.UUIDField())


class Reader(models.Model):
    id = models.UUIDField(primary_key=True, db_default=_uuid())
    created_at = models.DateTimeField(db_default=Now())
    email_enc = models.TextField(null=True)
    email_hmac = models.TextField(null=True, unique=True)
    phone_hmac = models.TextField(null=True, unique=True)
    lang = models.TextField()
    consent_version = models.TextField()
    consented_at = models.DateTimeField(db_default=Now())
    last_used_at = models.DateTimeField(db_default=Now())
    blocked_at = models.DateTimeField(null=True)
    blocked_by = models.UUIDField(null=True)
    erased_at = models.DateTimeField(null=True)

    class Meta:
        managed = False
        db_table = "reader"


class ReaderChallenge(models.Model):
    """A one-time code that was sent (only its keyed hash)."""

    id = models.UUIDField(primary_key=True, db_default=_uuid())
    created_at = models.DateTimeField(db_default=Now())
    channel_code = models.TextField()
    contact_hmac = models.TextField()
    email_enc = models.TextField(null=True)
    reader = models.ForeignKey(Reader, models.DO_NOTHING, null=True, related_name="+")
    lang = models.TextField()
    consent_version = models.TextField(null=True)
    code_hash = models.TextField()
    attempts = models.IntegerField(default=0)
    expires_at = models.DateTimeField()
    closed_at = models.DateTimeField(null=True)

    class Meta:
        managed = False
        db_table = "reader_challenge"


class ReaderSession(models.Model):
    id = models.UUIDField(primary_key=True, db_default=_uuid())
    created_at = models.DateTimeField(db_default=Now())
    reader = models.ForeignKey(Reader, models.DO_NOTHING, related_name="+")
    token_hash = models.TextField(unique=True)
    expires_at = models.DateTimeField()

    class Meta:
        managed = False
        db_table = "reader_session"


class WorkRating(models.Model):
    """One reader's score of a public work. The public login may read work, score, is_counted."""

    id = models.UUIDField(primary_key=True, db_default=_uuid())
    created_at = models.DateTimeField(db_default=Now())
    updated_at = models.DateTimeField(db_default=Now())
    work = models.ForeignKey(Entity, models.DO_NOTHING, related_name="+")
    reader = models.ForeignKey(Reader, models.DO_NOTHING, related_name="+")
    score = models.SmallIntegerField()
    is_counted = models.BooleanField(default=True)

    class Meta:
        managed = False
        db_table = "work_rating"


class FeatureSwitch(models.Model):
    """Append-only: the latest row of a code is its state now."""

    id = models.UUIDField(primary_key=True, db_default=_uuid())
    created_by = models.UUIDField()
    created_at = models.DateTimeField(db_default=Now())
    code = models.TextField()
    is_on = models.BooleanField()

    class Meta:
        managed = False
        db_table = "feature_switch"


class ReportReply(models.Model):
    """What staff answered a reader, and whether the email went out."""

    id = models.UUIDField(primary_key=True, db_default=_uuid())
    created_by = models.UUIDField()
    created_at = models.DateTimeField(db_default=Now())
    updated_by = models.UUIDField(null=True)
    updated_at = models.DateTimeField(null=True)
    report = models.ForeignKey(Report, models.DO_NOTHING, related_name="replies")
    reply_key = models.UUIDField(unique=True)
    body = models.TextField()
    delivery_code = models.TextField()
    attempts = models.IntegerField()
    last_attempt_at = models.DateTimeField(null=True)
    sent_at = models.DateTimeField(null=True)

    class Meta:
        managed = False
        db_table = "report_reply"
