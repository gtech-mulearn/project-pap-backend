"""Promise status, worked out when asked from evidence links (no database views).

The status of a promise comes from the documents and works linked to it (a link is made
only when a document or the proposer names the promise; it is never inferred). Rules (the
old promise_status view), first match wins, in the same order as works
(pap/api/works/helpers.py):

    Only public links count: a link whose cited source is not publishable is ignored, as if it
    did not exist. A link counts as progress only if it carries an official evidence kind or
    its work already has an official record.

    dropped      an official cancellation is linked;
    completed    an official completion report is linked, or every linked work is completed;
    stalled      a linked work is stalled;
    modified     a linked work is modified, or a revised order is linked;
    in_progress  anything else official is linked;
    no_record    nothing is linked yet ("No official record yet").

Quantified promises ("500 homes"): when the promise has a target and the linked documents
state a quantity, the documented quantity is the latest cumulative figure (by event date),
else the sum of the stated figures. Below the target the promise stays in_progress even if
it would otherwise be completed; reaching the target completes an in_progress promise.
Without any stated figure the rule above applies unchanged.

The kind of an evidence link is the claim `event_type_code` (the v2 loader); the older
`evidence_kind_code` is still read for links written before it.

Whether a promise is tracked (design decision D2) is not decided, so none is hidden.
"""

from __future__ import annotations

from collections import Counter, defaultdict
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal, InvalidOperation
from typing import Any
from uuid import UUID

from django.db.models import Exists, OuterRef, QuerySet, Subquery

from pap.api.common.constants import (
    STATUS_COMPLETED,
    STATUS_DROPPED,
    STATUS_IN_PROGRESS,
    STATUS_MODIFIED,
    STATUS_NO_RECORD,
    STATUS_STALLED,
)
from pap.api.common.facts import EntityFacts, live, published, published_facts
from pap.api.common.merged import kept_ids
from pap.api.promises.constants import MOVING
from pap.api.works.helpers import work_statuses
from pap.db.models import (
    Entity,
    EvidenceLink,
    Manifesto,
    PartyCurrent,
    PersonCurrent,
    Promise,
    PromiseCurrent,
    PromisePlace,
    SourceRecord,
    Topic,
)

# ---------------------------------------------------------------- plain rule


@dataclass(frozen=True)
class Evidence:
    """One link of a promise: the status of its work (if any), the kind of evidence, and the
    quantity the document states (with its date and whether it is a running total)."""

    work_status: str | None = None
    kind: str | None = None
    quantity: Decimal | None = None
    cumulative: bool = False
    event_on: date | None = None


def documented_quantity(evidence: Sequence[Evidence]) -> Decimal | None:
    """The quantity delivered so far as the linked documents state it (see the module note)."""
    stated = [e for e in evidence if e.quantity is not None]
    if not stated:
        return None
    running = [e for e in stated if e.cumulative]
    if running:
        latest = max(running, key=lambda e: e.event_on or date.min)
        return latest.quantity
    return sum((e.quantity for e in stated if e.quantity is not None), Decimal(0))


def promise_status(evidence: Sequence[Evidence], target: Decimal | None = None) -> str:
    """The status of a promise from its evidence links and its target (see the module note)."""
    status = _status_from_links(evidence)
    done = documented_quantity(evidence) if target else None
    if target and done is not None:
        if status == STATUS_COMPLETED and done < target:
            return STATUS_IN_PROGRESS
        if status == STATUS_IN_PROGRESS and done >= target:
            return STATUS_COMPLETED
    return status


def _status_from_links(evidence: Sequence[Evidence]) -> str:
    kinds = {e.kind for e in evidence}
    work_states = [e.work_status for e in evidence if e.work_status is not None]
    if "cancellation" in kinds:
        return STATUS_DROPPED
    if "completion_report" in kinds or (
        work_states and all(state == STATUS_COMPLETED for state in work_states)
    ):
        return STATUS_COMPLETED
    if STATUS_STALLED in work_states:
        return STATUS_STALLED
    if STATUS_MODIFIED in work_states or "revised_order" in kinds:
        return STATUS_MODIFIED
    if any(e.kind is not None or e.work_status not in (None, STATUS_NO_RECORD) for e in evidence):
        return STATUS_IN_PROGRESS
    return STATUS_NO_RECORD


# ---------------------------------------------------------------- reading the records


@dataclass
class PromiseRow:
    """A promise as the API shows it: its text, topic, manifesto, issuer and status."""

    entity_id: UUID
    public_id: str
    promise_text: Any
    number: int | None
    topic: dict[str, Any] | None
    manifesto_id: str | None
    issuer: dict[str, Any]
    status: str | None
    evidence_count: int
    target_quantity: Decimal | None
    target_unit: str | None
    fact_refs: dict[str, Any]
    documented_quantity: Decimal | None = None
    due_on: date | None = None
    topic_code: str | None = None
    work_ids: list[UUID] = field(default_factory=list)


def promise_queryset() -> QuerySet[PromiseCurrent]:
    """Published promises, in manifesto order.

    A promise is shown only when its manifesto is: the same rule as GET /manifestos, so a
    promise never links to a manifesto page that answers 404."""
    return (
        PromiseCurrent.objects.filter(
            Exists(Promise.objects.filter(id_id=OuterRef("entity_id"))),
            manifesto_id__in=published(Manifesto.objects.all()).values("id_id"),
        )
        .annotate(
            sequence_no=Subquery(
                Promise.objects.filter(id_id=OuterRef("entity_id")).values("sequence_no")[:1]
            )
        )
        .order_by("manifesto__public_id", "sequence_no", "public_id")
    )


def promises_in(place_ids: Iterable[UUID]) -> QuerySet[PromiseCurrent]:
    """Published promises that apply to any of the given places."""
    return promise_queryset().filter(
        entity_id__in=live(PromisePlace.objects.filter(place_id__in=list(place_ids))).values(
            "promise_id"
        )
    )


def promise_rows(promises: Sequence[PromiseCurrent]) -> list[PromiseRow]:
    """Worked-out rows for the given promises (in the given order)."""
    if not promises:
        return []
    ids = [p.entity_id for p in promises]
    # Only links whose own cited document is publishable count, like every public fact.
    links = list(
        live(
            EvidenceLink.objects.filter(
                promise_id__in=ids,
                evidence_source_id__in=SourceRecord.objects.filter(publishable=True).values("id"),
            )
        ).order_by("id_id")
    )
    kinds = published_facts(link.id_id for link in links)
    states = work_statuses({link.work_id for link in links if link.work_id})
    evidence: dict[UUID, list[Evidence]] = defaultdict(list)
    work_ids: dict[UUID, list[UUID]] = defaultdict(list)
    for link in links:
        state = states.get(link.work_id) if link.work_id else None
        evidence[link.promise_id].append(link_evidence(kinds.get(link.id_id), state))
        if link.work_id:
            work_ids[link.promise_id].append(link.work_id)

    manifesto_ids = {p.manifesto_id for p in promises if p.manifesto_id}
    manifestos = dict(Entity.objects.filter(id__in=manifesto_ids).values_list("id", "public_id"))
    issuer_of = dict(
        Manifesto.objects.filter(id_id__in=manifesto_ids).values_list("id_id", "issuer_id")
    )
    issuers = issuer_labels(set(issuer_of.values()))
    sequence = dict(Promise.objects.filter(id_id__in=ids).values_list("id_id", "sequence_no"))
    topics = {
        t.code: t.label for t in Topic.objects.filter(code__in={p.topic_code for p in promises})
    }

    out: list[PromiseRow] = []
    for p in promises:
        issuer_id = issuer_of.get(p.manifesto_id) if p.manifesto_id else None
        issuer = issuers.get(issuer_id) if issuer_id else None
        own = evidence.get(p.entity_id, [])
        out.append(
            PromiseRow(
                entity_id=p.entity_id,
                public_id=p.public_id,
                promise_text=p.promise_text,
                number=sequence.get(p.entity_id),
                topic={"code": p.topic_code, "label": topics.get(p.topic_code)}
                if p.topic_code
                else None,
                manifesto_id=manifestos.get(p.manifesto_id) if p.manifesto_id else None,
                issuer={"id": issuer[0], "name": issuer[1]}
                if issuer
                else {"id": None, "name": None},
                status=promise_status(own, p.target_quantity),
                documented_quantity=documented_quantity(own),
                due_on=p.due_on,
                evidence_count=len(own),
                target_quantity=p.target_quantity,
                target_unit=p.target_unit_code,
                fact_refs=p.fact_refs or {},
                topic_code=p.topic_code,
                work_ids=work_ids.get(p.entity_id, []),
            )
        )
    return out


def link_evidence(found: EntityFacts | None, work_status: str | None) -> Evidence:
    """One evidence link read from its published fields."""
    facts = found.facts if found else {}
    kind = facts.get("event_type_code") or facts.get("evidence_kind_code")
    return Evidence(
        work_status,
        None if kind is None else str(kind),
        _decimal(facts.get("documented_quantity")),
        facts.get("is_cumulative") is True,
        _date(facts.get("event_on")),
    )


def _decimal(value: Any) -> Decimal | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        return Decimal(str(value))
    except InvalidOperation:
        return None


def _date(value: Any) -> date | None:
    if isinstance(value, date):
        return value
    try:
        return date.fromisoformat(str(value)) if value else None
    except ValueError:
        return None


def issuer_labels(issuer_ids: set[UUID]) -> dict[UUID, tuple[str, Any]]:
    """Public ID and name of each manifesto issuer (a party, or a person)."""
    labels: dict[UUID, tuple[str, Any]] = {}
    for party in PartyCurrent.objects.filter(entity_id__in=issuer_ids):
        labels[party.entity_id] = (
            party.public_id,
            party.short_name if party.short_name is not None else party.name,
        )
    # A merged duplicate issuer reads as the person who was kept.
    kept = kept_ids(issuer_ids)
    wanted = {kept.get(i, i) for i in issuer_ids}
    people = {p.entity_id: p for p in PersonCurrent.objects.filter(entity_id__in=wanted)}
    for issuer_id in issuer_ids:
        person = people.get(kept.get(issuer_id, issuer_id))
        if person is not None and issuer_id not in labels:
            labels[issuer_id] = (person.public_id, person.name)
    return labels


def scope_promise_summary(place_ids: Iterable[UUID]) -> dict[str, Any]:
    """Counts of promises that apply to any of the places, for place headers.

    Returns promise_count and moving_promise_count (in progress, completed or modified).
    """
    rows = promise_rows(list(promises_in(place_ids)))
    return {
        "promise_count": len(rows),
        "moving_promise_count": sum(1 for r in rows if r.status in MOVING),
    }


def promises_by_topic_status(place_ids: Iterable[UUID]) -> list[dict[str, Any]]:
    """Promises that apply to any of the places, counted by topic and status.

    Each item is {"topic_code": ..., "status_code": ..., "n": ...}, topics alphabetical
    (promises without a topic last).
    """
    counts = Counter((r.topic_code, r.status) for r in promise_rows(list(promises_in(place_ids))))
    ordered = sorted(counts, key=lambda k: (k[0] is None, k[0] or "", k[1] or ""))
    return [{"topic_code": t, "status_code": s, "n": counts[(t, s)]} for t, s in ordered]
