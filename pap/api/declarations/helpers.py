"""Candidate declarations (ECI Form 26 affidavits), read with the ORM.

An affidavit belongs to one candidacy (a person standing in one contest). Its header is in
affidavit_current; its lines (education, assets, liabilities, criminal cases) are claims on
line records. Totals are worked out when asked and never stored (rule 5):

- assets are summed by kind (movable, immovable) over the lines that are not subtotals;
- liabilities are summed over every line;
- a total is None when the affidavit has no line of that kind (unknown, never zero).

Criminal cases are shown only as declared in the affidavit. A court status check, when the
team made one, is shown beside the declared status and never replaces it.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from datetime import date
from typing import Any
from uuid import UUID

from django.db.models import QuerySet

from pap.api.common.facts import EntityFacts, live, published_facts
from pap.api.common.merged import ids_of, kept_ids
from pap.api.common.refs import mark_shared_slugs
from pap.api.elections.helpers import CandidateRow, ContestRow, contest_results, contest_rows
from pap.db.models import (
    AffidavitAsset,
    AffidavitCase,
    AffidavitCurrent,
    AffidavitEducation,
    AffidavitLiability,
    Candidacy,
    PersonCurrent,
)
from pap.util.response import not_found

MOVABLE = "movable"
IMMOVABLE = "immovable"


@dataclass
class Line:
    """One line of an affidavit with its published fields."""

    public_id: str
    found: EntityFacts | None

    def get(self, key: str) -> Any:
        return None if self.found is None else self.found.facts.get(key)


@dataclass
class Declaration:
    """An affidavit with the contest it was filed for and its lines."""

    current: AffidavitCurrent
    found: EntityFacts | None
    person: PersonCurrent | None
    contest: ContestRow | None
    candidate: CandidateRow | None
    education: list[Line] = field(default_factory=list)
    assets: list[Line] = field(default_factory=list)
    liabilities: list[Line] = field(default_factory=list)
    cases: list[Line] = field(default_factory=list)

    @property
    def filed_on(self) -> date | None:
        return self.current.filed_on

    def totals(self) -> dict[str, Any]:
        return money_totals(self.assets, self.liabilities)


def _amount(line: Line) -> int | None:
    value = line.get("amount_paise")
    return int(value) if isinstance(value, int | float) else None


def _sum(values: Iterable[int | None]) -> int | None:
    known = [v for v in values if v is not None]
    return sum(known) if known else None


def money_totals(assets: Sequence[Line], liabilities: Sequence[Line]) -> dict[str, Any]:
    """Assets by kind and liabilities, summed from the lines (subtotal lines are skipped so
    nothing is counted twice). None means no line of that kind is on record."""
    counted = [a for a in assets if a.get("is_subtotal") is not True]
    movable = _sum(_amount(a) for a in counted if a.get("asset_kind_code") == MOVABLE)
    immovable = _sum(_amount(a) for a in counted if a.get("asset_kind_code") == IMMOVABLE)
    return {
        "movable_paise": movable,
        "immovable_paise": immovable,
        "assets_paise": _sum([movable, immovable]),
        "liabilities_paise": _sum(_amount(x) for x in liabilities),
    }


def affidavit_queryset() -> QuerySet[AffidavitCurrent]:
    """Published affidavits, newest filing first."""
    return AffidavitCurrent.objects.order_by("-filed_on", "public_id")


def affidavits_of(person: PersonCurrent) -> QuerySet[AffidavitCurrent]:
    candidacies = Candidacy.objects.filter(person_id__in=ids_of(person)).values("id_id")
    return affidavit_queryset().filter(candidacy_id__in=candidacies)


def get_affidavit(public_id: str) -> Declaration:
    found = affidavit_queryset().filter(public_id=public_id).first()
    if found is None:
        raise not_found("affidavit")
    return declarations([found], with_lines=True)[0]


def declarations(
    rows: Sequence[AffidavitCurrent], with_lines: bool, contests: Iterable[ContestRow] = ()
) -> list[Declaration]:
    """Worked-out declarations for the given affidavits (in the given order).

    The lines are always read, because the totals come from them; `with_lines` only says
    whether education and cases are needed too. `contests` are rows with their candidates
    that the caller has already; the others are read."""
    if not rows:
        return []
    ids = [r.entity_id for r in rows]
    line_models: list[tuple[str, Any]] = [
        ("assets", AffidavitAsset),
        ("liabilities", AffidavitLiability),
    ]
    if with_lines:
        line_models += [("education", AffidavitEducation), ("cases", AffidavitCase)]
    lines: dict[str, dict[UUID, list[tuple[UUID, str]]]] = {}
    line_ids: list[UUID] = []
    for name, model in line_models:
        by_affidavit: dict[UUID, list[tuple[UUID, str]]] = defaultdict(list)
        for line_id, affidavit_id, public_id in (
            live(model.objects.filter(affidavit_id__in=ids))
            .order_by("id__public_id")
            .values_list("id_id", "affidavit_id", "id__public_id")
        ):
            by_affidavit[affidavit_id].append((line_id, public_id))
            line_ids.append(line_id)
        lines[name] = by_affidavit
    found = published_facts([*ids, *line_ids])

    candidacies = {
        c.id_id: c
        for c in Candidacy.objects.filter(
            id_id__in={r.candidacy_id for r in rows if r.candidacy_id}
        )
    }
    # A candidacy keeps the person ID it was loaded with; a merged duplicate reads as the
    # person who was kept.
    kept = kept_ids(c.person_id for c in candidacies.values())

    def person_of(candidacy: Candidacy) -> UUID:
        return kept.get(candidacy.person_id, candidacy.person_id)

    persons = {
        p.entity_id: p
        for p in PersonCurrent.objects.filter(
            entity_id__in={person_of(c) for c in candidacies.values()}
        )
    }
    mark_shared_slugs(persons.values())
    known = {row.contest_id: row for row in contests}
    missing = {c.contest_id for c in candidacies.values()} - set(known)
    if missing:
        rest = list(contest_rows().filter(id__in=missing))
        known |= {row.contest_id: row for row in contest_results(rest, with_candidates=True)}

    out: list[Declaration] = []
    for row in rows:
        candidacy = candidacies.get(row.candidacy_id) if row.candidacy_id else None
        contest = known.get(candidacy.contest_id) if candidacy else None
        candidate = None
        if contest is not None and candidacy is not None:
            candidate = next(
                (c for c in contest.candidates or [] if c.person_id == person_of(candidacy)), None
            )
        item = Declaration(
            current=row,
            found=found.get(row.entity_id),
            person=persons.get(person_of(candidacy)) if candidacy else None,
            contest=contest,
            candidate=candidate,
        )
        for name in lines:
            setattr(
                item,
                name,
                [Line(pid, found.get(lid)) for lid, pid in lines[name].get(row.entity_id, [])],
            )
        out.append(item)
    return out
