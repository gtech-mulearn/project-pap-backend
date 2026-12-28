"""How places relate to each other (read with the ORM; replaces the old place_* views).

Seats and local bodies overlap, they do not nest. The browse path is:

    Lok Sabha seat -> Assembly seats -> local bodies (through place_overlap) -> wards

so a local body in two Assembly segments has two Assembly ancestors, and a ward belongs to
its local body, that body's segments and their Lok Sabha seat.

A district holds local bodies through local_body_district (local bodies hang under the
state; the district is a dated relation). A district's scope is its bodies, their wards,
the Assembly seats those bodies lie in, and every seat whose recorded districts name it.
"""

from __future__ import annotations

from collections.abc import Iterable
from typing import Any
from uuid import UUID

from django.db.models import QuerySet

from pap.api.common.facts import live, out_of_span_ids
from pap.db.models import CoverageEntry, LocalBodyDistrict, PlaceCurrent, PlaceOverlap
from pap.shared.constants import PLACE_DISTRICT, PLACE_LOCAL_BODY, PLACE_WARD
from pap.util.response import not_found


def overlaps() -> QuerySet[PlaceOverlap]:
    """Live segment mappings (a withdrawn one is no longer used, pap/staff)."""
    return live(PlaceOverlap.objects.all())


def body_districts() -> QuerySet[LocalBodyDistrict]:
    """District links that hold today: live, started and not ended."""
    rows = live(LocalBodyDistrict.objects.all())
    return rows.exclude(id__in=out_of_span_ids(rows.values_list("id", flat=True)))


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
    if place.place_type_code == PLACE_LOCAL_BODY:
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
            overlaps().filter(place_id=place.entity_id).values_list("assembly_seat_id", flat=True)
        )
        if own:
            return own
    body_id = body_id_of(place)
    if body_id is None:
        return set()
    return set(overlaps().filter(place_id=body_id).values_list("assembly_seat_id", flat=True))


def assembly_seats_of(place: PlaceCurrent) -> list[PlaceCurrent]:
    """The Assembly segments of a Lok Sabha seat, or those a ward or local body lies in, by
    seat number."""
    if place.seat_type_code == "pc":
        return list(
            PlaceCurrent.objects.filter(parent_pc_id=place.entity_id).order_by("eci_number")
        )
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


def district_body_ids(district_id: UUID) -> set[UUID]:
    """The local bodies of a district."""
    return set(
        body_districts().filter(district_id=district_id).values_list("local_body_id", flat=True)
    )


def districts_of(place: PlaceCurrent) -> list[PlaceCurrent]:
    """Every district a place lies in: a seat's recorded districts (a seat may span
    several), or the district of a local body or ward. By name."""
    if place.place_type_code == PLACE_DISTRICT:
        return []
    if place.seat_type_code in ("ac", "pc"):
        ids = list(place.district_ids or [])
        rows = PlaceCurrent.objects.filter(entity_id__in=ids, place_type_code=PLACE_DISTRICT)
        return sorted(rows, key=lambda d: str((d.name or {}).get("en") or d.public_id))
    one = district_of(place)
    return [one] if one else []


def district_of(place: PlaceCurrent) -> PlaceCurrent | None:
    """The district of a local body or ward, or of a seat that lies in one district only
    (None when no district is linked yet, or a seat spans several)."""
    if place.seat_type_code in ("ac", "pc"):
        found = districts_of(place)
        return found[0] if len(found) == 1 else None
    body_id = body_id_of(place)
    if body_id is None:
        return None
    district_ids = body_districts().filter(local_body_id=body_id).values("district_id")
    return PlaceCurrent.objects.filter(entity_id__in=district_ids).order_by("public_id").first()


def district_seat_ids(district_id: UUID) -> set[UUID]:
    """The Lok Sabha and Assembly seats recorded as lying (wholly or partly) in a district."""
    return set(
        PlaceCurrent.objects.filter(
            seat_type_code__in=("ac", "pc"), district_ids__contains=[district_id]
        ).values_list("entity_id", flat=True)
    )


def _district_descendants(scope: PlaceCurrent) -> set[UUID]:
    bodies = district_body_ids(scope.entity_id)
    seats = set(overlaps().filter(place_id__in=bodies).values_list("assembly_seat_id", flat=True))
    seats |= district_seat_ids(scope.entity_id)
    wards = set(
        PlaceCurrent.objects.filter(local_body_id__in=bodies, place_type_code="ward").values_list(
            "entity_id", flat=True
        )
    )
    return {scope.entity_id} | bodies | seats | wards


def descendant_ids(scope: PlaceCurrent) -> set[UUID]:
    """The place itself and every place inside or overlapping it (wards, bodies, seats)."""
    if scope.place_type_code == PLACE_DISTRICT:
        return _district_descendants(scope)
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
        mapped_ids = (
            overlaps().filter(assembly_seat_id__in=seat_ids).values_list("place_id", flat=True)
        )
        types = {
            entity_id: code or ""
            for entity_id, code in PlaceCurrent.objects.filter(
                entity_id__in=list(mapped_ids)
            ).values_list("entity_id", "place_type_code")
        }
        body_ids = {i for i, t in types.items() if t == PLACE_LOCAL_BODY}
    if scope.place_type_code == PLACE_LOCAL_BODY:
        body_ids = {scope.entity_id}
    ids |= body_ids
    if body_ids:
        ward_rows = PlaceCurrent.objects.filter(local_body_id__in=body_ids, place_type_code="ward")
        wards = set(ward_rows.values_list("entity_id", flat=True))
        if seat_ids:
            # Wards with mappings of their own belong only to the segments they name.
            has_own = set(overlaps().filter(place_id__in=wards).values_list("place_id", flat=True))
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
            entity_id__in=ids - {scope.entity_id}, place_type_code=PLACE_LOCAL_BODY
        )
        .order_by()
        .values_list("local_body_type_code", flat=True)
    )
    by_type: dict[str, int] = {}
    for code in bodies:
        if code:
            by_type[code] = by_type.get(code, 0) + 1
    wards = PlaceCurrent.objects.filter(entity_id__in=ids, place_type_code="ward").count()
    seats = PlaceCurrent.objects.filter(
        entity_id__in=ids - {scope.entity_id}, seat_type_code="ac"
    ).count()
    return {
        "assembly_seat_count": seats,
        "local_body_count": len(bodies),
        "ward_count": wards,
        "local_body_counts": by_type,
        "place_ids": ids,
    }


def card_counts(places: Iterable[PlaceCurrent]) -> dict[UUID, tuple[int, int]]:
    """(local bodies, wards) of each place, as scope_counts() gives them, for a page of list
    cards. The number of queries does not depend on how many places there are."""
    rows = list(places)
    # A ward counts itself, as in scope_counts().
    out = {p.entity_id: (0, int(p.place_type_code == PLACE_WARD)) for p in rows}
    bodies_of: dict[UUID, set[UUID]] = {
        p.entity_id: {p.entity_id} for p in rows if p.place_type_code == PLACE_LOCAL_BODY
    }
    districts = {p.entity_id for p in rows if p.place_type_code == PLACE_DISTRICT}
    if districts:
        for district_id, body_id in (
            body_districts()
            .filter(district_id__in=districts)
            .values_list("district_id", "local_body_id")
        ):
            bodies_of.setdefault(district_id, set()).add(body_id)
    # The Assembly seats of each seat: itself, or those of a Lok Sabha seat.
    seats_of: dict[UUID, set[UUID]] = {p.entity_id: {p.entity_id} for p in rows if _is(p, "ac")}
    pcs = {p.entity_id for p in rows if _is(p, "pc")}
    if pcs:
        for seat_id, pc_id in PlaceCurrent.objects.filter(parent_pc_id__in=pcs).values_list(
            "entity_id", "parent_pc_id"
        ):
            seats_of.setdefault(pc_id, set()).add(seat_id)
    mapped: dict[UUID, set[UUID]] = {}
    if seats_of:
        wanted = set().union(*seats_of.values())
        for seat_id, place_id in (
            overlaps()
            .filter(assembly_seat_id__in=wanted)
            .values_list("assembly_seat_id", "place_id")
        ):
            mapped.setdefault(seat_id, set()).add(place_id)
    types = dict(
        PlaceCurrent.objects.filter(
            entity_id__in=set().union(*mapped.values(), *bodies_of.values())
        ).values_list("entity_id", "place_type_code")
    )
    for scope_id, seat_ids in seats_of.items():
        inside = set().union(*(mapped.get(s, set()) for s in seat_ids))
        bodies_of[scope_id] = {i for i in inside if types.get(i) == PLACE_LOCAL_BODY}
    wards_of: dict[UUID, set[UUID]] = {}
    for ward_id, body_id in PlaceCurrent.objects.filter(
        local_body_id__in=set().union(*bodies_of.values()), place_type_code=PLACE_WARD
    ).values_list("entity_id", "local_body_id"):
        wards_of.setdefault(body_id, set()).add(ward_id)
    # Wards with mappings of their own belong only to the segments they name.
    has_own = (
        set(
            overlaps()
            .filter(
                place_id__in=PlaceCurrent.objects.filter(place_type_code=PLACE_WARD).values(
                    "entity_id"
                )
            )
            .values_list("place_id", flat=True)
        )
        if seats_of
        else set()
    )
    for scope_id, body_ids in bodies_of.items():
        wards = set().union(*(wards_of.get(b, set()) for b in body_ids))
        if scope_id in seats_of:
            named = set().union(*(mapped.get(s, set()) for s in seats_of[scope_id]))
            wards = (wards - has_own) | {i for i in named if types.get(i) == PLACE_WARD}
        inner = {b for b in body_ids if types.get(b) == PLACE_LOCAL_BODY} - {scope_id}
        out[scope_id] = (len(inner), len(wards))
    return out


def _is(place: PlaceCurrent, seat_type: str) -> bool:
    return place.seat_type_code == seat_type


def coverage_register(place: PlaceCurrent) -> list[dict[str, Any]]:
    """What is recorded about each dataset for this place ("Requested by RTI", "Not added
    yet" ...), from the coverage register. An entry for the place itself wins; otherwise the
    latest-checked entry of a place that contains it. Datasets in alphabetical order."""
    ids = ancestor_ids(place)
    if place.place_type_code == PLACE_DISTRICT:
        ids = {place.entity_id}
    rows = list(CoverageEntry.objects.filter(place_id__in=ids))
    names = dict(
        PlaceCurrent.objects.filter(entity_id__in={r.place_id for r in rows}).values_list(
            "entity_id", "public_id"
        )
    )
    best: dict[str, CoverageEntry] = {}
    for row in rows:
        held = best.get(row.dataset_code)
        if held is None or _rank(row, place) > _rank(held, place):
            best[row.dataset_code] = row
    return [
        {
            "dataset": code,
            "state": row.coverage_state_code,
            "last_checked_at": row.last_checked_at,
            "recorded_for": names.get(row.place_id),
            "period": _period(row.coverage_key),
        }
        for code, row in sorted(best.items())
    ]


def _period(key: str) -> str:
    """A coverage row's period (pap/staff/coverage.py): "current", a year or a term. Rows the
    collection sheet wrote before periods existed are current."""
    return "current" if key in ("current", "collection") else key


def _rank(row: CoverageEntry, place: PlaceCurrent) -> tuple[bool, bool, Any]:
    """The place's own row first, then the current period, then the latest checked."""
    return (
        row.place_id == place.entity_id,
        _period(row.coverage_key) == "current",
        row.last_checked_at,
    )
