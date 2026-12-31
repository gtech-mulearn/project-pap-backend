"""Who holds which post (read with the ORM; replaces the old office_holding view).

An office term links a person to a post (for example 'MLA of Kalamassery') for one term. The
post's *current* term is its latest documented one that has begun: the highest term_key, then
the latest start date, and only if that term has not ended (an end date still to come, such as
the last day of a House, does not end it today).
"""

from __future__ import annotations

from collections import Counter, defaultdict
from collections.abc import Iterable
from typing import Any
from uuid import UUID

from django.db.models import (
    BooleanField,
    Case,
    ExpressionWrapper,
    F,
    IntegerField,
    Q,
    QuerySet,
    Value,
    When,
    Window,
)
from django.db.models.functions import Rank
from django.utils import timezone

from pap.api.common.constants import LEVEL_BY_ROLE, STRIP_LEVEL_RANK, STRIP_LEVELS, level_of
from pap.api.common.refs import BODY_OF_PLACE, mark_shared_slugs
from pap.db.models import OfficeTermCurrent, PartyCurrent, PersonCurrent, PlaceCurrent
from pap.shared.constants import INDEPENDENT

COMMITTEE_ROLE = "standing_committee_"

# How a seat with no party to show is counted. "Independent" is a statement about a person, so
# it needs a source: the party claim says "independent". Anything else (no claim, a claim that
# may not be shown, a party with no published row) is "party not on record".
NOT_ON_RECORD = "party_not_on_record"
DECLARED_INDEPENDENT = Q(party_id__isnull=True, fact_refs__party__claim__isnull=False)
type PartyKey = UUID | str  # a party's entity ID, INDEPENDENT or NOT_ON_RECORD


def no_party(independent: bool) -> dict[str, Any]:
    """The party value of someone with no party to show: declared independent, or not on record."""
    return {"id": None, "independent": independent}


class Holding:
    """One office term with the post, person, party and place it links."""

    def __init__(self, row: OfficeTermCurrent) -> None:
        self.row = row
        self.public_id: str = row.public_id
        self.fact_refs: dict[str, Any] = row.fact_refs or {}
        self.role_code: str = row.post.post.role_code
        # The committee code of a standing committee post ("works"); None for other posts.
        self.committee: str | None = (
            row.post.post.post_key or None if self.role_code.startswith(COMMITTEE_ROLE) else None
        )
        self.level_code: str = level_of(self.role_code)
        self.place: PlaceCurrent = row.place.place_current
        self.person: PersonCurrent = row.person.person_current
        self.party: PartyCurrent | None = (
            row.party.party_current
            if row.party_id and hasattr(row.party, "party_current")
            else None
        )
        self.is_independent: bool = row.party_id is None and bool(
            (self.fact_refs.get("party") or {}).get("claim")
        )
        lt = row.legislature_term
        self.term_key: str | None = lt.legislature_term.term_key if lt is not None else None
        self.legislature_term_id: UUID | None = row.legislature_term_id
        self.start_on = row.start_on
        self.end_on = row.end_on
        self.portfolio = row.portfolio
        self.is_current: bool = bool(getattr(row, "is_current", False))


def _current_ids() -> QuerySet[OfficeTermCurrent, dict[str, Any]]:
    """Office terms ranked first within their post (latest term_key, then start date), among
    those that have begun: a successor announced for next month does not hold the post yet."""
    begun = Q(start_on__isnull=True) | Q(start_on__lte=timezone.localdate())
    return (
        OfficeTermCurrent.objects.filter(begun)
        .annotate(
            term_key_for_rank=F("legislature_term__legislature_term__term_key"),
            term_rank=Window(
                Rank(),
                partition_by=[F("post_id")],
                order_by=[
                    F("term_key_for_rank").desc(nulls_last=True),
                    F("start_on").desc(nulls_last=True),
                ],
            ),
        )
        .filter(term_rank=1)
        .values("entity_id")
    )


def _not_ended() -> Q:
    return Q(end_on__isnull=True) | Q(end_on__gt=timezone.localdate())


def _loaded_rows() -> QuerySet[OfficeTermCurrent]:
    """Every office term with its related rows loaded."""
    return OfficeTermCurrent.objects.filter(
        post__post__isnull=False,
        place__place_current__isnull=False,
        person__person_current__isnull=False,
    ).select_related(
        "post__post",
        f"place__place_current__{BODY_OF_PLACE}",
        "person__person_current",
        "party__party_current",
        "legislature_term__legislature_term",
    )


def holding_rows() -> QuerySet[OfficeTermCurrent]:
    """Every office term, past ones too; `is_current` is annotated."""
    return _loaded_rows().annotate(
        is_current=ExpressionWrapper(
            Q(entity_id__in=_current_ids()) & _not_ended(), output_field=BooleanField()
        )
    )


def current_holding_rows() -> QuerySet[OfficeTermCurrent]:
    """The office terms held today. The current terms are worked out once, in the filter; every
    row left is current, so `is_current` is simply true."""
    return (
        _loaded_rows()
        .filter(_not_ended(), entity_id__in=_current_ids())
        .annotate(is_current=Value(True, output_field=BooleanField()))
    )


def level_rank() -> Case:
    """SQL ordering of the levels shown in the directory: MP, MLA, head, ward member."""
    return Case(
        *[
            When(post__post__role_code=role, then=Value(STRIP_LEVEL_RANK[level]))
            for role, level in LEVEL_BY_ROLE.items()
            if level in STRIP_LEVEL_RANK
        ],
        default=Value(9),
        output_field=IntegerField(),
    )


def holdings(rows: Iterable[OfficeTermCurrent]) -> list[Holding]:
    found = [Holding(row) for row in rows]
    mark_shared_slugs(holding.person for holding in found)
    return found


def seats_by_party(
    scope_place_ids: Iterable[UUID], terms: QuerySet[OfficeTermCurrent], unit: str = "entity_id"
) -> dict[tuple[str, PartyKey], set[UUID]]:
    """The seats of these office terms per (level, party) among the given places. `unit` says
    what a seat is: the office term, or "post_id" when several terms of one post may be there.
    Declared independents and members whose party is not on record have a key of their own."""
    rows = (
        terms.filter(place_id__in=list(scope_place_ids))
        .annotate(
            declared=Case(
                When(DECLARED_INDEPENDENT, then=Value(True)),
                default=Value(False),
                output_field=BooleanField(),
            )
        )
        .values_list("post__post__role_code", "party__party_current__entity_id", "declared", unit)
    )
    seats: dict[tuple[str, PartyKey], set[UUID]] = defaultdict(set)
    for role, party_id, declared, seat in rows:
        level = level_of(role)
        if level in STRIP_LEVELS:
            seats[(level, party_id or (INDEPENDENT if declared else NOT_ON_RECORD))].add(seat)
    return dict(seats)


def representation_by_party(scope_place_ids: Iterable[UUID]) -> Counter[tuple[str, PartyKey]]:
    """Current seats per (level, party) among the given places; one count per office term."""
    held = seats_by_party(scope_place_ids, current_holding_rows())
    return Counter({key: len(seats) for key, seats in held.items()})
