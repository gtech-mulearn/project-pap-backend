"""Field observations: what our team or a contributor saw at a work site or a ward sabha.

Rule: an observation never replaces an official figure; it is shown beside it, marked as
an observation. Only observations that cite a publishable source are shown. Photo files
are not served (faces of private individuals must be blurred first).
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass, field
from typing import Any
from uuid import UUID

from django.db.models import QuerySet

from pap.api.common.claims import source_cards
from pap.api.common.facts import EntityFacts, published_facts
from pap.db.models import FieldObservation, FieldObservationSource, SourceRecord

WORK_SITE_CHECK = "work_site_check"
WARD_SABHA_VISIT = "ward_sabha_visit"
KINDS = (WORK_SITE_CHECK, WARD_SABHA_VISIT)


@dataclass
class ObservationRow:
    entity_id: UUID
    public_id: str
    kind: str
    work_id: UUID | None
    ward_id: UUID | None
    found: EntityFacts
    sources: list[dict[str, Any]] = field(default_factory=list)


def observation_queryset() -> QuerySet[FieldObservation]:
    return FieldObservation.objects.select_related("id")


def observation_rows(rows: Iterable[FieldObservation]) -> list[ObservationRow]:
    """Published observations, newest first, each with its publishable source cards."""
    rows = list(rows)
    found = published_facts(r.id_id for r in rows)
    links = FieldObservationSource.objects.filter(
        observation_id__in=[r.id_id for r in rows],
        source_record_id__in=SourceRecord.objects.filter(publishable=True).values("id"),
    ).values_list("observation_id", "source_record_id")
    by_observation: dict[UUID, list[UUID]] = defaultdict(list)
    for observation_id, source_id in links:
        by_observation[observation_id].append(source_id)
    cards = source_cards(source_ids=[s for ids in by_observation.values() for s in ids])
    out = [
        ObservationRow(
            entity_id=r.id_id,
            public_id=r.id.public_id,
            kind=r.visit_kind_code,
            work_id=r.work_id,
            ward_id=r.ward_id,
            found=found[r.id_id],
            sources=[cards[s] for s in by_observation.get(r.id_id, []) if s in cards],
        )
        for r in rows
        if r.id_id in found and by_observation.get(r.id_id)
    ]
    out.sort(key=lambda o: (str(o.found.facts.get("observed_on") or ""), o.public_id), reverse=True)
    return out


def observations_of_work(work_id: UUID) -> list[ObservationRow]:
    return observation_rows(observation_queryset().filter(work_id=work_id))


def observations_in_wards(ward_ids: Iterable[UUID]) -> list[ObservationRow]:
    return observation_rows(observation_queryset().filter(ward_id__in=list(ward_ids)))
