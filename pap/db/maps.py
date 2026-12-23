"""The public map: place shapes, PIN codes and the settings admins change (alter 0026)."""

from __future__ import annotations

from django.db import models

from .base import Identity, ref


class Boundary(Identity):
    """One sourced version of a place's shape. The shape itself is read as GeoJSON
    (pap/api/maps/helpers.py), so the geometry column is not mapped here."""

    place = ref(null=False)
    version_key = models.TextField()

    class Meta(Identity.Meta):
        db_table = "boundary"


class PinCodeWard(Identity):
    """A ward that a postal PIN code reaches. One PIN can name several wards."""

    pin_code = models.TextField()
    ward = ref(null=False)

    class Meta(Identity.Meta):
        db_table = "pin_code_ward"


class MapSetting(models.Model):
    """Append-only: the latest row of a state and code is its value now. The public login
    cannot read who changed a setting or why, so those columns are left out here."""

    id = models.UUIDField(primary_key=True)
    state_code = models.TextField()
    code = models.TextField()
    value = models.JSONField()

    class Meta:
        managed = False
        db_table = "map_setting"
