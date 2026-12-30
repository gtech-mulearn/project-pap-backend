"""Wards that seem to lie in more than two Assembly seats (issue #99 of the website).

A ward lies in one seat, or in two when a seat boundary cuts it. More than two means that the
seat of the ward was never recorded: a ward without a mapping of its own takes every seat of its
local body, so its page lists the MLAs of the whole city."""

from __future__ import annotations

from collections import defaultdict
from uuid import UUID

MOST_SEATS = 2


def wards_with_many_seats(state: str) -> list[tuple[str, int]]:
    """(ward, number of seats) for each ward in more than two seats, in ID order."""
    # The API's code is imported when needed, as pap/ingest/curated.py does with the staff app.
    from pap.api.places.helpers import overlaps
    from pap.db.models import PlaceCurrent

    seats: dict[UUID, set[UUID]] = defaultdict(set)
    for place, seat in overlaps().values_list("place_id", "assembly_seat_id"):
        seats[place].add(seat)
    wards = PlaceCurrent.objects.filter(state_code=state, place_type_code="ward")
    found = []
    for ward, body, public_id in wards.values_list("entity_id", "local_body_id", "public_id"):
        own = seats.get(ward) or (seats.get(body) if body else None)
        count = len(own or ())
        if count > MOST_SEATS:
            found.append((public_id, count))
    return sorted(found)
