"""The public change log: every published claim, with the value it replaced.

Replaces the old change_log SQL view. Newest last, in the order the claims were recorded.
Only public claims appear, and only public replaced values.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, date, datetime
from typing import Any
from uuid import UUID

from django.db.models import Q, QuerySet

from pap.api.changes.constants import SINCE_LENGTH
from pap.db.models import Claim, SourceCurrent, SourceRecord
from pap.util.response import bad_request


@dataclass(frozen=True)
class Change:
    """One published claim and the claim it superseded."""

    id: str
    type: str
    field: str
    old_value: Any
    new_value: Any
    claim_id: UUID
    reason: Any
    source_url: str | None
    valid_from: date
    changed_at: datetime
    source: str | None


@dataclass(frozen=True)
class ChangePage:
    """Some changes, how many there are in all, and where the next page starts (if any)."""

    changes: list[Change]
    total: int
    next_after: str | None


def parse_since(since: str | None) -> datetime | None:
    """Midnight (UTC) of the day in ?since= (a date or a timestamp), or a 400."""
    if not since:
        return None
    try:
        day = date.fromisoformat(since[:SINCE_LENGTH])
    except ValueError as exc:
        raise bad_request("since must be a date (YYYY-MM-DD) or timestamp") from exc
    return datetime(day.year, day.month, day.day, tzinfo=UTC)


def public_claims() -> QuerySet[Claim]:
    """Claims anyone may see: publishable, and cited to a source that is publishable too
    (the same rule as the published facts of every page)."""
    return Claim.objects.filter(
        publishable=True,
        source_record_id__in=SourceRecord.objects.filter(publishable=True).values("id"),
    )


def change_queryset(since: datetime | None) -> QuerySet[Claim]:
    claims = public_claims().select_related("entity")
    if since is not None:
        claims = claims.filter(created_at__gte=since)
    return claims.order_by("created_at", "id")


def after_claim(claims: QuerySet[Claim], after: str) -> QuerySet[Claim]:
    """The claims recorded after the one named (its claim_id), in the log's own order. Many
    claims share one time (a load is one batch), so the ID decides between them."""
    try:
        last = public_claims().filter(id=UUID(after)).first()
    except ValueError:
        last = None
    if last is None:
        raise bad_request("after must be the claim_id of a change in this log")
    return claims.filter(
        Q(created_at__gt=last.created_at) | Q(created_at=last.created_at, id__gt=last.id)
    )


def changes(since: str | None, after: str | None, limit: int) -> ChangePage:
    """One page of the log. `total` counts every change since the date, on all pages."""
    matching = change_queryset(parse_since(since))
    rest = after_claim(matching, after) if after else matching
    claims = list(rest[: limit + 1])
    more = len(claims) > limit
    found = _changes(claims[:limit])
    return ChangePage(found, matching.count(), str(found[-1].claim_id) if more else None)


def _changes(claims: list[Claim]) -> list[Change]:
    old_ids = [c.supersedes_claim_id for c in claims if c.supersedes_claim_id]
    # A replaced value is shown only if it was public itself: a public correction must
    # never reveal the private value it replaced.
    old_values = dict(public_claims().filter(id__in=old_ids).values_list("id", "value"))
    sources = {
        entity_id: (hash12, url)
        for entity_id, hash12, url in SourceCurrent.objects.filter(
            entity_id__in={c.source_record_id for c in claims}
        ).values_list("entity_id", "hash12", "original_url")
    }
    return [
        Change(
            id=c.entity.public_id,
            type=c.entity.entity_type_code,
            field=c.field_key,
            old_value=old_values.get(c.supersedes_claim_id) if c.supersedes_claim_id else None,
            new_value=c.value,
            claim_id=c.id,
            reason=c.supersession_reason,
            valid_from=c.valid_from,
            changed_at=c.created_at,
            source=sources.get(c.source_record_id, (None, None))[0],
            source_url=sources.get(c.source_record_id, (None, None))[1],
        )
        for c in claims
    ]
