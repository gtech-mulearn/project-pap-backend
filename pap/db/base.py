"""Shared pieces of the read models.

The schema lives in database/ as SQL (alters); Django never creates or changes these
tables, so every model sets managed = False. database/tools/check_models.py fails CI when
a model and the real table disagree.

Two kinds of tables are read:
- identity tables hold only IDs and defining keys (contest, candidacy, work_place ...);
- `*_current` tables are the published projection of the claims ledger: one row per
  entity with its latest public values and `fact_refs`, the citation of every value.
"""

from __future__ import annotations

from typing import Any

from django.db import models


class Entity(models.Model):
    """Registry of every public record: its national ID and kind."""

    id = models.UUIDField(primary_key=True)
    public_id = models.TextField(unique=True)
    entity_type_code = models.TextField()
    state_code = models.TextField()

    class Meta:
        managed = False
        db_table = "entity"

    def __str__(self) -> str:
        return str(self.public_id)


class Identity(models.Model):
    """An identity table: its primary key is the entity's ID."""

    id = models.OneToOneField(Entity, models.DO_NOTHING, db_column="id", primary_key=True)
    state_code = models.TextField()

    class Meta:
        abstract = True
        managed = False


class CurrentProjection(models.Model):
    """Columns shared by every `*_current` table. `entity` is added by each subclass."""

    state_code = models.TextField()
    public_id = models.TextField()
    as_of_date = models.DateField()
    fact_refs = models.JSONField()

    class Meta:
        abstract = True
        managed = False


def entity_key(related_name: str) -> Any:
    """The `entity` column of a `*_current` table (one current row per entity)."""
    return models.OneToOneField(
        Entity,
        models.DO_NOTHING,
        db_column="entity_id",
        primary_key=True,
        related_name=related_name,
    )


def ref(null: bool = True) -> Any:
    """A column that holds another entity's ID (no reverse accessor)."""
    return models.ForeignKey(Entity, models.DO_NOTHING, null=null, blank=null, related_name="+")
