"""What people did to the record: each fact collected, corrected or checked.

Worked out from the ledger, so nothing is stored twice: a published claim is one fact collected
(or corrected, when it replaced another public value or took a record back), and a checker's
click on Verified is one fact checked. Who did it is never read here: names need each person's
consent first (owner decision pending, issue #84).
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date, datetime
from typing import Any
from uuid import UUID

from django.db.models import Q, QuerySet
from django.utils import timezone

from pap.api.changes.constants import NEWEST, OLDEST
from pap.api.changes.helpers import is_correction, parse_since, public_claims
from pap.db.models import Claim, ClaimEvent
from pap.shared.constants import VERIFIED_EVENT, WITHDRAWN
from pap.util.response import bad_request

COLLECTED = "collected"
CORRECTED = "corrected"
CHECKED = "checked"
ACTIONS = (COLLECTED, CORRECTED, CHECKED)


@dataclass(frozen=True)
class Contribution:
    id: UUID
    action: str
    record: dict[str, str]
    field: str
    claim_id: UUID
    on: date


@dataclass(frozen=True)
class Page:
    items: list[Contribution]
    counts: dict[str, int]
    next_after: str | None


def _streams(since: datetime | None) -> dict[str, QuerySet[Any]]:
    claims = public_claims()
    checks = ClaimEvent.objects.filter(
        event_type_code=VERIFIED_EVENT, claim_id__in=public_claims().values("id")
    )
    if since is not None:
        claims, checks = claims.filter(created_at__gte=since), checks.filter(created_at__gte=since)
    corrected = Q(is_correction()) | Q(field_key=WITHDRAWN)
    return {
        COLLECTED: claims.exclude(corrected),
        CORRECTED: claims.filter(corrected),
        CHECKED: checks,
    }


def _position(after: str) -> tuple[datetime, UUID]:
    """Where the contribution named in ?after= stands in the list."""
    try:
        wanted = UUID(after)
    except ValueError:
        wanted = None
    if wanted is not None:
        checks = _streams(None)[CHECKED]
        for rows in (public_claims(), checks):
            found = rows.filter(id=wanted).values_list("created_at", "id").first()
            if found:
                return found
    raise bad_request("after must be the id of a contribution in this list")


def contributions(query: Mapping[str, str], limit: int) -> Page:
    action = query.get("action") or None
    if action and action not in ACTIONS:
        raise bad_request(f"action must be one of: {', '.join(ACTIONS)}")
    order = query.get("order") or NEWEST
    if order not in (OLDEST, NEWEST):
        raise bad_request(f"order must be {OLDEST} or {NEWEST}")
    newest = order == NEWEST
    streams = {
        name: rows
        for name, rows in _streams(parse_since(query.get("since"))).items()
        if not action or name == action
    }
    counts = {name: rows.count() for name, rows in streams.items()}
    start = Q()
    if query.get("after"):
        at, last = _position(query["after"])
        step = "lt" if newest else "gt"
        start = Q(**{f"created_at__{step}": at}) | Q(created_at=at, **{f"id__{step}": last})
    by_time = ("-created_at", "-id") if newest else ("created_at", "id")
    rows = [
        (row.created_at, row.id, name, row)
        for name, found in streams.items()
        for row in found.filter(start).order_by(*by_time)[: limit + 1]
    ]
    rows.sort(key=lambda r: r[:2], reverse=newest)
    page = rows[:limit]
    items = _items([(name, row) for _, _, name, row in page])
    return Page(items, counts, str(items[-1].id) if len(rows) > limit else None)


def _items(rows: list[tuple[str, Any]]) -> list[Contribution]:
    claim_ids = {row.claim_id if name == CHECKED else row.id for name, row in rows}
    claims = {c.id: c for c in Claim.objects.filter(id__in=claim_ids).select_related("entity")}
    out = []
    for name, row in rows:
        claim = claims[row.claim_id if name == CHECKED else row.id]
        out.append(
            Contribution(
                id=row.id,
                action=name,
                record={"id": claim.entity.public_id, "type": claim.entity.entity_type_code},
                field=claim.field_key,
                claim_id=claim.id,
                on=timezone.localdate(row.created_at),  # the day only, never the time
            )
        )
    return out
