from __future__ import annotations

from django.db import models

from .base import CurrentProjection, Identity, entity_key, ref


class ElectionCurrent(CurrentProjection):
    entity = entity_key("election_current")
    name = models.JSONField(null=True)
    authority_code = models.TextField(null=True)
    election_type_code = models.TextField(null=True)
    election_year = models.SmallIntegerField(null=True)
    poll_from = models.DateField(null=True)
    count_on = models.DateField(null=True)

    class Meta(CurrentProjection.Meta):
        db_table = "election_current"


class Contest(Identity):
    """One seat in one election. Its totals are claims on this entity."""

    election = ref(null=False)
    seat = ref(null=False)

    class Meta(Identity.Meta):
        db_table = "contest"


class Candidacy(Identity):
    """One person standing in one contest. Votes and party are claims on this entity."""

    contest = ref(null=False)
    person = ref(null=False)

    class Meta(Identity.Meta):
        db_table = "candidacy"
