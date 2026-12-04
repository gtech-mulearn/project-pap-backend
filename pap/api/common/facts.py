"""Source-backed values ("facts") and the published value of any record.

A fact in a response is {"value": ..., "claim_id": ..., "verified": false, "source": "<hash12>",
"source_url": "<the official page it came from>"}. `verified: false` is the "?" on the site:
one extraction, not yet confirmed by a second person. `source_url` is the real link of the
source record (null if it has none), so "View source" can open the official page directly.
Text values are {bcp47: text} maps (rule 8).

Two things live here:

- `Facts`, the collector a request uses while its serializers build facts. The view resolves
  it once at the end, which marks the claims a second person confirmed (one query).
- `published_facts()`, the replacement for the old SQL views: the latest publishable claim
  per field of any record, read from the claims ledger with the ORM.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any
from uuid import UUID

from django.db.models import Q
from django.utils import timezone

from pap.db.models import Claim, ClaimEvent, SourceCurrent, SourceRecord


def source_links(hashes: Iterable[str]) -> dict[str, str | None]:
    """The real link (official page) of each source record, by its short ID (one query)."""
    wanted = {h for h in hashes if h}
    if not wanted:
        return {}
    return {
        hash12: url
        for hash12, url in SourceCurrent.objects.filter(hash12__in=wanted).values_list(
            "hash12", "original_url"
        )
        if hash12
    }


def verified_claim_ids(claim_ids: Iterable[Any]) -> set[str]:
    """Claims whose value a second person confirmed blind (a 'match' event)."""
    ids = [str(i) for i in claim_ids if i]
    if not ids:
        return set()
    found = ClaimEvent.objects.filter(event_type_code="match", claim_id__in=ids)
    return {str(i) for i in found.values_list("claim_id", flat=True).distinct()}


class Facts:
    """Collects claim IDs while a response is built, then marks the verified ones."""

    def __init__(self) -> None:
        self._facts: list[dict[str, Any]] = []

    def __call__(self, value: Any, ref: Any) -> dict[str, Any] | None:
        if value is None:
            return None
        ref = ref if isinstance(ref, dict) else {}
        fact = {
            "value": value,
            "claim_id": ref.get("claim"),
            "verified": bool(ref.get("verified", False)),
            "source": ref.get("source"),
            "source_url": None,
        }
        self._facts.append(fact)
        return fact

    def text(self, value: Any, refs: dict[str, Any], key: str) -> dict[str, Any] | None:
        """A language map whose per-language citations are stored as key_en / key.en."""
        if not value:
            return None
        ref = refs.get(key) or refs.get(f"{key}_en") or refs.get(f"{key}.en")
        return self(value, ref)

    def resolve(self) -> None:
        self._add_source_links()
        pending = [f for f in self._facts if f["claim_id"] and not f["verified"]]
        confirmed = verified_claim_ids(f["claim_id"] for f in pending)
        for fact in pending:
            if str(fact["claim_id"]) in confirmed:
                fact["verified"] = True
        self._facts = []

    def _add_source_links(self) -> None:
        """Fill in each fact's source_url from its source record (one query)."""
        urls = source_links(f["source"] for f in self._facts)
        for fact in self._facts:
            fact["source_url"] = urls.get(fact["source"])


@dataclass
class EntityFacts:
    """Every published field of one record, with the citation of each."""

    facts: dict[str, Any] = field(default_factory=dict)
    refs: dict[str, dict[str, Any]] = field(default_factory=dict)
    last_recorded_at: datetime | None = None


def published_facts(entity_ids: Iterable[UUID]) -> dict[UUID, EntityFacts]:
    """The value of every field of the given records as of today.

    Rules (the old published_fact view): only publishable claims whose source record is
    publishable; valid today; the latest claim wins (valid_from, then ledger order).
    """
    ids = list(entity_ids)
    if not ids:
        return {}
    today = timezone.localdate()
    claims = list(
        Claim.objects.filter(
            entity_id__in=ids,
            publishable=True,
            valid_from__lte=today,
            source_record_id__in=SourceRecord.objects.filter(publishable=True).values("id"),
        )
        .filter(Q(valid_to__isnull=True) | Q(valid_to__gt=today))
        .order_by("entity_id", "field_key", "-valid_from", "-chain_seq")
        .distinct("entity_id", "field_key")
    )
    hash12 = dict(
        SourceCurrent.objects.filter(
            entity_id__in={c.source_record_id for c in claims}
        ).values_list("entity_id", "hash12")
    )
    confirmed = verified_claim_ids(c.id for c in claims)
    out: dict[UUID, EntityFacts] = {}
    for c in claims:
        item = out.setdefault(c.entity_id, EntityFacts())
        item.facts[c.field_key] = c.value
        item.refs[c.field_key] = {
            "claim": str(c.id),
            "source": hash12.get(c.source_record_id),
            "verified": str(c.id) in confirmed,
        }
        if item.last_recorded_at is None or c.created_at > item.last_recorded_at:
            item.last_recorded_at = c.created_at
    return out
