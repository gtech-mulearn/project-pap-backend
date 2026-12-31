"""Reading people: who is in office, and the elections a person stood in."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any
from uuid import UUID

from django.db.models import F, QuerySet
from django.db.models.fields.json import KeyTextTransform
from django.db.models.functions import Coalesce

from pap.api.common.claims import source_cards
from pap.api.common.constants import (
    COVERAGE_AVAILABLE,
    COVERAGE_NOT_ADDED,
    LEVEL_BY_ROLE,
    STRIP_LEVELS,
)
from pap.api.common.facts import live, published_facts
from pap.api.common.filters import PeopleFilters, filter_terms
from pap.api.common.merged import ids_of, kept_id
from pap.api.common.once import once
from pap.api.elections.helpers import CandidateRow, ContestRow, contest_results, contest_rows
from pap.api.people.holdings import (
    DECLARED_INDEPENDENT,
    Holding,
    current_holding_rows,
    holding_rows,
    holdings,
    level_rank,
)
from pap.api.people.manifestos import stood_on
from pap.api.places.helpers import descendant_ids_of_all
from pap.db.models import (
    AffidavitCurrent,
    Candidacy,
    Claim,
    Entity,
    OfficeTermCurrent,
    PersonCurrent,
    PersonLink,
    PersonRedirect,
    PromiseCurrent,
    WorkCurrent,
)
from pap.shared.constants import INDEPENDENT
from pap.util.response import ApiError, not_found

PERSON_PREFIX = "pap-person:"
# A shared slug's error lists at most this many people.
SHARED_SLUG_LIMIT = 20


def get_person(public_id: str) -> PersonCurrent:
    """The person with this public ID. A retired ID (the person was merged into another)
    answers with the kept person, whose own `id` the site redirects to.

    A key that is not a person ID is read as a slug: one person with that slug answers as
    that person; two or more answer 409 `shared_slug` with their IDs, so a site can link
    each by ID instead of fetching the whole directory to find out."""
    person = PersonCurrent.objects.filter(public_id=public_id).first()
    if person is None and public_id.startswith(PERSON_PREFIX):
        retired = Entity.objects.filter(public_id=public_id, entity_type_code="person").first()
        kept = kept_id(retired.id) if retired else None
        person = PersonCurrent.objects.filter(entity_id=kept).first() if kept else None
    elif person is None:
        person = _person_by_slug(public_id)
    if person is None:
        raise not_found("person")
    return person


def _person_by_slug(slug: str) -> PersonCurrent | None:
    retired = PersonRedirect.objects.values("retired_person_id")
    rows = list(
        PersonCurrent.objects.filter(slug=slug)
        .exclude(entity_id__in=retired)
        .order_by("public_id")[:SHARED_SLUG_LIMIT]
    )
    if len(rows) > 1:
        raise ApiError(
            409,
            "shared_slug",
            "More than one person has this slug. Use one of their IDs.",
            {"people": [{"id": r.public_id, "name": r.name} for r in rows]},
        )
    return rows[0] if rows else None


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
        rows = rows.filter(DECLARED_INDEPENDENT)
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

    Works are those the person proposed; promises are those in a manifesto the person stood
    on (pap/api/people/manifestos.py: their own, their party's or their front's) that is
    published. Affidavits are those filed for any of the person's candidacies.
    """
    ids = ids_of(person)
    has_works = WorkCurrent.objects.filter(proposed_by_person_id__in=ids).exists()
    shown = {row.manifesto.entity_id for row in stood_on(person)}
    # A withdrawn manifesto goes with its promises, so their rows are already gone.
    has_promises = bool(shown) and PromiseCurrent.objects.filter(manifesto_id__in=shown).exists()
    has_affidavits = AffidavitCurrent.objects.filter(
        candidacy_id__in=Candidacy.objects.filter(person_id__in=ids).values("id")
    ).exists()
    return {
        "affidavits": COVERAGE_AVAILABLE if has_affidavits else COVERAGE_NOT_ADDED,
        "promises": COVERAGE_AVAILABLE if has_promises else COVERAGE_NOT_ADDED,
        "works": COVERAGE_AVAILABLE if has_works else COVERAGE_NOT_ADDED,
    }


def elections_of(person: PersonCurrent) -> list[PersonElection]:
    """The contests a person stood in, newest election first, with their result. Several parts
    of the person page need them, so they are worked out once for each person read."""
    return once(person, "elections_of", lambda: _elections_of(person))


def _elections_of(person: PersonCurrent) -> list[PersonElection]:
    contest_ids = set(
        Candidacy.objects.filter(person_id__in=ids_of(person)).values_list("contest_id", flat=True)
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


@dataclass
class ProfileLink:
    kind: str
    url: str
    ref: dict[str, Any] | None


def profile_links(person: PersonCurrent) -> list[ProfileLink]:
    """The person's public profile pages that cite a publishable source, by kind then URL.
    Only web links (http or https) are shown; nothing else about contact is kept."""
    links = list(PersonLink.objects.filter(person_id__in=ids_of(person)))
    found = published_facts(link.id_id for link in links)
    out = []
    for link in links:
        own = found.get(link.id_id)
        url = own.facts.get("url") if own else None
        if not isinstance(url, str) or not url.lower().startswith(("https://", "http://")):
            continue
        out.append(ProfileLink(link.link_kind_code, url, own.refs.get("url") if own else None))
    out.sort(key=lambda link: (link.kind, link.url))
    return out


def person_sources(person: PersonCurrent) -> list[dict[str, Any]]:
    """Every publishable document cited by the person's record, offices, candidacies,
    affidavits and profile links, newest document first."""
    people = ids_of(person)
    candidacies = live(Candidacy.objects.filter(person_id__in=people))
    ids: list[UUID] = list(people)
    ids += OfficeTermCurrent.objects.filter(person_id=person.entity_id).values_list(
        "entity_id", flat=True
    )
    ids += candidacies.values_list("id_id", flat=True)
    ids += AffidavitCurrent.objects.filter(
        candidacy_id__in=candidacies.values("id_id")
    ).values_list("entity_id", flat=True)
    ids += PersonLink.objects.filter(person_id__in=people).values_list("id_id", flat=True)
    source_ids = set(
        Claim.objects.filter(entity_id__in=ids, publishable=True).values_list(
            "source_record_id", flat=True
        )
    )
    cards = {c["id"]: c for c in source_cards(source_ids=source_ids).values()}
    return sorted(
        cards.values(),
        key=lambda c: (str(c["document_on"] or ""), c["id"] or ""),
        reverse=True,
    )
