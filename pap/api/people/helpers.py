"""Reading people: who is in office, and the elections a person stood in."""

from __future__ import annotations

from dataclasses import dataclass

from django.db.models import F, QuerySet
from django.db.models.fields.json import KeyTextTransform
from django.db.models.functions import Coalesce

from pap.api.common.constants import (
    COVERAGE_AVAILABLE,
    COVERAGE_NOT_ADDED,
    LEVEL_BY_ROLE,
    STRIP_LEVELS,
)
from pap.api.common.filters import PeopleFilters, filter_terms
from pap.api.elections.helpers import CandidateRow, ContestRow, contest_results, contest_rows
from pap.api.people.holdings import (
    Holding,
    current_holding_rows,
    holding_rows,
    holdings,
    level_rank,
)
from pap.api.places.helpers import descendant_ids_of_all
from pap.db.models import (
    AffidavitCurrent,
    Candidacy,
    Manifesto,
    OfficeTermCurrent,
    PersonCurrent,
    PromiseCurrent,
    WorkCurrent,
)
from pap.shared.constants import INDEPENDENT
from pap.util.response import not_found


def get_person(public_id: str) -> PersonCurrent:
    person = PersonCurrent.objects.filter(public_id=public_id).first()
    if person is None:
        raise not_found("person")
    return person


def roles_of(levels: tuple[str, ...]) -> list[str]:
    """The post roles that belong to the given levels."""
    return [role for role, level in LEVEL_BY_ROLE.items() if level in levels]


def office_rows_of(person: PersonCurrent) -> list[Holding]:
    """Every office term of a person: current ones first, then newest term first."""
    rows = holding_rows().filter(person_id=person.entity_id)
    return holdings(
        rows.order_by(
            F("is_current").desc(),
            F("legislature_term__legislature_term__term_key").desc(nulls_first=True),
            "entity_id",
        )
    )


def directory_rows(
    level: str | None,
    party: str | None,
    place: str | None,
    filters: PeopleFilters | None = None,
) -> QuerySet[OfficeTermCurrent]:
    """The people in office now (MP, MLA, head of a local body, ward member), in the
    directory's order: level, then local body (or place) name, ward number, person name.

    With a year or tenure in `filters` it lists everyone who held office in that period
    (past terms too, newest term first within a person). `place` is one place ID; the
    shared `filters.places` may hold several (a row in any of them matches)."""
    f = filters or PeopleFilters()
    places = (place, *f.places) if place else f.places
    base = holding_rows() if f.wants_history else current_holding_rows()
    rows = filter_terms(base, f).filter(post__post__role_code__in=roles_of(STRIP_LEVELS))
    if level:
        rows = rows.filter(post__post__role_code__in=roles_of((level,)))
    if party == INDEPENDENT:
        rows = rows.filter(party__party_current__isnull=True)
    elif party:
        rows = rows.filter(party__party_current__public_id=party)
    if places:
        rows = rows.filter(place_id__in=descendant_ids_of_all(places))
    return rows.select_related("place__place_current__local_body__place_current").order_by(
        level_rank(),
        Coalesce(
            KeyTextTransform("en", "place__place_current__local_body__place_current__name"),
            KeyTextTransform("en", "place__place_current__name"),
        ),
        "place__place_current__ward_number",
        KeyTextTransform("en", "person__person_current__name"),
        F("legislature_term__legislature_term__term_key").desc(nulls_last=True),
        "entity_id",
    )


@dataclass
class PersonElection:
    """One candidacy of a person with the contest it was in."""

    contest: ContestRow
    candidate: CandidateRow


def person_coverage(person: PersonCurrent) -> dict[str, str]:
    """Which kinds of record exist for the person yet, read from the tables when asked.

    Works are those the person proposed; promises are those in a manifesto the person issued.
    Affidavits are those filed for any of the person's candidacies.
    """
    has_works = WorkCurrent.objects.filter(proposed_by_person_id=person.entity_id).exists()
    has_promises = PromiseCurrent.objects.filter(
        manifesto_id__in=Manifesto.objects.filter(issuer_id=person.entity_id).values("id")
    ).exists()
    has_affidavits = AffidavitCurrent.objects.filter(
        candidacy_id__in=Candidacy.objects.filter(person_id=person.entity_id).values("id")
    ).exists()
    return {
        "affidavits": COVERAGE_AVAILABLE if has_affidavits else COVERAGE_NOT_ADDED,
        "promises": COVERAGE_AVAILABLE if has_promises else COVERAGE_NOT_ADDED,
        "works": COVERAGE_AVAILABLE if has_works else COVERAGE_NOT_ADDED,
    }


def elections_of(person: PersonCurrent) -> list[PersonElection]:
    """The contests a person stood in, newest election first, with their result."""
    contest_ids = set(
        Candidacy.objects.filter(person_id=person.entity_id).values_list("contest_id", flat=True)
    )
    contests = list(
        contest_rows()
        .filter(id__in=contest_ids)
        .order_by("-election__election_current__election_year", "id__public_id")
    )
    out: list[PersonElection] = []
    for row in contest_results(contests, with_candidates=True):
        for candidate in row.candidates or []:
            if candidate.person_id == person.entity_id:
                out.append(PersonElection(row, candidate))
    return out
