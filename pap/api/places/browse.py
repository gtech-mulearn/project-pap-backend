"""The browse hierarchy: which places sit directly below a place."""

from __future__ import annotations

from uuid import UUID

from pap.api.places.helpers import body_districts, district_seat_ids, overlaps
from pap.db.models import PlaceCurrent
from pap.shared.constants import PLACE_DISTRICT, PLACE_LOCAL_BODY


def child_ids(parent: PlaceCurrent) -> set[UUID]:
    """Places directly below on the browse path: seat -> Assembly seats -> bodies -> wards,
    and district -> its local bodies and the seats recorded in it."""
    ids: set[UUID] = set()
    if parent.place_type_code == PLACE_DISTRICT:
        ids |= set(
            body_districts()
            .filter(district_id=parent.entity_id)
            .values_list("local_body_id", flat=True)
        )
        # And the Lok Sabha and Assembly seats recorded in the district (a seat can lie in
        # two districts, so it is listed under both).
        ids |= district_seat_ids(parent.entity_id)
    if parent.seat_type_code == "pc":
        ids |= set(
            PlaceCurrent.objects.filter(parent_pc_id=parent.entity_id).values_list(
                "entity_id", flat=True
            )
        )
    if parent.seat_type_code == "ac":
        ids |= set(
            overlaps().filter(assembly_seat_id=parent.entity_id).values_list("place_id", flat=True)
        )
    if parent.place_type_code == PLACE_LOCAL_BODY:
        ids |= set(
            PlaceCurrent.objects.filter(
                local_body_id=parent.entity_id, place_type_code="ward"
            ).values_list("entity_id", flat=True)
        )
    return ids
