"""Manifestos, read when asked: identity rows plus their published claims (no projection).

A manifesto is shown only when at least one of its fields is published (rule 1: its
values cite a publishable source). Issuers are listed alphabetically by name, never ranked
(rule 9); each manifesto carries the count of its promises by computed status.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from typing import Any
from uuid import UUID

from django.db.models import Q, QuerySet

from pap.api.common.claims import first_source, source_cards
from pap.api.common.facts import EntityFacts, live, published_facts
from pap.api.common.refs import BODY_OF_PLACE
from pap.api.common.topics import topic_labels
from pap.api.promises.helpers import PromiseRow, issuer_labels, promise_queryset, promise_rows
from pap.db.models import ElectionCurrent, Entity, Manifesto, PlaceCurrent, PromisePlace
from pap.util.response import not_found


@dataclass
class ManifestoRow:
    """One manifesto with its issuer, election, scope and worked-out promise counts."""

    entity_id: UUID
    public_id: str
    found: EntityFacts | None
    issuer: dict[str, Any]
    election: ElectionCurrent | None
    scope: PlaceCurrent | None
    promises: list[PromiseRow] = field(default_factory=list)
    topic_labels: dict[str, Any] = field(default_factory=dict)  # of every row read together
    source: dict[str, Any] | None = None  # the document; None when it is link-only

    def status_counts(self) -> dict[str, int]:
        return dict(Counter(p.status or "" for p in self.promises))

    def topic_counts(self) -> list[dict[str, Any]]:
        """Promises per topic, topics alphabetical, promises without a topic last."""
        counts = Counter(p.topic_code for p in self.promises)
        ordered = sorted(counts, key=lambda code: (code is None, code or ""))
        return [
            {
                "code": code,
                "label": self.topic_labels.get(code) if code else None,
                "count": counts[code],
            }
            for code in ordered
        ]


def manifesto_queryset() -> QuerySet[Manifesto]:
    return live(Manifesto.objects.all()).select_related("id")


def filter_manifestos(
    rows: QuerySet[Manifesto],
    issuer: str | None = None,
    election: str | None = None,
    place_ids: Iterable[UUID] | None = None,
) -> QuerySet[Manifesto]:
    """Narrow by issuer and election public IDs, and by place: a manifesto for one of the
    places (its scope) or with a promise that applies to one of them."""
    if issuer:
        rows = rows.filter(issuer__public_id=issuer)
    if election:
        rows = rows.filter(election__public_id=election)
    if place_ids is not None:
        ids = list(place_ids)
        with_promise = promise_queryset().filter(
            entity_id__in=live(PromisePlace.objects.filter(place_id__in=ids)).values("promise_id")
        )
        rows = rows.filter(
            Q(scope_place_id__in=ids) | Q(id_id__in=with_promise.values("manifesto_id"))
        )
    return rows


def manifesto_rows(manifestos: Sequence[Manifesto]) -> list[ManifestoRow]:
    """Worked-out rows for the published manifestos among the given ones, issuers
    alphabetical, then newest election first."""
    ids = [m.id_id for m in manifestos]
    found = published_facts(ids)
    shown = [m for m in manifestos if m.id_id in found]
    if not shown:
        return []
    issuers = issuer_labels({m.issuer_id for m in shown})
    kinds = dict(
        Entity.objects.filter(id__in={m.issuer_id for m in shown}).values_list(
            "id", "entity_type_code"
        )
    )
    elections = {
        e.entity_id: e
        for e in ElectionCurrent.objects.filter(entity_id__in={m.election_id for m in shown})
    }
    scopes = {
        p.entity_id: p
        for p in PlaceCurrent.objects.select_related(BODY_OF_PLACE).filter(
            entity_id__in={m.scope_place_id for m in shown if m.scope_place_id}
        )
    }
    by_manifesto: dict[UUID, list[PromiseRow]] = {m.id_id: [] for m in shown}
    promises = list(promise_queryset().filter(manifesto_id__in=list(by_manifesto)))
    manifesto_of = {p.entity_id: p.manifesto_id for p in promises if p.manifesto_id}
    for row in promise_rows(promises):
        if row.entity_id in manifesto_of:
            by_manifesto[manifesto_of[row.entity_id]].append(row)

    labels = topic_labels(p.topic_code for p in promises)

    documents = {m.id_id: first_source(found[m.id_id]) for m in shown}
    cards = source_cards(hashes=documents.values())

    out = []
    for m in shown:
        label = issuers.get(m.issuer_id)
        out.append(
            ManifestoRow(
                entity_id=m.id_id,
                public_id=m.id.public_id,
                found=found[m.id_id],
                issuer={
                    "id": label[0] if label else None,
                    "name": label[1] if label else None,
                    "kind": kinds.get(m.issuer_id),
                },
                election=elections.get(m.election_id),
                scope=scopes.get(m.scope_place_id) if m.scope_place_id else None,
                promises=by_manifesto[m.id_id],
                topic_labels=labels,
                source=cards.get(documents[m.id_id]),
            )
        )
    out.sort(key=_order)
    return out


def _order(row: ManifestoRow) -> tuple[Any, ...]:
    name = row.issuer["name"]
    text = (name.get("en") or next(iter(name.values()), "")) if isinstance(name, dict) else name
    year = row.election.election_year if row.election and row.election.election_year else 0
    return (str(text or "").casefold(), -year, row.public_id)


def get_manifesto(public_id: str) -> ManifestoRow:
    rows = manifesto_rows(list(manifesto_queryset().filter(id__public_id=public_id)))
    if not rows:
        raise not_found("manifesto")
    return rows[0]
