"""How places relate to each other (read with the ORM; replaces the old place_* views).

Seats and local bodies overlap, they do not nest. The browse path is:

    Lok Sabha seat -> Assembly seats -> local bodies (through place_overlap) -> wards

so a local body in two Assembly segments has two Assembly ancestors, and a ward belongs to
its local body, that body's segments and their Lok Sabha seat.
"""

from __future__ import annotations

from collections.abc import Iterable
from typing import Any
from uuid import UUID

from django.db.models import QuerySet

from pap.db.models import PlaceCurrent, PlaceOverlap
from pap.util.response import not_found

PLACE_TYPES = ("lok_sabha_constituency", "assembly_constituency", "local_body", "ward")


def place_rows() -> QuerySet[PlaceCurrent]:
    return PlaceCurrent.objects.select_related(
        "local_body__place_current", "parent_pc__place_current"
    )


def get_place(public_id: str) -> PlaceCurrent:
    place = place_rows().filter(public_id=public_id).first()
    if place is None:
        raise not_found("place")
    return place


def body_id_of(place: PlaceCurrent) -> UUID | None:
    """The local body a place belongs to: itself, or the body of a ward."""
    if place.place_type_code == "local_body":
        return place.entity_id
    if place.place_type_code == "ward":
        return place.local_body_id
    return None


def assembly_seat_ids_of(place: PlaceCurrent) -> set[UUID]:
    """Ids of the Assembly segments a ward or local body lies in.

    A ward that has mappings of its own (a body split between segments) uses only those;
    otherwise it takes the mappings of its local body.
    """
    if place.place_type_code == "ward":
        own = set(
            PlaceOverlap.objects.filter(place_id=place.entity_id).values_list(
                "assembly_seat_id", flat=True
            )
        )
        if own:
            return own
    body_id = body_id_of(place)
    if body_id is None:
        return set()
    return set(
        PlaceOverlap.objects.filter(place_id=body_id).values_list("assembly_seat_id", flat=True)
    )


def assembly_seats_of(place: PlaceCurrent) -> list[PlaceCurrent]:
    """The Assembly segments a ward or local body lies in, by seat number."""
    seat_ids = assembly_seat_ids_of(place)
    if not seat_ids:
        return []
    return list(PlaceCurrent.objects.filter(entity_id__in=seat_ids).order_by("eci_number"))


def lok_sabha_seat_of(place: PlaceCurrent) -> PlaceCurrent | None:
    """The Lok Sabha seat of a place (a seat is its own)."""
    if place.seat_type_code == "pc":
        return place
    if place.parent_pc_id:
        return PlaceCurrent.objects.filter(entity_id=place.parent_pc_id).first()
    seats = assembly_seats_of(place)
    pc_ids = [s.parent_pc_id for s in seats if s.parent_pc_id]
    if not pc_ids:
        return None
    return (
        PlaceCurrent.objects.filter(entity_id__in=pc_ids, seat_type_code="pc")
        .order_by("eci_number")
        .first()
    )


def ancestor_ids(place: PlaceCurrent) -> set[UUID]:
    """The place itself and every place that contains or overlaps it."""
    ids = {place.entity_id}
    if place.place_type_code == "ward" and place.local_body_id:
        ids.add(place.local_body_id)
    seat_ids = assembly_seat_ids_of(place)
    ids |= seat_ids
    for pc_id in PlaceCurrent.objects.filter(
        entity_id__in=seat_ids | {place.entity_id}, parent_pc_id__isnull=False
    ).values_list("parent_pc_id", flat=True):
        ids.add(pc_id)
    return ids


def descendant_ids(scope: PlaceCurrent) -> set[UUID]:
    """The place itself and every place inside or overlapping it (wards, bodies, seats)."""
    ids = {scope.entity_id}
    seat_ids: set[UUID] = set()
    body_ids: set[UUID] = set()
    if scope.seat_type_code == "pc":
        seat_ids = set(
            PlaceCurrent.objects.filter(parent_pc_id=scope.entity_id).values_list(
                "entity_id", flat=True
            )
        )
        ids |= seat_ids
    elif scope.seat_type_code == "ac":
        seat_ids = {scope.entity_id}
    types: dict[UUID, str] = {}
    if seat_ids:
        mapped_ids = PlaceOverlap.objects.filter(assembly_seat_id__in=seat_ids).values_list(
            "place_id", flat=True
        )
        types = {
            entity_id: code or ""
            for entity_id, code in PlaceCurrent.objects.filter(
                entity_id__in=list(mapped_ids)
            ).values_list("entity_id", "place_type_code")
        }
        body_ids = {i for i, t in types.items() if t == "local_body"}
    if scope.place_type_code == "local_body":
        body_ids = {scope.entity_id}
    ids |= body_ids
    if body_ids:
        ward_rows = PlaceCurrent.objects.filter(local_body_id__in=body_ids, place_type_code="ward")
        wards = set(ward_rows.values_list("entity_id", flat=True))
        if seat_ids:
            # Wards with mappings of their own belong only to the segments they name.
            has_own = set(
                PlaceOverlap.objects.filter(place_id__in=wards).values_list("place_id", flat=True)
            )
            wards -= has_own
        ids |= wards
    # Wards mapped to these segments directly (their body may be split between segments).
    ids |= {i for i, t in types.items() if t == "ward"}
    return ids


def descendant_ids_of_all(public_ids: Iterable[str]) -> set[UUID]:
    """The union of descendant_ids over several places (a filter on any of them). An unknown
    place ID is a 404, as for one place. A shared ward is counted once (it is a set)."""
    ids: set[UUID] = set()
    for public_id in public_ids:
        ids |= descendant_ids(get_place(public_id))
    return ids


def scope_counts(scope: PlaceCurrent) -> dict[str, Any]:
    """Local bodies and wards inside a place, for headers and stat cards."""
    ids = descendant_ids(scope)
    bodies = list(
        PlaceCurrent.objects.filter(
            entity_id__in=ids - {scope.entity_id}, place_type_code="local_body"
        )
        .order_by()
        .values_list("local_body_type_code", flat=True)
    )
    by_type: dict[str, int] = {}
    for code in bodies:
        if code:
            by_type[code] = by_type.get(code, 0) + 1
    wards = PlaceCurrent.objects.filter(entity_id__in=ids, place_type_code="ward").count()
    return {
        "local_body_count": len(bodies),
        "ward_count": wards,
        "local_body_counts": by_type,
        "place_ids": ids,
    }
