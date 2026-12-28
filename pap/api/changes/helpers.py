"""The public change log: every published claim, with the value it replaced.

Replaces the old change_log SQL view. In the order the claims were recorded, oldest first
unless asked otherwise. Only public claims appear, and only public replaced values.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, date, datetime
from typing import Any
from uuid import UUID

from django.db.models import Exists, F, OuterRef, Q, QuerySet

from pap.api.changes.constants import NEWEST, OLDEST, PERSON, RECORD_KINDS, SINCE_LENGTH
from pap.api.common.merged import kept_id, merged_ids
from pap.db.models import Claim, Entity, SourceCurrent, SourceRecord
from pap.util.response import bad_request, not_found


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


def is_correction() -> Exists:
    """The claim replaced a value that readers could see by a different one. Superseding alone
    is not enough: a source that is cleared has its hidden values recorded again, unchanged,
    and a newer document can give the same value."""
    return Exists(
        public_claims()
        .filter(id=OuterRef("supersedes_claim_id"))
        .annotate(new_value=OuterRef("value"))
        .exclude(value=F("new_value"))
    )


@dataclass(frozen=True)
class Filters:
    """What the reader asked for; the default is the whole log, oldest first."""

    since: datetime | None = None
    record: str | None = None
    type: str | None = None
    corrections: bool = False
    newest_first: bool = False


def parse_filters(query: Mapping[str, str]) -> Filters:
    corrections = query.get("corrections") or "false"
    if corrections not in ("true", "false"):
        raise bad_request("corrections must be true or false")
    order = query.get("order") or OLDEST
    if order not in (OLDEST, NEWEST):
        raise bad_request(f"order must be {OLDEST} or {NEWEST}")
    return Filters(
        since=parse_since(query.get("since")),
        record=query.get("id") or None,
        type=query.get("type") or None,
        corrections=corrections == "true",
        newest_first=order == NEWEST,
    )


def record_ids(public_id: str) -> list[UUID]:
    """The record's own ID; for a person also every ID merged into them, whichever of those
    IDs was asked for. A record with nothing public answers 404, like one that is unknown."""
    entity = Entity.objects.filter(public_id=public_id).first()
    if entity is None:
        raise not_found("record")
    ids = [entity.id]
    if entity.entity_type_code == PERSON:
        ids = merged_ids(kept_id(entity.id) or entity.id)
    if not public_claims().filter(entity_id__in=ids).exists():
        raise not_found("record")
    return ids


def change_queryset(filters: Filters) -> QuerySet[Claim]:
    claims = public_claims().select_related("entity")
    if filters.since is not None:
        claims = claims.filter(created_at__gte=filters.since)
    if filters.record:
        claims = claims.filter(entity_id__in=record_ids(filters.record))
    if filters.type:
        if filters.type not in RECORD_KINDS:
            raise bad_request("type must be a kind of record, such as person, work or ward")
        claims = claims.filter(entity__entity_type_code=filters.type)
    if filters.corrections:
        claims = claims.filter(is_correction())
    if filters.newest_first:
        return claims.order_by("-created_at", "-id")
    return claims.order_by("created_at", "id")


def after_claim(claims: QuerySet[Claim], after: str, newest_first: bool) -> QuerySet[Claim]:
    """The claims that follow the one named (its claim_id) in the order asked for. Many
    claims share one time (a load is one batch), so the ID decides between them."""
    try:
        last = public_claims().filter(id=UUID(after)).first()
    except ValueError:
        last = None
    if last is None:
        raise bad_request("after must be the claim_id of a change in this log")
    if newest_first:
        return claims.filter(
            Q(created_at__lt=last.created_at) | Q(created_at=last.created_at, id__lt=last.id)
        )
    return claims.filter(
        Q(created_at__gt=last.created_at) | Q(created_at=last.created_at, id__gt=last.id)
    )


def changes(filters: Filters, after: str | None, limit: int) -> ChangePage:
    """One page of the log. `total` counts every change that matches, on all pages."""
    matching = change_queryset(filters)
    rest = after_claim(matching, after, filters.newest_first) if after else matching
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
