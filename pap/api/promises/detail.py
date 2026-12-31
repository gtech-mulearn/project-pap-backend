"""What the promise page shows beyond the promise row: its evidence documents in date order,
the government's own statements (kept apart from the documented status), the places it
applies to, its manifesto and page, and the department responsible.

Only what cites a publishable source is shown, like every public fact.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from typing import Any
from uuid import UUID

from pap.api.common.claims import source_cards, text_value
from pap.api.common.facts import EntityFacts, live, published_facts
from pap.api.common.refs import BODY_OF_PLACE
from pap.api.promises.helpers import PromiseRow, link_evidence
from pap.api.works.helpers import work_rows
from pap.db.models import (
    Claim,
    EvidenceLink,
    GovernmentClaim,
    OrganisationCurrent,
    PlaceCurrent,
    PromiseCurrent,
    PromisePlace,
    SourceRecord,
    WorkCurrent,
)


@dataclass
class EvidenceItem:
    """One document linked to the promise, with the work it concerns (if any)."""

    public_id: str
    found: EntityFacts | None
    kind: str | None
    event_on: date | None
    work: dict[str, Any] | None
    source: dict[str, Any] | None


@dataclass
class Statement:
    """A government statement about the promise ("97% of 900 promises done")."""

    public_id: str
    found: EntityFacts
    source: dict[str, Any] | None


def _publishable() -> Any:
    return SourceRecord.objects.filter(publishable=True).values("id")


def evidence_items(promise: PromiseRow) -> list[EvidenceItem]:
    """The promise's evidence documents, oldest first (undated last)."""
    links = list(
        live(
            EvidenceLink.objects.filter(
                promise_id=promise.entity_id, evidence_source_id__in=_publishable()
            )
        ).select_related("id")
    )
    found = published_facts(link.id_id for link in links)
    works = {
        w.entity_id: w
        for w in work_rows(
            list(WorkCurrent.objects.filter(entity_id__in={x.work_id for x in links if x.work_id}))
        )
    }
    cards = source_cards(source_ids=[x.evidence_source_id for x in links])
    out = []
    for link in links:
        work = works.get(link.work_id) if link.work_id else None
        evidence = link_evidence(found.get(link.id_id), work.status if work else None)
        out.append(
            EvidenceItem(
                public_id=link.id.public_id,
                found=found.get(link.id_id),
                kind=evidence.kind,
                event_on=evidence.event_on,
                work={"id": work.public_id, "title": work.title, "status_code": work.status}
                if work
                else None,
                source=cards.get(link.evidence_source_id),
            )
        )
    out.sort(key=lambda e: (e.event_on is None, e.event_on or date.min, e.public_id))
    return out


def government_statements(subject_id: UUID) -> list[Statement]:
    """Government statements about the record, newest first. They never change its status."""
    rows = list(
        GovernmentClaim.objects.filter(
            subject_id=subject_id, source_record_id__in=_publishable()
        ).select_related("id")
    )
    found = published_facts(r.id_id for r in rows)
    cards = source_cards(source_ids=[r.source_record_id for r in rows])
    out = [
        Statement(r.id.public_id, found[r.id_id], cards.get(r.source_record_id))
        for r in rows
        if r.id_id in found
    ]
    out.sort(key=lambda s: (str(s.found.facts.get("issued_on") or ""), s.public_id), reverse=True)
    return out


def promise_places(promise_id: UUID) -> list[PlaceCurrent]:
    """The places the promise applies to (each link cites a source), by name."""
    links = list(PromisePlace.objects.filter(promise_id=promise_id))
    shown = published_facts(link.id_id for link in links)
    ids = [link.place_id for link in links if link.id_id in shown]
    return list(
        PlaceCurrent.objects.select_related(BODY_OF_PLACE)
        .filter(entity_id__in=ids)
        .order_by("public_id")
    )


def manifesto_of(promise: PromiseRow) -> dict[str, Any] | None:
    """The manifesto the promise is in, with its title and issuer."""
    if not promise.manifesto_id:
        return None
    current = PromiseCurrent.objects.filter(entity_id=promise.entity_id).first()
    mid = current.manifesto_id if current else None
    found = published_facts([mid]).get(mid) if mid else None
    return {
        "id": promise.manifesto_id,
        "title": text_value(found, "title"),
        "issuer": promise.issuer,
    }


def manifesto_page(promise_id: UUID) -> Any:
    """The manifesto page the promise text was read from, if the loader recorded one."""
    claim = (
        Claim.objects.filter(
            entity_id=promise_id,
            field_key__startswith="promise_text.",
            publishable=True,
            source_record_id__in=_publishable(),
        )
        .order_by("-chain_seq")
        .first()
    )
    locator = claim.source_locator if claim else None
    return locator.get("page") if isinstance(locator, dict) else None


def department_of(promise_id: UUID) -> dict[str, Any] | None:
    """The department responsible: a known organisation, else the name as written."""
    current = PromiseCurrent.objects.filter(entity_id=promise_id).first()
    if current and current.department_id:
        org = OrganisationCurrent.objects.filter(entity_id=current.department_id).first()
        if org:
            return {"id": org.public_id, "name": org.name}
    found = published_facts([promise_id]).get(promise_id)
    name = text_value(found, "department_name")
    return {"id": None, "name": name} if name else None
