"""The part of a split place that belongs to a scope, so seat totals never double count.

A local body (or ward) can lie in two Assembly seats. Its overlaps record the electors in
each part (`electors_in_part`), and a seat's share is its part of those electors. Wards with
mappings of their own use them; other wards follow their local body, as descendant_ids does.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable
from fractions import Fraction
from uuid import UUID

from pap.api.common.facts import published_facts
from pap.api.elections.helpers import as_int
from pap.api.places.helpers import overlaps
from pap.db.models import PlaceCurrent

WHOLE = Fraction(1)


def split_shares(place_ids: Iterable[UUID]) -> dict[UUID, Fraction | None]:
    """{place: its share in the scope} for the places only partly inside the scope's seats.

    `place_ids` is a scope as descendant_ids() gives it: seats, bodies and wards. A place that
    is not a key lies wholly in the scope. None means split, with the share not on record: the
    electors of at least one part are missing.
    """
    ids = set(place_ids)
    body_of = dict(
        PlaceCurrent.objects.filter(entity_id__in=ids, place_type_code="ward").values_list(
            "entity_id", "local_body_id"
        )
    )
    # {place: {seat: overlap ids}}
    parts: dict[UUID, dict[UUID, list[UUID]]] = defaultdict(lambda: defaultdict(list))
    mapped = ids | {body for body in body_of.values() if body}
    for overlap_id, place_id, seat_id in (
        overlaps().filter(place_id__in=mapped).values_list("id_id", "place_id", "assembly_seat_id")
    ):
        parts[place_id][seat_id].append(overlap_id)
    split = {
        place_id: seats
        for place_id, seats in parts.items()
        if any(s in ids for s in seats) and any(s not in ids for s in seats)
    }
    if not split:
        return {}
    facts = published_facts(
        o for seats in split.values() for found in seats.values() for o in found
    )
    by_mapping: dict[UUID, Fraction | None] = {}
    for place_id, seats in split.items():
        electors: dict[UUID, int | None] = {}
        for seat_id, found in seats.items():
            stated = [as_int(facts[o].facts.get("electors_in_part")) for o in found if o in facts]
            electors[seat_id] = max((n for n in stated if n is not None), default=None)
        known = {seat: n for seat, n in electors.items() if n is not None}
        total = sum(known.values())
        by_mapping[place_id] = (
            Fraction(sum(n for seat, n in known.items() if seat in ids), total)
            if len(known) == len(electors) and total > 0
            else None
        )
    out: dict[UUID, Fraction | None] = {}
    for place_id in ids:
        body_id = body_of.get(place_id)
        source = place_id if place_id in parts or body_id is None else body_id
        if source in by_mapping:
            out[place_id] = by_mapping[source]
    return out


def work_share(
    work_places: Iterable[UUID],
    scope: set[UUID] | None,
    shares: dict[UUID, Fraction | None],
) -> Fraction | None:
    """The share of a work's money that belongs to the scope: all of it when one of its places
    lies wholly inside, None when it cannot be worked out."""
    if scope is None:
        return WHOLE
    found = [shares.get(p, WHOLE) for p in work_places if p in scope]
    if not found or WHOLE in found:
        return WHOLE
    known = [share for share in found if share is not None]
    return max(known) if len(known) == len(found) else None
