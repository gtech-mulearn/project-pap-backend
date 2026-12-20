"""Records shown beside the official record: government statements, field observations,
profile links, alliances, dated district membership and coverage.

Their values are claims, read with `published_facts()`; these tables only say which
records belong together.
"""

from __future__ import annotations

from django.db import models

from .base import Identity, ref


class GovernmentClaim(Identity):
    """A government progress statement about a promise or a place (never merged with the
    documented status; shown beside it)."""

    source_record = ref(null=False)
    subject = ref(null=False)
    statement_key = models.TextField()

    class Meta(Identity.Meta):
        db_table = "government_claim"


class FieldObservation(Identity):
    """A ward sabha visit or a work site check by the field team."""

    visit_kind_code = models.TextField()
    ward = ref()
    work = ref()
    observation_key = models.TextField()

    class Meta(Identity.Meta):
        db_table = "field_observation"


class FieldObservationSource(models.Model):
    id = models.UUIDField(primary_key=True)
    observation = ref(null=False)
    source_record = ref(null=False)
    source_locators = models.JSONField(null=True)

    class Meta:
        managed = False
        db_table = "field_observation_source"


class PersonLink(Identity):
    """An official profile page of a person (its URL is a claim)."""

    person = ref(null=False)
    link_kind_code = models.TextField()
    link_key = models.TextField()

    class Meta(Identity.Meta):
        db_table = "person_link"


class LocalBodyDistrict(Identity):
    """Dated membership of a local body in a district."""

    local_body = ref(null=False)
    district = ref(null=False)
    assignment_key = models.TextField()

    class Meta(Identity.Meta):
        db_table = "local_body_district"


class Front(Identity):
    """An alliance of parties (LDF, UDF ...). Its name is in party_current."""

    class Meta(Identity.Meta):
        db_table = "front"


class FrontMembership(Identity):
    front = ref(null=False)
    party = ref(null=False)
    membership_key = models.TextField()

    class Meta(Identity.Meta):
        db_table = "front_membership"


class CoverageEntry(models.Model):
    """Whether a kind of record exists for a place yet. Only the public columns are mapped
    (pap_read may read no others: RTI requests stay private)."""

    id = models.UUIDField(primary_key=True)
    place = ref(null=False)
    dataset_code = models.TextField()
    coverage_key = models.TextField()  # the period: "current", a year or a term (alter 0022)
    coverage_state_code = models.TextField()
    last_checked_at = models.DateTimeField()

    class Meta:
        managed = False
        db_table = "coverage_entry"
