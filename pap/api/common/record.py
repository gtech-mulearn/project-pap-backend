"""The 'checked' badge and the 'Updated ...' line that every record page shows."""

from __future__ import annotations

from datetime import datetime
from typing import Any
from uuid import UUID

from django.db.models import Count, Max

from pap.api.common.constants import VERIFIED_EVENT
from pap.api.common.facts import published_facts
from pap.db.models import Claim, ClaimEvent


def last_changed_at(entity_id: UUID) -> datetime | None:
    """When the latest published claim about this record was recorded."""
    last: datetime | None = Claim.objects.filter(entity_id=entity_id, publishable=True).aggregate(
        last=Max("created_at")
    )["last"]
    return last


def check_summary(entity_id: UUID) -> dict[str, Any] | None:
    """How many of the record's published fields a checker verified, and by how many
    distinct checkers (never their names). None when the record has no published field."""
    found = published_facts([entity_id]).get(entity_id)
    if found is None:
        return None
    verified = sum(1 for ref in found.refs.values() if ref["verified"])
    checks = ClaimEvent.objects.filter(
        event_type_code=VERIFIED_EVENT,
        claim_id__in=Claim.objects.filter(entity_id=entity_id).values("id"),
    ).aggregate(checkers=Count("created_by", distinct=True), last=Max("created_at"))
    return {
        "verified_fact_count": verified,
        "unverified_fact_count": len(found.refs) - verified,
        "checker_count": checks["checkers"],
        "last_checked_at": checks["last"],
    }
