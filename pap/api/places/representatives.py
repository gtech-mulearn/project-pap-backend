"""Who currently represents a place, at every level (the 'Who represents you' strip)."""

from __future__ import annotations

from collections.abc import Iterable

from pap.api.common.constants import LEVEL_ORDER
from pap.api.people.holdings import Holding, current_holding_rows, holdings
from pap.api.people.serializers import place_number
from pap.api.places.helpers import ancestor_ids
from pap.db.models import PlaceCurrent


def representatives_of(place: PlaceCurrent, levels: Iterable[str] | None) -> list[Holding]:
    """Current holders of every post on the place or on a place it sits in.

    A ward of a body split across Assembly segments lists every MLA of those segments.
    `levels` limits the result (None means every level). Order: level, seat number, name.
    """
    rows = current_holding_rows().filter(place_id__in=ancestor_ids(place))
    wanted = set(levels) if levels is not None else None
    found = [h for h in holdings(rows) if wanted is None or h.level_code in wanted]
    found.sort(
        key=lambda h: (
            LEVEL_ORDER.index(h.level_code),
            place_number(h.place) or 0,
            (h.person.name or {}).get("en", ""),
        )
    )
    return found
