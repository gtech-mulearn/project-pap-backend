"""Which parties belong to which front (alliance), on a given day.

A membership is a dated link (front_membership: its `from_on` and `to_on` claims). Only
published memberships count (rule 1), so a membership cited to a link-only source links
nothing. The same rule serves every party and front (rule 9).
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date
from typing import Any
from uuid import UUID

from django.utils import timezone

from pap.api.common.facts import live, published_facts
from pap.db.models import FrontMembership


@dataclass
class Membership:
    """One party in one front, with the dates the published record gives."""

    entity_id: UUID
    public_id: str
    front_id: UUID
    party_id: UUID
    from_on: date | None
    to_on: date | None
    refs: dict[str, Any]

    def holds_on(self, day: date) -> bool:
        """True when the party was in the front that day (both ends included)."""
        if self.from_on and self.from_on > day:
            return False
        return not (self.to_on and self.to_on < day)

    def holds_in(self, period: tuple[int, int]) -> bool:
        """True when the party was in the front at any point in those years (both included)."""
        if self.from_on and self.from_on.year > period[1]:
            return False
        return not (self.to_on and self.to_on.year < period[0])


def _day(value: Any) -> date | None:
    if isinstance(value, date):
        return value
    if isinstance(value, str) and value:
        try:
            return date.fromisoformat(value[:10])
        except ValueError:
            return None
    return None


def memberships(
    *, party_ids: Iterable[UUID] | None = None, front_ids: Iterable[UUID] | None = None
) -> list[Membership]:
    """Published memberships of the given parties and/or fronts, oldest first."""
    rows = live(FrontMembership.objects.all()).select_related("id")
    if party_ids is not None:
        rows = rows.filter(party_id__in=list(party_ids))
    if front_ids is not None:
        rows = rows.filter(front_id__in=list(front_ids))
    found_rows = list(rows)
    found = published_facts(r.id_id for r in found_rows)
    out = []
    for r in found_rows:
        own = found.get(r.id_id)
        if own is None:
            continue
        out.append(
            Membership(
                entity_id=r.id_id,
                public_id=r.id.public_id,
                front_id=r.front_id,
                party_id=r.party_id,
                from_on=_day(own.facts.get("from_on")),
                to_on=_day(own.facts.get("to_on")),
                refs=own.refs,
            )
        )
    out.sort(key=lambda m: (m.from_on or date.min, m.public_id))
    return out


def fronts_of(party_id: UUID, day: date) -> set[UUID]:
    """The fronts a party belonged to on that day."""
    return {m.front_id for m in memberships(party_ids=[party_id]) if m.holds_on(day)}


def members_of(front_id: UUID, day: date | None = None) -> set[UUID]:
    """The parties in a front on that day (today when no day is given)."""
    when = day or timezone.localdate()
    return {m.party_id for m in memberships(front_ids=[front_id]) if m.holds_on(when)}
