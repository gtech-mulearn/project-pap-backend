"""The browse hierarchy: which places sit directly below a place."""

from __future__ import annotations

from uuid import UUID

from pap.db.models import PlaceCurrent, PlaceOverlap
from pap.shared.constants import PLACE_LOCAL_BODY


def child_ids(parent: PlaceCurrent) -> set[UUID]:
    """Places directly below on the browse path: seat -> Assembly seats -> bodies -> wards."""
    ids: set[UUID] = set()
    if parent.seat_type_code == "pc":
        ids |= set(
            PlaceCurrent.objects.filter(parent_pc_id=parent.entity_id).values_list(
                "entity_id", flat=True
            )
        )
    if parent.seat_type_code == "ac":
        ids |= set(
            PlaceOverlap.objects.filter(assembly_seat_id=parent.entity_id).values_list(
                "place_id", flat=True
            )
        )
    if parent.place_type_code == PLACE_LOCAL_BODY:
        ids |= set(
            PlaceCurrent.objects.filter(
                local_body_id=parent.entity_id, place_type_code="ward"
            ).values_list("entity_id", flat=True)
        )
    return ids
