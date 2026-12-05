"""Party seat counts, calculated when asked from the current office holders."""

from __future__ import annotations

from collections import Counter
from uuid import UUID

from django.db.models import F, QuerySet
from django.db.models.fields.json import KeyTextTransform

from pap.api.common.filters import PeopleFilters, filter_terms
from pap.api.people.helpers import roles_of
from pap.api.people.holdings import (
    Holding,
    current_holding_rows,
    holding_rows,
    holdings,
    level_rank,
    representation_by_party,
)
from pap.api.places.helpers import descendant_ids, get_place
from pap.db.models import PartyCurrent, PlaceCurrent
from pap.util.response import not_found

PARTY_HOLDER_LEVELS = ("mp", "mla", "local_body_head")


def get_party(public_id: str) -> PartyCurrent:
    party = PartyCurrent.objects.filter(public_id=public_id).first()
    if party is None:
        raise not_found("party")
    return party


def party_rows() -> QuerySet[PartyCurrent]:
    """Parties in alphabetical order of their short name."""
    return PartyCurrent.objects.order_by(KeyTextTransform("en", "short_name"), "public_id")


def lok_sabha_seats() -> list[PlaceCurrent]:
    return list(PlaceCurrent.objects.filter(seat_type_code="pc").order_by("eci_number"))


def seat_counts(scope: PlaceCurrent | None) -> dict[str | None, dict[str, int]]:
    """Seats per party public ID (None = independent) and level inside one place; without a
    place, summed over every Lok Sabha seat. A seat is counted once per office term."""
    scopes = [scope] if scope else lok_sabha_seats()
    party_of = {p.entity_id: p.public_id for p in PartyCurrent.objects.all()}
    by_party: dict[str | None, dict[str, int]] = {}
    for item in scopes:
        counts: Counter[tuple[str, UUID | None]] = representation_by_party(descendant_ids(item))
        for (level, party_id), seats in counts.items():
            levels = by_party.setdefault(party_of.get(party_id) if party_id else None, {})
            levels[level] = levels.get(level, 0) + seats
    return by_party


def seats_in_lok_sabha_seats(party: PartyCurrent) -> dict[str, int]:
    """{level: seats} of one party; a later seat overwrites an earlier one, as before."""
    out: dict[str, int] = {}
    for seat in lok_sabha_seats():
        for (level, party_id), seats in representation_by_party(descendant_ids(seat)).items():
            if party_id == party.entity_id:
                out[level] = seats
    return out


def current_holders(party: PartyCurrent, filters: PeopleFilters | None = None) -> list[Holding]:
    """Current MPs, MLAs and local body heads of a party: level order, then name.

    With a year or tenure in `filters`, everyone of the party who held office then."""
    f = filters or PeopleFilters()
    base = holding_rows() if f.wants_history else current_holding_rows()
    rows = (
        filter_terms(base, f)
        .filter(
            party__party_current__public_id=party.public_id,
            post__post__role_code__in=roles_of(PARTY_HOLDER_LEVELS),
        )
        .order_by(
            level_rank(),
            KeyTextTransform("en", "person__person_current__name"),
            F("legislature_term__legislature_term__term_key").desc(nulls_last=True),
            F("entity_id"),
        )
    )
    if f.place:
        place_ids = descendant_ids(get_place(f.place))
        rows = rows.filter(place_id__in=place_ids)
    return holdings(rows)
