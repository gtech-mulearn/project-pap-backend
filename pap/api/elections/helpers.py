"""Election results, calculated when asked (no database views).

The votes and totals of a contest are claims on the contest and candidacy records. The
rules (the old candidacy_result and contest_result views):

- the vote share of a candidate is votes / (all candidates' votes + NOTA) * 100, 2 places;
- the position is the rank by votes (equal votes share a position);
- the winner is the official declaration (claim `result` = 'won'), never inferred from votes;
- the margin is the winner's votes minus the runner-up's (the best placed other candidate);
- turnout is votes polled * 100 / electors, 2 places.

The plain calculations come first so they can be tested without a database.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field
from decimal import ROUND_HALF_UP, Decimal, localcontext
from typing import Any
from uuid import UUID

from django.db.models import QuerySet

from pap.api.common.constants import ELECTION_CODE_PREFIX
from pap.api.common.facts import live, published_facts
from pap.api.common.filters import PeopleFilters
from pap.api.common.merged import kept_ids
from pap.api.common.refs import BODY_OF_PLACE, mark_shared_slugs
from pap.api.elections.constants import CENT
from pap.api.people.holdings import no_party
from pap.db.models import (
    Candidacy,
    Contest,
    ElectionCurrent,
    PartyCurrent,
    PersonCurrent,
    PlaceCurrent,
)
from pap.shared.constants import INDEPENDENT

# ---------------------------------------------------------------- plain calculations


def as_int(value: Any) -> int | None:
    """A claim value as a whole number (claims hold numbers or digit strings)."""
    if value is None or isinstance(value, bool):
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        try:
            return int(Decimal(str(value)))
        except ArithmeticError:
            return None


def percent(part: int | None, whole: int | None) -> Decimal | None:
    """part * 100 / whole, rounded to 2 places (half up); None when it cannot be worked out."""
    if part is None or not whole:
        return None
    with localcontext() as ctx:
        ctx.prec = 40
        return (Decimal(part) * 100 / Decimal(whole)).quantize(CENT, rounding=ROUND_HALF_UP)


def vote_order(votes: Sequence[int | None]) -> list[int]:
    """Indexes of the candidates, most votes first (a missing count sorts last)."""
    return sorted(range(len(votes)), key=lambda i: (votes[i] is None, -(votes[i] or 0)))


def positions(sorted_votes: Sequence[int | None]) -> list[int | None]:
    """SQL rank(): equal votes share a position and the next one skips (1, 1, 3). A candidate
    whose votes are not recorded has no position."""
    out: list[int | None] = []
    for i, v in enumerate(sorted_votes):
        tied = i > 0 and v == sorted_votes[i - 1]
        out.append(None if v is None else out[-1] if tied else i + 1)
    return out


def candidate_votes(facts: dict[str, Any]) -> int | None:
    """A candidate's votes: the total as printed, else EVM + postal (worked out, not stored)."""
    stated = as_int(facts.get("votes_total"))
    if stated is not None:
        return stated
    evm, postal = as_int(facts.get("votes_evm")), as_int(facts.get("votes_postal"))
    return evm + postal if evm is not None and postal is not None else None


def declared_results(results: Sequence[Any]) -> list[bool | None]:
    """Whether each candidate won, from the recorded results ("won", "lost" or nothing).

    With nothing recorded for a candidate, False needs a recorded winner in the same contest;
    without one the answer is None (not recorded), never "did not win"."""
    has_winner = "won" in results
    return [r == "won" if has_winner or r in ("won", "lost") else None for r in results]


def votes_total(votes: Sequence[int | None]) -> int | None:
    """Sum of the known counts; None when no candidate has one."""
    known = [v for v in votes if v is not None]
    return sum(known) if known else None


def margin_votes(sorted_votes: Sequence[int | None], winner_index: int | None) -> int | None:
    """The winner's votes minus those of the best placed other candidate.

    None when any count is missing (that candidate may be the runner-up), and when another
    candidate has more votes than the declared winner (the figures contradict each other)."""
    if winner_index is None or len(sorted_votes) < 2:
        return None
    first = sorted_votes[winner_index]
    others = [v for i, v in enumerate(sorted_votes) if i != winner_index]
    known = [v for v in others if v is not None]
    if first is None or len(known) < len(others) or first < max(known):
        return None
    return first - max(known)


@dataclass
class ContestFigures:
    """The worked-out numbers of one contest, candidates in vote order."""

    order: list[int]
    positions: list[int | None]
    shares: list[Decimal | None]
    valid_votes_calculated: int | None
    turnout_pct: Decimal | None
    margin_votes: int | None
    margin_pct_points: Decimal | None


def contest_figures(
    votes: Sequence[int | None],
    declared: Sequence[bool | None],
    nota: int | None,
    electors: int | None,
    polled: int | None,
) -> ContestFigures:
    """All shares, positions, margin and turnout of a contest (inputs in any order)."""
    order = vote_order(votes)
    sorted_votes = [votes[i] for i in order]
    calculated = votes_total(votes)
    with_nota = (nota or 0) + (calculated or 0)
    winner = next((n for n, i in enumerate(order) if declared[i]), None)
    margin = margin_votes(sorted_votes, winner)
    return ContestFigures(
        order=order,
        positions=positions(sorted_votes),
        shares=[percent(v, with_nota) for v in sorted_votes],
        valid_votes_calculated=calculated,
        turnout_pct=percent(polled, electors),
        margin_votes=margin,
        margin_pct_points=None
        if margin is None or calculated is None
        else percent(margin, calculated + (nota or 0)),
    )


# ---------------------------------------------------------------- reading the records


@dataclass
class CandidateRow:
    candidacy_id: str
    person: PersonCurrent | None
    name_on_ballot: str | None
    party: dict[str, Any]
    symbol: Any
    age_at_election: int | None
    evm_votes: int | None
    postal_votes: int | None
    votes: int | None
    vote_share_pct: Decimal | None
    position: int | None  # None: the votes are not recorded
    declared_winner: bool | None  # None: no result is recorded
    fact_refs: dict[str, Any]
    person_id: UUID | None = None


@dataclass
class ContestRow:
    contest_id: UUID
    public_id: str
    election: ElectionCurrent
    seat: PlaceCurrent
    electors: int | None
    votes_polled: int | None
    valid_votes: int | None
    valid_votes_calculated: int | None
    nota_votes: int | None
    rejected_votes: int | None
    tendered_votes: int | None
    turnout_pct: Decimal | None
    margin_votes: int | None
    margin_pct_points: Decimal | None
    fact_refs: dict[str, Any]
    candidates: list[CandidateRow] | None = field(default=None)


def contest_rows() -> QuerySet[Contest]:
    """Contests whose election and seat are published (and that are not withdrawn), with
    those rows loaded."""
    return live(
        Contest.objects.filter(
            election__election_current__isnull=False, seat__place_current__isnull=False
        )
    ).select_related("id", "election__election_current", f"seat__place_current__{BODY_OF_PLACE}")


def _party_value(party_id: Any, short_name: Any) -> dict[str, Any]:
    """The party of a candidacy from its claim: independent only when the source says so."""
    if party_id is None or party_id == INDEPENDENT:
        return no_party(party_id == INDEPENDENT)
    return {"id": str(party_id), "short_name": short_name}


def contest_results(contests: Sequence[Contest], with_candidates: bool) -> list[ContestRow]:
    """Worked-out results for the given contests (in the given order)."""
    if not contests:
        return []
    contest_ids = [c.id_id for c in contests]
    candidacies = list(
        live(Candidacy.objects.filter(contest_id__in=contest_ids))
        .select_related("id")
        .order_by("id_id")
    )
    found = published_facts([*contest_ids, *(c.id_id for c in candidacies)])
    # Only candidacies with a published field take part (as in the old entity_fact join).
    by_contest: dict[UUID, list[Candidacy]] = {}
    for cd in candidacies:
        if cd.id_id in found:
            by_contest.setdefault(cd.contest_id, []).append(cd)
    persons: dict[UUID, PersonCurrent] = {}
    parties: dict[str, PartyCurrent] = {}
    # A candidacy keeps the person ID it was loaded with; a merged duplicate reads as the
    # person who was kept.
    kept: dict[UUID, UUID] = {}
    if with_candidates:
        loaded = {cd.person_id for cs in by_contest.values() for cd in cs}
        kept = kept_ids(loaded)
        persons = {
            p.entity_id: p
            for p in PersonCurrent.objects.filter(
                entity_id__in={kept.get(pid, pid) for pid in loaded}
            )
        }
        mark_shared_slugs(persons.values())
        parties = {p.public_id: p for p in PartyCurrent.objects.all()}

    out: list[ContestRow] = []
    for contest in contests:
        own = found.get(contest.id_id)
        facts = own.facts if own else {}
        refs = own.refs if own else {}
        cds = by_contest.get(contest.id_id, [])
        cd_facts = [found[cd.id_id].facts for cd in cds]
        votes = [candidate_votes(f) for f in cd_facts]
        declared = declared_results([f.get("result") for f in cd_facts])
        nota = as_int(facts.get("nota_votes"))
        electors = as_int(facts.get("electors"))
        polled = as_int(facts.get("total_votes_polled"))
        fig = contest_figures(votes, declared, nota, electors, polled)
        row = ContestRow(
            contest_id=contest.id_id,
            public_id=contest.id.public_id,
            election=contest.election.election_current,
            seat=contest.seat.place_current,
            electors=electors,
            votes_polled=polled,
            valid_votes=as_int(facts.get("valid_votes")),
            valid_votes_calculated=fig.valid_votes_calculated,
            nota_votes=nota,
            rejected_votes=as_int(facts.get("rejected_votes")),
            tendered_votes=as_int(facts.get("tendered_votes")),
            turnout_pct=fig.turnout_pct,
            margin_votes=fig.margin_votes,
            margin_pct_points=fig.margin_pct_points,
            fact_refs=refs,
        )
        if with_candidates:
            row.candidates = []
            for rank, i in enumerate(fig.order):
                cd = cds[i]
                item = found[cd.id_id]
                f = item.facts
                party_id = f.get("party_id")
                party = parties.get(str(party_id)) if party_id is not None else None
                name, symbol = f.get("name_on_ballot"), f.get("symbol.en")
                row.candidates.append(
                    CandidateRow(
                        candidacy_id=cd.id.public_id,
                        person=persons.get(kept.get(cd.person_id, cd.person_id)),
                        person_id=kept.get(cd.person_id, cd.person_id),
                        name_on_ballot=None if name is None else str(name),
                        party=_party_value(party_id, party.short_name if party else None),
                        symbol=None if symbol is None else str(symbol),
                        age_at_election=as_int(f.get("age_at_election")),
                        evm_votes=as_int(f.get("votes_evm")),
                        postal_votes=as_int(f.get("votes_postal")),
                        votes=votes[i],
                        vote_share_pct=fig.shares[rank],
                        position=fig.positions[rank],
                        declared_winner=declared[i],
                        fact_refs=item.refs,
                    )
                )
        out.append(row)
    return out


def contest_list(
    election: str | None,
    place: str | None,
    year: int | None,
    filters: PeopleFilters | None = None,
) -> list[ContestRow]:
    """Contests, newest election first, then seat type and number; candidates are listed
    when asking for one seat or when only one contest is found. `filters` adds the shared
    election type, year/tenure range (election years inside the range) and several seats
    (`filters.places`, a contest on any of them; a seat ID matches exactly, as `place`)."""
    seats = [*([place] if place else []), *(filters.places if filters else ())]
    rows = contest_rows()
    if election:
        rows = rows.filter(election__election_current__public_id=election)
    if seats:
        rows = rows.filter(seat__place_current__public_id__in=seats)
    if year:
        rows = rows.filter(election__election_current__election_year=year)
    if filters is not None:
        if filters.election_type:
            prefix = ELECTION_CODE_PREFIX[filters.election_type]
            rows = rows.filter(election__election_current__election_type_code__startswith=prefix)
        if filters.period is not None:
            rows = rows.filter(
                election__election_current__election_year__gte=filters.period[0],
                election__election_current__election_year__lte=filters.period[1],
            )
    rows = rows.order_by(
        "-election__election_current__election_year",
        "-seat__place_current__seat_type_code",
        "seat__place_current__eci_number",
        "id__public_id",
    )
    contests = list(rows)
    # candidates when asking for exactly one seat (as before), or when one contest is found
    return contest_results(contests, with_candidates=len(set(seats)) == 1 or len(contests) == 1)
