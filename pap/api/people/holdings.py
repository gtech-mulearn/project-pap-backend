"""Who holds which post (read with the ORM; replaces the old office_holding view).

An office term links a person to a post (for example 'MLA of Kalamassery') for one term. The
post's *current* term is its latest documented one: the highest term_key, then the latest
start date, and only if that term has not ended.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Iterable
from typing import Any
from uuid import UUID

from django.db.models import (
    BooleanField,
    Case,
    Count,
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

from pap.api.common.constants import LEVEL_BY_ROLE, STRIP_LEVEL_RANK, STRIP_LEVELS, level_of
from pap.db.models import OfficeTermCurrent, PartyCurrent, PersonCurrent, PlaceCurrent

COMMITTEE_ROLE = "standing_committee_"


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
        lt = row.legislature_term
        self.term_key: str | None = lt.legislature_term.term_key if lt is not None else None
        self.legislature_term_id: UUID | None = row.legislature_term_id
        self.start_on = row.start_on
        self.end_on = row.end_on
        self.portfolio = row.portfolio
        self.is_current: bool = bool(getattr(row, "is_current", False))


def _current_ids() -> QuerySet[OfficeTermCurrent, dict[str, Any]]:
    """Office terms ranked first within their post (latest term_key, then start date)."""
    return (
        OfficeTermCurrent.objects.annotate(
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


def holding_rows() -> QuerySet[OfficeTermCurrent]:
    """Every office term with its related rows loaded; `is_current` is annotated."""
    return (
        OfficeTermCurrent.objects.filter(
            post__post__isnull=False,
            place__place_current__isnull=False,
            person__person_current__isnull=False,
        )
        .select_related(
            "post__post",
            "place__place_current",
            "person__person_current",
            "party__party_current",
            "legislature_term__legislature_term",
        )
        .annotate(
            is_current=ExpressionWrapper(
                Q(entity_id__in=_current_ids()) & Q(end_on__isnull=True),
                output_field=BooleanField(),
            )
        )
    )


def current_holding_rows() -> QuerySet[OfficeTermCurrent]:
    return holding_rows().filter(is_current=True)  # type: ignore[misc]  # annotated in holding_rows()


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
    return [Holding(row) for row in rows]


def representation_by_party(scope_place_ids: Iterable[UUID]) -> Counter[tuple[str, UUID | None]]:
    """Current seats per (level, party) among the given places; one count per office term."""
    grouped = (
        current_holding_rows()
        .filter(place_id__in=list(scope_place_ids))
        .values("post__post__role_code", "party_id")
        .annotate(seats=Count("entity_id", distinct=True))
    )
    counts: Counter[tuple[str, UUID | None]] = Counter()
    for item in grouped:
        level = level_of(item["post__post__role_code"])
        if level in STRIP_LEVELS:
            counts[(level, item["party_id"])] += item["seats"]
    return counts
