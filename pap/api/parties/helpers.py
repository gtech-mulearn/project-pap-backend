"""Party seat counts, calculated when asked from the current office holders."""

from __future__ import annotations

from collections import defaultdict
from uuid import UUID

from django.db.models import F, QuerySet
from django.db.models.fields.json import KeyTextTransform
from django.utils import timezone

from pap.api.common.filters import PeopleFilters, filter_terms
from pap.api.common.fronts import Membership, members_of, memberships
from pap.api.manifestos.helpers import ManifestoRow, manifesto_queryset, manifesto_rows
from pap.api.parties.constants import PARTY_HOLDER_LEVELS
from pap.api.people.helpers import roles_of
from pap.api.people.holdings import (
    Holding,
    PartyKey,
    current_holding_rows,
    holding_rows,
    holdings,
    level_rank,
    representation_by_party,
    seats_by_party,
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


def inside_lok_sabha_seats() -> set[UUID]:
    """Every place in any Lok Sabha seat, once: a local body that lies in two of them must
    not be counted twice."""
    return descendant_ids_of_all(seat.public_id for seat in lok_sabha_seats())


def seat_counts(
    scope: PlaceCurrent | None, filters: PeopleFilters | None = None
) -> dict[PartyKey, dict[str, int]]:
    """Seats per party or front (entity ID) and level inside one place; without a place,
    inside all Lok Sabha seats together. INDEPENDENT and NOT_ON_RECORD hold the seats with no
    party to show.

    Today's seats are counted once per office term, and a front counts the parties in it today,
    as its own page does. With a year or tenure in `filters`, a party has every seat it held at
    any point then, each once however many terms the period touches; a front has the seats of
    the parties that were in it at any point then. A seat that changed hands counts for both.
    """
    f = filters or PeopleFilters()
    places = descendant_ids(scope) if scope else inside_lok_sabha_seats()
    terms = filter_terms(holding_rows() if f.wants_history else current_holding_rows(), f)
    unit = "post_id" if f.wants_history else "entity_id"
    held: dict[PartyKey, dict[str, set[UUID]]] = defaultdict(lambda: defaultdict(set))
    for (level, key), seats in seats_by_party(places, terms, unit).items():
        held[key][level] |= seats
    today = timezone.localdate()
    members: dict[UUID, set[UUID]] = {}
    for m in memberships():
        if m.holds_in(f.period) if f.period else m.holds_on(today):
            members.setdefault(m.front_id, set()).add(m.party_id)
    for front_id, parties in members.items():
        for levels in [held[p] for p in parties if p in held]:
            for level, seats in levels.items():
                held[front_id][level] |= seats
    return {key: {lv: len(seats) for lv, seats in levels.items()} for key, levels in held.items()}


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
    """{level: seats} of one party (for a front, of its parties today), inside all Lok
    Sabha seats together, as the party list counts them."""
    ids = counted_party_ids(party)
    out: dict[str, int] = {}
    for (level, party_id), seats in representation_by_party(inside_lok_sabha_seats()).items():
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
