"""The manifestos a person stood on.

One rule for every candidate (rule 9): for each election the person contested, the
manifesto issued for that election by the party on the person's candidacy, or by a front
that party belonged to on counting day; plus any manifesto the person issued themself.
These are the party's or front's promises, not the person's own: each carries `via` so the
site can say so. Nothing is inferred beyond the recorded candidacy and the dated front
membership.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from uuid import UUID

from django.utils import timezone

from pap.api.common.fronts import fronts_of
from pap.api.common.merged import merged_ids
from pap.api.manifestos.helpers import ManifestoRow, manifesto_queryset, manifesto_rows
from pap.db.models import PartyCurrent, PersonCurrent

VIA_OWN = "own"  # the person issued it
VIA_PARTY = "party"  # the party on the person's candidacy issued it
VIA_FRONT = "front"  # a front that party belonged to issued it


@dataclass
class StoodOn:
    """One manifesto linked to a person, and how."""

    manifesto: ManifestoRow
    via: str
    party: PartyCurrent | None = None
    front: PartyCurrent | None = None
    contests: list[str] = field(default_factory=list)


@dataclass
class _Link:
    via: str
    party_id: UUID | None = None
    front_id: UUID | None = None
    contests: list[str] = field(default_factory=list)


def _links(person: PersonCurrent) -> dict[UUID, _Link]:
    """{manifesto entity id: how it links}, before the published check."""
    # Imported here: people.helpers imports this module's callers.
    from pap.api.people.helpers import elections_of

    ids = merged_ids(person.entity_id)
    links: dict[UUID, _Link] = {
        m.id_id: _Link(VIA_OWN) for m in manifesto_queryset().filter(issuer_id__in=ids)
    }
    parties = {p.public_id: p for p in PartyCurrent.objects.all()}
    for row in elections_of(person):
        party = parties.get(row.candidate.party.get("id") or "")
        election = row.contest.election
        if party is None:
            continue
        day = election.count_on or (
            date(election.election_year, 1, 1) if election.election_year else timezone.localdate()
        )
        fronts = fronts_of(party.entity_id, day)
        issuers = {party.entity_id, *fronts}
        for m in manifesto_queryset().filter(election_id=election.entity_id, issuer_id__in=issuers):
            link = links.get(m.id_id)
            if link is None:
                by_party = m.issuer_id == party.entity_id
                link = _Link(
                    VIA_PARTY if by_party else VIA_FRONT,
                    party_id=party.entity_id,
                    front_id=None if by_party else m.issuer_id,
                )
                links[m.id_id] = link
            if row.contest.public_id not in link.contests:
                link.contests.append(row.contest.public_id)
    return links


def stood_on(person: PersonCurrent) -> list[StoodOn]:
    """The published manifestos linked to a person, newest election first."""
    links = _links(person)
    if not links:
        return []
    rows = manifesto_rows(list(manifesto_queryset().filter(id_id__in=list(links))))
    wanted = {i for link in links.values() for i in (link.party_id, link.front_id) if i}
    parties = {p.entity_id: p for p in PartyCurrent.objects.filter(entity_id__in=wanted)}
    out = []
    for row in rows:
        link = links[row.entity_id]
        out.append(
            StoodOn(
                manifesto=row,
                via=link.via,
                party=parties.get(link.party_id) if link.party_id else None,
                front=parties.get(link.front_id) if link.front_id else None,
                contests=link.contests,
            )
        )
    out.sort(
        key=lambda s: (
            -(s.manifesto.election.election_year or 0) if s.manifesto.election else 0,
            s.manifesto.public_id,
        )
    )
    return out


def stood_on_ids(person: PersonCurrent) -> set[UUID]:
    """Entity ids of the manifestos linked to a person (published or not; callers that show
    them filter through manifesto_rows)."""
    return set(_links(person))


def manifesto_ids_for(person_public_id: str) -> set[UUID]:
    """The linked manifestos of a person by public ID (404 for an unknown person)."""
    from pap.api.people.helpers import get_person

    return stood_on_ids(get_person(person_public_id))
