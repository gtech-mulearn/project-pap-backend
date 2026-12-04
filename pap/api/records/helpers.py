"""Source record page: the record, and the pages that cite it.

Replaces the old source_current / source_usage / entity_label SQL. A record whose
`publishable` flag is false (a "restricted: link only" source) is never shown.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from typing import Any
from uuid import UUID

from django.db.models import Count
from django.db.models.functions import Coalesce

from pap.db.models import (
    Claim,
    ElectionCurrent,
    PartyCurrent,
    PersonCurrent,
    PlaceCurrent,
    PromiseCurrent,
    SourceCurrent,
    SourceRecord,
    WorkCurrent,
)
from pap.util.response import not_found

# (kind, model, subtype column, name column) of every record that can cite a source.
LABELLED: tuple[tuple[str, type[Any], str | None, str], ...] = (
    ("place", PlaceCurrent, "place_type_code", "name"),
    ("person", PersonCurrent, None, "name"),
    ("party", PartyCurrent, None, "short_name"),
    ("election", ElectionCurrent, "election_type_code", "name"),
    ("work", WorkCurrent, "category_code", "title"),
    ("promise", PromiseCurrent, "topic_code", "promise_text"),
    ("source", SourceCurrent, "record_type_code", "title"),
)


@dataclass(frozen=True)
class Usage:
    """One record that cites the source, with how many of its fields do."""

    id: str
    type: str
    field_count: int
    name: Any
    kind: str | None


def get_record(hash12: str) -> SourceCurrent:
    record = SourceCurrent.objects.filter(hash12=hash12).first()
    hidden = (
        record is not None
        and not SourceRecord.objects.filter(id=record.entity_id, publishable=True).exists()
    )
    if record is None or hidden:
        raise not_found("source record")
    return record


def labels(entity_ids: Iterable[UUID]) -> dict[UUID, tuple[str, Any]]:
    """(kind, name) of every published record among the IDs (the old entity_label view)."""
    ids = list(entity_ids)
    found: dict[UUID, tuple[str, Any]] = {}
    if not ids:
        return found
    for kind, model, _subtype, name in LABELLED:
        rows = model.objects.filter(entity_id__in=ids)
        if kind == "party":  # a party is shown by its short name, else its full name
            rows = rows.annotate(label=Coalesce("short_name", "name")).values_list(
                "entity_id", "label"
            )
        else:
            rows = rows.values_list("entity_id", name)
        for entity_id, value in rows:
            found[entity_id] = (kind, value)
    return found


def _sort_key(item: Usage) -> tuple[str, bool, str, str]:
    name_en = item.name.get("en") if isinstance(item.name, dict) else None
    return (item.type, name_en is None, name_en or "", item.id)


def used_by(source_id: UUID) -> list[Usage]:
    """Published records that cite the source: by record type, then English name."""
    rows = (
        Claim.objects.filter(source_record_id=source_id, publishable=True)
        .order_by()
        .values("entity_id", "entity__public_id", "entity__entity_type_code")
        .annotate(fields=Count("field_key", distinct=True))
    )
    names = labels(r["entity_id"] for r in rows)
    usage = [
        Usage(
            id=r["entity__public_id"],
            type=r["entity__entity_type_code"],
            field_count=r["fields"],
            name=names.get(r["entity_id"], (None, None))[1],
            kind=names.get(r["entity_id"], (None, None))[0],
        )
        for r in rows
    ]
    return sorted(usage, key=_sort_key)
