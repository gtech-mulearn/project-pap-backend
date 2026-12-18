from __future__ import annotations

from django.db import models

from .base import CurrentProjection, Entity, Identity, entity_key, ref


class PersonCurrent(CurrentProjection):
    entity = entity_key("person_current")
    name = models.JSONField(null=True)
    slug = models.TextField(null=True)
    gender_code = models.TextField(null=True)
    links = models.JSONField(null=True)
    photo_file = models.TextField(null=True)
    search_key = models.TextField(null=True)

    class Meta(CurrentProjection.Meta):
        db_table = "person_current"


class PersonRedirect(models.Model):
    """A retired person ID after a merge, pointing at the person who was kept.

    Rebuilt by the staff merge service from the active merges in `merge_log`; a reversed
    merge removes its row. Reads use it to show one person once (pap/api/common/merged.py).
    """

    id = models.UUIDField(primary_key=True)
    retired_person_id = models.UUIDField()
    target_person_id = models.UUIDField()
    merge_log_id = models.UUIDField()

    class Meta:
        managed = False
        db_table = "person_redirect"


class PartyCurrent(CurrentProjection):
    entity = entity_key("party_current")
    name = models.JSONField(null=True)
    short_name = models.JSONField(null=True)
    slug = models.TextField(null=True)

    class Meta(CurrentProjection.Meta):
        db_table = "party_current"


class OrganisationCurrent(CurrentProjection):
    entity = entity_key("organisation_current")
    name = models.JSONField(null=True)

    class Meta(CurrentProjection.Meta):
        db_table = "organisation_current"


class Post(Identity):
    """A seat that has holders over time, for example the MLA post of one constituency."""

    id = models.OneToOneField(
        Entity, models.DO_NOTHING, db_column="id", primary_key=True, related_name="post"
    )
    place = ref(null=False)
    role_code = models.TextField()
    post_key = models.TextField()

    class Meta(Identity.Meta):
        db_table = "post"


class LegislatureTerm(Identity):
    """One elected body's term, for example the Kalamassery council 2025-2030."""

    id = models.OneToOneField(
        Entity,
        models.DO_NOTHING,
        db_column="id",
        primary_key=True,
        related_name="legislature_term",
    )
    body_code = models.TextField()
    body_place = ref(null=False)
    term_key = models.TextField()

    class Meta(Identity.Meta):
        db_table = "legislature_term"


class OfficeTermCurrent(CurrentProjection):
    """One person holding one post for one term."""

    entity = entity_key("office_term_current")
    post = ref()
    person = ref()
    place = ref()
    party = ref()
    start_on = models.DateField(null=True)
    end_on = models.DateField(null=True)
    portfolio = models.JSONField(null=True)
    legislature_term = ref()

    class Meta(CurrentProjection.Meta):
        db_table = "office_term_current"
