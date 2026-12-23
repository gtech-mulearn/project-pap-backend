from __future__ import annotations

from django.contrib.postgres.fields import ArrayField
from django.db import models

from .base import CurrentProjection, Entity, entity_key, ref


class PlaceCurrent(CurrentProjection):
    """A constituency, local body or ward (published values)."""

    entity = entity_key("place_current")
    place_type_code = models.TextField(null=True)
    name = models.JSONField(null=True)
    slug = models.TextField(null=True)
    lgd_code = models.TextField(null=True)
    eci_number = models.IntegerField(null=True)
    seat_type_code = models.TextField(null=True)
    local_body_type_code = models.TextField(null=True)
    ward_number = models.IntegerField(null=True)
    delimitation_year = models.SmallIntegerField(null=True)
    local_body = ref()
    parent_pc = ref()
    # The districts a seat lies in (a seat may span several); a local body's district is
    # the dated local_body_district link instead.
    district_ids = ArrayField(models.UUIDField(), null=True)
    # The shape shown on the map: the newest live version with a publishable source.
    boundary = ref()

    class Meta(CurrentProjection.Meta):
        db_table = "place_current"


class PlaceOverlap(models.Model):
    """A ward or local body that lies in an Assembly segment (they overlap, not nest)."""

    id = models.OneToOneField(Entity, models.DO_NOTHING, db_column="id", primary_key=True)
    state_code = models.TextField()
    place = ref(null=False)
    assembly_seat = ref(null=False)
    mapping_key = models.TextField()

    class Meta:
        managed = False
        db_table = "place_overlap"
