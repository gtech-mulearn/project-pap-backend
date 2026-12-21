"""Party seat counts, calculated when asked from the current office holders."""

from __future__ import annotations

from collections import Counter
from uuid import UUID

from django.db.models import F, QuerySet
from django.db.models.fields.json import KeyTextTransform

from pap.api.common.filters import PeopleFilters, filter_terms
from pap.api.common.fronts import Membership, members_of, memberships
from pap.api.manifestos.helpers import ManifestoRow, manifesto_queryset, manifesto_rows
from pap.api.parties.constants import PARTY_HOLDER_LEVELS
from pap.api.people.helpers import roles_of
from pap.api.people.holdings import (
    Holding,
    current_holding_rows,
    holding_rows,
    holdings,
    level_rank,
    representation_by_party,
)
from pap.api.places.helpers import descendant_ids, descendant_ids_of_all
from pap.db.models import PartyCurrent, PlaceCurrent
from pap.util.response import not_found

FRONT_PREFIX = "pap-front:"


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


def kind_of(party: PartyCurrent) -> str:
    """'front' for an alliance, else 'party' (both live in party_current)."""
    return "front" if party.public_id.startswith(FRONT_PREFIX) else "party"


def counted_party_ids(party: PartyCurrent) -> set[UUID]:
    """The parties whose seats and holders a page counts: the party itself, or for a front
    the parties in it today (pap/api/common/fronts.py)."""
    if kind_of(party) == "front":
        return members_of(party.entity_id)
    return {party.entity_id}


def seats_in_lok_sabha_seats(party: PartyCurrent) -> dict[str, int]:
    """{level: seats} of one party (for a front, of its parties today), summed over every
    Lok Sabha seat, as the party list counts them."""
    ids = counted_party_ids(party)
    out: dict[str, int] = {}
    for seat in lok_sabha_seats():
        for (level, party_id), seats in representation_by_party(descendant_ids(seat)).items():
            if party_id in ids:
                out[level] = out.get(level, 0) + seats
    return out


def front_links(party: PartyCurrent) -> list[Membership]:
    """For a party: the fronts it was or is in. For a front: its parties. Oldest first."""
    if kind_of(party) == "front":
        return memberships(front_ids=[party.entity_id])
    return memberships(party_ids=[party.entity_id])


def issued_manifestos(party: PartyCurrent) -> list[ManifestoRow]:
    """The published manifestos the party or front issued, newest election first."""
    rows = manifesto_rows(list(manifesto_queryset().filter(issuer_id=party.entity_id)))
    rows.sort(key=lambda r: -(r.election.election_year or 0) if r.election else 0)
    return rows


def current_holders(party: PartyCurrent, filters: PeopleFilters | None = None) -> list[Holding]:
    """Current MPs, MLAs and local body heads of a party (for a front, of the parties in it
    today): level order, then name.

    With a year or tenure in `filters`, everyone of the party who held office then."""
    f = filters or PeopleFilters()
    base = holding_rows() if f.wants_history else current_holding_rows()
    rows = (
        filter_terms(base, f)
        .filter(
            party_id__in=counted_party_ids(party),
            post__post__role_code__in=roles_of(PARTY_HOLDER_LEVELS),
        )
        .order_by(
            level_rank(),
            KeyTextTransform("en", "person__person_current__name"),
            F("legislature_term__legislature_term__term_key").desc(nulls_last=True),
            F("entity_id"),
        )
    )
    if f.places:
        rows = rows.filter(place_id__in=descendant_ids_of_all(f.places))
    return holdings(rows)
