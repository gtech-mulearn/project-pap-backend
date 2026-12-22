"""Source-backed values ("facts") and the published value of any record.

A fact in a response is {"value": ..., "claim_id": ..., "verified": false, "verified_by": null,
"source": "<hash12>", "source_url": "<the official page it came from>"}. `verified: false` is
the "?" on the site: loaded from the source, not yet verified by a checker. `verified_by` says
who confirmed it: "platform" (a checker on the platform) or the interim note (see
interim_note). `source_url` is the real link of the source record (null if it has none), so
"View source" can open the official page directly.
Text values are {bcp47: text} maps (rule 8).

Two things live here:

- `Facts`, the collector a request uses while its serializers build facts. The view resolves
  it once at the end, which marks the claims a checker verified (one query).
- `published_facts()`, the replacement for the old SQL views: the latest publishable claim
  per field of any record, read from the claims ledger with the ORM.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any
from uuid import UUID

from django.conf import settings
from django.db.models import Model, Q, QuerySet
from django.utils import timezone

from pap.api.common.constants import PLATFORM
from pap.db.models import Claim, ClaimEvent, SourceCurrent, SourceRecord
from pap.shared.constants import VERIFIED_EVENT, WITHDRAWN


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


def interim_note() -> str:
    """Who vouched for the data outside the platform (setting INTERIM_VERIFIED_NOTE), or "".

    While the review console does not exist, the project lead may state that the data was
    checked offline. Then every value that no platform checker confirmed is shown as verified,
    with `verified_by` naming this note. Unset it and every "?" returns. Nothing is stored.
    """
    return str(getattr(settings, "INTERIM_VERIFIED_NOTE", "") or "")


def verified_claim_ids(claim_ids: Iterable[Any]) -> set[str]:
    """Claims a checker verified (a 'verified' event)."""
    ids = [str(i) for i in claim_ids if i]
    if not ids:
        return set()
    found = ClaimEvent.objects.filter(event_type_code=VERIFIED_EVENT, claim_id__in=ids)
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
            "verified_by": ref.get("verified_by"),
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

    def sources(self) -> set[str]:
        """The short IDs of the sources cited by the facts built so far."""
        return {str(f["source"]) for f in self._facts if f["source"]}

    def resolve(self) -> None:
        self._add_source_links()
        pending = [f for f in self._facts if f["claim_id"] and not f["verified"]]
        confirmed = verified_claim_ids(f["claim_id"] for f in pending)
        note = interim_note()
        for fact in pending:
            if str(fact["claim_id"]) in confirmed:
                fact["verified"] = True
                fact["verified_by"] = PLATFORM
            elif note:
                fact["verified"] = True
                fact["verified_by"] = note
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


def withdrawn_ids(entity_ids: Iterable[Any]) -> set[UUID]:
    """The records among these that an editor withdrew (soft delete, pap/staff/edits.py).

    Read from every claim of the `withdrawn` field, publishable or not: a withdrawal cited to
    a link-only source still hides the record."""
    ids = [i for i in entity_ids if i]
    if not ids:
        return set()
    shown = (
        Claim.objects.filter(entity_id__in=ids, field_key=WITHDRAWN)
        .order_by("entity_id", "-valid_from", "-chain_seq")
        .distinct("entity_id")
        .values_list("entity_id", "value")
    )
    return {UUID(str(entity_id)) for entity_id, value in shown if _is_true(value)}


def live[M: Model](rows: QuerySet[M], field: str = "id") -> QuerySet[M]:
    """The rows without withdrawn records; `field` is the row's entity ID column. For lists
    read from identity tables (contests, candidacies, House terms): a projection row of a
    withdrawn record is already gone. The withdrawal shown is the latest `withdrawn` claim
    (the same order as published_facts)."""
    latest = (
        Claim.objects.filter(field_key=WITHDRAWN)
        .order_by("entity_id", "-valid_from", "-chain_seq")
        .distinct("entity_id")
        .values("id")
    )
    withdrawn = Claim.objects.filter(Q(value=True) | Q(value="true"), id__in=latest).values(
        "entity_id"
    )
    return rows.exclude(**{f"{field}__in": withdrawn})


def published[M: Model](rows: QuerySet[M], field: str = "id") -> QuerySet[M]:
    """The rows published_facts() would return something for: not withdrawn, and at least one
    field with a publishable claim, from a publishable source, that is valid today."""
    today = timezone.localdate()
    shown = (
        Claim.objects.filter(
            publishable=True,
            valid_from__lte=today,
            source_record_id__in=SourceRecord.objects.filter(publishable=True).values("id"),
        )
        .filter(Q(valid_to__isnull=True) | Q(valid_to__gt=today))
        .exclude(field_key=WITHDRAWN)
        .values("entity_id")
    )
    return live(rows, field).filter(**{f"{field}__in": shown})


def out_of_span_ids(
    entity_ids: Iterable[Any], start: str = "from_on", end: str = "to_on"
) -> set[UUID]:
    """The records among these that do not hold today: their end date (the `to_on` claim
    shown) is today or earlier, or their start date is still to come. For dated links (a
    local body's former district, or one it moves to next year)."""
    ids = [i for i in entity_ids if i]
    if not ids:
        return set()
    today = timezone.localdate().isoformat()
    shown = (
        Claim.objects.filter(entity_id__in=ids, field_key__in=(start, end))
        .order_by("entity_id", "field_key", "-valid_from", "-chain_seq")
        .distinct("entity_id", "field_key")
        .values_list("entity_id", "field_key", "value")
    )
    out: set[UUID] = set()
    for entity_id, key, value in shown:
        if not isinstance(value, str) or not value:
            continue
        if (key == end and value <= today) or (key == start and value > today):
            out.add(UUID(str(entity_id)))
    return out


def _is_true(value: Any) -> bool:
    return value is True or value == "true"  # jsonb may come back as text


def published_facts(entity_ids: Iterable[UUID]) -> dict[UUID, EntityFacts]:
    """The value of every field of the given records as of today.

    Rules (the old published_fact view): only publishable claims whose source record is
    publishable; valid today; the latest claim wins (valid_from, then ledger order).
    A withdrawn record is left out (as if it had no published fields).
    """
    ids = list(entity_ids)
    if not ids:
        return {}
    hidden = withdrawn_ids(ids)
    ids = [i for i in ids if UUID(str(i)) not in hidden]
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
    note = interim_note()
    out: dict[UUID, EntityFacts] = {}
    for c in claims:
        if c.field_key == WITHDRAWN:
            continue  # bookkeeping, not a field of the record
        item = out.setdefault(c.entity_id, EntityFacts())
        item.facts[c.field_key] = c.value
        item.refs[c.field_key] = {
            "claim": str(c.id),
            "source": hash12.get(c.source_record_id),
            "verified": str(c.id) in confirmed or bool(note),
            "verified_by": PLATFORM if str(c.id) in confirmed else (note or None),
        }
        if item.last_recorded_at is None or c.created_at > item.last_recorded_at:
            item.last_recorded_at = c.created_at
    return out
