from __future__ import annotations

from django.db import models

from .base import CurrentProjection, Identity, entity_key, ref


class Topic(models.Model):
    id = models.UUIDField(primary_key=True)
    code = models.TextField(unique=True)
    label = models.JSONField()

    class Meta:
        managed = False
        db_table = "topic"


class Manifesto(Identity):
    """A manifesto: its title, date and language are claims on it (no projection)."""

    election = ref(null=False)
    issuer = ref(null=False)
    scope_place = ref()
    manifesto_key = models.TextField()

    class Meta(Identity.Meta):
        db_table = "manifesto"


class Promise(Identity):
    manifesto = ref(null=False)
    sequence_no = models.IntegerField()

    class Meta(Identity.Meta):
        db_table = "promise"


class PromiseCurrent(CurrentProjection):
    entity = entity_key("promise_current")
    manifesto = ref()
    promise_text = models.JSONField(null=True)
    topic_code = models.TextField(null=True)
    department = ref()
    target_quantity = models.DecimalField(max_digits=10, decimal_places=5, null=True)
    target_unit_code = models.TextField(null=True)
    due_on = models.DateField(null=True)

    class Meta(CurrentProjection.Meta):
        db_table = "promise_current"


class PromisePlace(Identity):
    promise = ref(null=False)
    place = ref(null=False)

    class Meta(Identity.Meta):
        db_table = "promise_place"


class EvidenceLink(Identity):
    """A document or work that bears on a promise (its kind is a claim)."""

    promise = ref(null=False)
    work = ref()
    evidence_source = ref(null=False)

    class Meta(Identity.Meta):
        db_table = "evidence_link"
