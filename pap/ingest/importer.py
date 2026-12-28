"""Write a checked Batch: identities, claims and projections, in one transaction.

Only this module mints IDs or decides identity (rule: adapters never mint IDs).
Matching without a father's name is not possible (doc 8), so:
- a ward member is found again by the SEC member record number;
- a candidate is found again by election, seat and name as printed in the result;
- a sitting MLA/MP is the person who won that seat in that election (same document trail);
- nobody is merged across elections automatically. Same-name candidates in different
  elections are listed in the load report for the merge queue (P6).
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import Any
from uuid import UUID

from pap.ingest import ids, photos, text
from pap.ingest.constants import (
    AC_DELIMITATION,
    AC_TO_PC,
    AGE_TOLERANCE,
    ASSEMBLY_SEATS,
    BODY_POSTS,
    COUNCIL_TERM,
    CURRENCY,
    FUND_STAGE_FIELDS,
    LOK_SABHA_SEATS,
    MPLADS_NAME,
    MPLADS_SCHEME_CODE,
    MPLADS_SHORT_NAME,
    PC_DELIMITATION,
    REFERENCE_DIR,
    STATE,
    WARD_DELIMITATION,
    WARD_POSTS,
)
from pap.ingest.ledger import Ledger, SourceRow
from pap.ingest.photos import PhotoFile, find_photo
from pap.ingest.projector import Projector
from pap.ingest.workbooks import (
    ELECTIONS,
    Batch,
    Candidate,
    Cite,
    ElectionRef,
    LocalBodyRef,
    SourceDef,
    local_body_reference,
)
from pap.shared.constants import (
    INDEPENDENT,
    PLACE_ASSEMBLY,
    PLACE_LOCAL_BODY,
    PLACE_LOK_SABHA,
    ROLE_COUNCILLOR,
    ROLE_MLA,
    ROLE_MP,
    ROLE_WARD_MEMBER,
    SOURCE_KIND_COMMUNITY_DATA,
    SOURCE_KIND_OFFICIAL_DOCUMENT,
)
from pap.util.names import local_name_key

Refs = dict[str, Any]


@dataclass
class Report:
    stats: dict[str, int] = field(default_factory=dict)
    possible_same_person: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)


class Importer:
    def __init__(
        self,
        ledger: Ledger,
        batch: Batch,
        today: date | None = None,
        photos: dict[str, PhotoFile] | None = None,
        media_dir: Path | None = None,
    ) -> None:
        self.ledger = ledger
        self.batch = batch
        self.photos = photos or {}
        self.media_dir = media_dir
        self.sitting_people: dict[UUID, tuple[str, str]] = {}
        # Candidates seen in this batch by normalised name: (person, public id, year, age).
        self._candidates_by_name: dict[str, list[tuple[UUID, str, int, int | None]]] = {}
        self.today = today or date.today()
        self.sources: dict[str, SourceRow] = {}
        self.report = Report(notes=list(batch.notes))

    # ------------------------------------------------------------ entry point

    def run(self) -> Report:
        self.ledger.act_as("importer")
        for key, definition in self.batch.sources.items():
            self.sources[key] = self.ledger.source(definition, STATE)
            earlier = self.sources[key].tightened_claims
            if earlier is not None:
                self.report.notes.append(
                    f"source {key} is now link-only; {earlier} earlier claim(s) citing it were "
                    "stored as publishable and must be superseded before the next release"
                )
        if self.batch.candidates or self.batch.sitting:
            self._officials()
        if self.batch.ward_members:
            self._ward_members()
        if self.batch.mp_fund:
            self._mp_fund()
        if self.photos:
            self._portraits()
        self.report.stats = dict(self.ledger.stats)
        return self.report

    def _src(self, cite: Cite) -> SourceRow:
        return self.sources[cite.source_key]

    def _claims(
        self,
        entity_id: UUID,
        state: str,
        values: dict[str, Any],
        valid_from: date,
        cite: Cite,
        scope: UUID | None = None,
    ) -> Refs:
        refs: Refs = {}
        for key, value in values.items():
            if value is None:
                continue
            refs[key] = self.ledger.claim(
                entity_id, state, key, value, valid_from, self._src(cite), cite.locator, scope
            )
        return refs

    # ------------------------------------------------------------ places

    def _state_id(self, code: str) -> UUID:
        row = self.ledger.fetchone("SELECT id FROM entity WHERE public_id = %s", (ids.state(code),))
        if row is None:
            raise RuntimeError(f"state {code} missing: run bootstrap.sql")
        return UUID(str(row[0]))

    def seat(self, seat_type: str, number: int, cite: Cite, valid_from: date) -> tuple[UUID, str]:
        delimitation = PC_DELIMITATION if seat_type == "pc" else AC_DELIMITATION
        public_id = ids.constituency(STATE, seat_type, delimitation, number)
        entity_id = self.ledger.entity(public_id, "constituency", STATE)
        self.ledger.identity(
            "constituency",
            entity_id,
            {
                "state_code": STATE,
                "seat_type_code": seat_type,
                "eci_number": number,
                "delimitation_year": delimitation,
            },
        )
        name = (ASSEMBLY_SEATS if seat_type == "ac" else LOK_SABHA_SEATS)[number]
        refs = self._claims(entity_id, STATE, {"name.en": name}, valid_from, cite)
        parent = None
        if seat_type == "ac":
            parent = self.ledger.entity(
                ids.constituency(STATE, "pc", PC_DELIMITATION, AC_TO_PC[number]),
                "constituency",
                STATE,
            )
        self.ledger.upsert_current(
            "place_current",
            entity_id,
            public_id,
            STATE,
            {
                "place_type_code": PLACE_ASSEMBLY if seat_type == "ac" else PLACE_LOK_SABHA,
                "name": {"en": name},
                "slug": text.slug_of(name, public_id),
                "eci_number": number,
                "seat_type_code": seat_type,
                "delimitation_year": delimitation,
                "parent_pc_id": parent,
            },
            {"name": refs.get("name.en")},
        )
        Projector(self.ledger).rebuild(entity_id)
        return entity_id, public_id

    def local_body(self, body: LocalBodyRef, name_cite: Cite) -> tuple[UUID, str]:
        public_id = ids.local_body(STATE, body.type_code, body.lgd_code)
        entity_id = self.ledger.entity(public_id, "local_body", STATE)
        self.ledger.identity(
            "local_body",
            entity_id,
            {
                "state_code": STATE,
                "type_code": body.type_code,
                "lgd_code": body.lgd_code,
            },
        )
        refs = self._claims(entity_id, STATE, {"name.en": body.name_en}, self.today, name_cite)
        lgd_cite = Cite(f"lgd-{body.lgd_code}", {})
        if lgd_cite.source_key not in self.sources:
            definition = _lgd_source(body)
            self.sources[lgd_cite.source_key] = self.ledger.source(definition, STATE)
        refs |= self._claims(entity_id, STATE, {"lgd_code": body.lgd_code}, self.today, lgd_cite)
        self.ledger.upsert_current(
            "place_current",
            entity_id,
            public_id,
            STATE,
            {
                "place_type_code": PLACE_LOCAL_BODY,
                "name": {"en": body.name_en},
                "slug": text.slug_of(body.name_en.removesuffix(" Grama Panchayat"), public_id),
                "lgd_code": body.lgd_code,
                "local_body_type_code": body.type_code,
            },
            {"name": refs.get("name.en"), "lgd_code": refs.get("lgd_code")},
        )
        Projector(self.ledger).rebuild(entity_id)
        for number in body.assembly_seats:
            seat_public = ids.constituency(STATE, "ac", AC_DELIMITATION, number)
            row = self.ledger.fetchone("SELECT id FROM entity WHERE public_id = %s", (seat_public,))
            if row is None:
                raise RuntimeError("Load the MP and MLA workbook first: Assembly seats are missing")
            overlap_public = ids.overlap(public_id, seat_public)
            overlap_id = self.ledger.entity(overlap_public, "place_overlap", STATE)
            self.ledger.identity(
                "place_overlap",
                overlap_id,
                {
                    "state_code": STATE,
                    "place_id": entity_id,
                    "assembly_seat_id": row[0],
                    "mapping_key": f"delimitation-{AC_DELIMITATION}",
                },
            )
        return entity_id, public_id

    def ward(
        self, body_id: UUID, body_public: str, body: LocalBodyRef, number: int, cite: Cite
    ) -> tuple[UUID, str]:
        public_id = ids.ward(body_public, WARD_DELIMITATION, number)
        entity_id = self.ledger.entity(public_id, "ward", STATE)
        self.ledger.identity(
            "ward",
            entity_id,
            {
                "state_code": STATE,
                "local_body_id": body_id,
                "delimitation_year": WARD_DELIMITATION,
                "ward_number": number,
            },
        )
        refs = self._claims(entity_id, STATE, {"ward_number": number}, self.today, cite)
        self.ledger.upsert_current(
            "place_current",
            entity_id,
            public_id,
            STATE,
            {
                "place_type_code": "ward",
                "ward_number": number,
                "delimitation_year": WARD_DELIMITATION,
                "local_body_id": body_id,
                "local_body_type_code": body.type_code,
                "slug": f"ward-{number}",
            },
            {"ward_number": refs.get("ward_number")},
        )
        Projector(self.ledger).rebuild(entity_id)
        return entity_id, public_id

    # ------------------------------------------------------------ parties

    def party(self, label: str | None, cite: Cite, valid_from: date) -> tuple[UUID, str] | None:
        """The party row a sheet label names; None for an independent or a blank cell."""
        if label is None or label == INDEPENDENT:
            return None
        public_id = ids.party(text.code(label))
        entity_id = self.ledger.entity(public_id, "party", "in")
        self.ledger.identity("party", entity_id, {"state_code": "in"})
        existing = self.ledger.fetchone(
            "SELECT 1 FROM claim WHERE state_code = 'in' AND entity_id = %s "
            "AND field_key = 'short_name.en'",
            (entity_id,),
        )
        if existing is None:
            # The abbreviation as printed in the cited document. Full names need the
            # ECI list of political parties (not loaded yet).
            refs = self._claims(entity_id, "in", {"short_name.en": label}, valid_from, cite)
            self.ledger.upsert_current(
                "party_current",
                entity_id,
                public_id,
                "in",
                {
                    "name": {"en": label},
                    "short_name": {"en": label},
                    "slug": text.slug_of(label, public_id),
                },
                {"short_name": refs.get("short_name.en"), "name": refs.get("short_name.en")},
            )
            Projector(self.ledger).rebuild(entity_id)
        return entity_id, public_id

    # ------------------------------------------------------------ people

    def person_projection(self, person_id: UUID, public_id: str) -> None:
        """person_current from the claims shown (the shared projector)."""
        Projector(self.ledger).rebuild(person_id)

    def candidate_person(
        self, election: ElectionRef, candidate: Candidate, contest_public: str
    ) -> tuple[UUID, str]:
        person_id, public_id = self._match_candidate(election, candidate, contest_public)
        name_key = text.normalise_key(text.person_name(candidate.name))
        self._candidates_by_name.setdefault(name_key, []).append(
            (person_id, public_id, election.year, candidate.age)
        )
        return person_id, public_id

    def _public_id(self, entity_id: UUID) -> str:
        row = self.ledger.fetch_required("SELECT public_id FROM entity WHERE id = %s", (entity_id,))
        return str(row[0])

    def _match_candidate(
        self, election: ElectionRef, candidate: Candidate, contest_public: str
    ) -> tuple[UUID, str]:
        """The person a result row belongs to: an existing one, or a newly minted one.

        Rule 3 (one row per real person) and the matching rule: the same name, an age that
        fits the years between the elections, and the same district (every seat loaded is
        in Ernakulam district). Father's name is not in the workbook. Anything weaker is
        left unmerged and goes to the report of possible duplicates.
        """
        seat = f"{election.seat_type}-{candidate.seat_number}"
        name_key = text.normalise_key(text.person_name(candidate.name))
        # Ballot names carry titles that differ between elections ("Adv.v.d.satheesan" in
        # 2026, "V.D. SATHEESAN" in 2021), so the key drops them. Rows loaded before that
        # change were keyed on the raw ballot name: look for those in this contest too.
        key = f"{seat}:{name_key}"
        raw_key = f"{seat}:{text.normalise_key(candidate.name)}"
        found = self.ledger.find_external(
            STATE, "eci_result_row", key, scope=contest_public
        ) or self.ledger.find_external(STATE, "eci_result_row", raw_key, scope=contest_public)
        if found:
            return found, self._public_id(found)

        # 1. The same name in the same seat at another election. If several rows already
        #    hold the key we cannot tell which is right, so a new row is minted.
        earlier = self.ledger.find_external_everywhere(STATE, "eci_result_row", key)
        if len(earlier) == 1:
            self.ledger.external_id(earlier[0], STATE, "eci_result_row", key, scope=contest_public)
            return earlier[0], self._public_id(earlier[0])

        # 2. A full name (two words or more) seen earlier in this batch in another seat, with
        #    ages that fit the years between the two elections (within 2).
        if candidate.age is not None and len(name_key.split()) >= 2:
            fits = [
                (pid, pub)
                for pid, pub, year, age in self._candidates_by_name.get(name_key, [])
                if age is not None
                and abs((candidate.age - age) - (election.year - year)) <= AGE_TOLERANCE
            ]
            if len({pid for pid, _ in fits}) == 1:
                person_id, public_id = fits[0]
                self.ledger.external_id(
                    person_id, STATE, "eci_result_row", key, scope=contest_public
                )
                return person_id, public_id

        person_id, public_id = self.ledger.mint_person(STATE)
        self.ledger.external_id(person_id, STATE, "eci_result_row", key, scope=contest_public)
        return person_id, public_id

    # ------------------------------------------------------------ elections

    def election(self, election: ElectionRef, cite: Cite) -> tuple[UUID, str]:
        public_id = ids.election(
            election.authority, election.state_code, election.poll_month, election.kind
        )
        entity_id = self.ledger.entity(public_id, "election", election.state_code)
        self.ledger.identity(
            "election",
            entity_id,
            {
                "state_code": election.state_code,
                "authority_code": election.authority,
                "election_type_code": election.type_code,
            },
        )
        self.ledger.upsert_current(
            "election_current",
            entity_id,
            public_id,
            election.state_code,
            {
                "name": {"en": election.name_en},
                "authority_code": election.authority,
                "election_type_code": election.type_code,
                "election_year": election.year,
                "count_on": election.result_on,
            },
            {},
        )
        Projector(self.ledger).rebuild(entity_id)
        return entity_id, public_id

    def legislature(self, election: ElectionRef) -> UUID | None:
        if election.term_label is None:
            return None
        body_state = "in" if election.body_code == "lok_sabha" else STATE
        body_place = ids.state(body_state)
        term_key = str(election.term_year or election.year)
        public_id = ids.legislature_term(body_place, election.body_code, term_key)
        entity_id = self.ledger.entity(public_id, "legislature_term", body_state)
        self.ledger.identity(
            "legislature_term",
            entity_id,
            {
                "state_code": body_state,
                "body_code": election.body_code,
                "body_place_id": self._state_id(body_state),
                "term_key": term_key,
            },
        )
        return entity_id

    def _officials(self) -> None:
        batch = self.batch
        first_cite: dict[str, Cite] = {}
        for c in batch.candidates:
            first_cite.setdefault(c.election_key, c.votes_cite)
        # Seat names as printed in the earliest result document that covers the seat.
        seat_cite: dict[tuple[str, int], tuple[date, Cite]] = {}
        for c in batch.candidates:
            election = ELECTIONS[c.election_key]
            key = (election.seat_type, c.seat_number)
            if key not in seat_cite or election.result_on < seat_cite[key][0]:
                seat_cite[key] = (election.result_on, c.votes_cite)
        # Lok Sabha seat first: Assembly seats point at it.
        for (seat_type, number), (when, cite) in sorted(
            seat_cite.items(), key=lambda i: i[0][0] != "pc"
        ):
            self.seat(seat_type, number, cite, when)

        winners: dict[tuple[str, int], tuple[UUID, str, Candidate]] = {}
        names_seen: dict[str, list[str]] = defaultdict(list)
        people_by_name: dict[str, set[UUID]] = defaultdict(set)
        people_by_local_name: dict[str, dict[UUID, str]] = defaultdict(dict)
        by_contest: dict[tuple[str, int], list[Candidate]] = defaultdict(list)
        for c in batch.candidates:
            by_contest[(c.election_key, c.seat_number)].append(c)

        for (election_key, number), rows in sorted(by_contest.items()):
            election = ELECTIONS[election_key]
            election_id, election_public = self.election(election, first_cite[election_key])
            seat_public = ids.constituency(
                STATE,
                election.seat_type,
                PC_DELIMITATION if election.seat_type == "pc" else AC_DELIMITATION,
                number,
            )
            seat_id = self.ledger.entity(seat_public, "constituency", STATE)
            contest_public = ids.contest(election_public, seat_public)
            contest_id = self.ledger.entity(contest_public, "contest", STATE)
            self.ledger.identity(
                "contest",
                contest_id,
                {
                    "state_code": STATE,
                    "election_id": election_id,
                    "seat_id": seat_id,
                },
            )
            for c in rows:
                if c.is_nota:
                    self._claims(
                        contest_id,
                        STATE,
                        {"nota_votes": c.votes_total},
                        election.result_on,
                        c.votes_cite,
                        seat_id,
                    )
                    continue
                person_id, person_public = self.candidate_person(election, c, contest_public)
                people_by_name[text.normalise_key(text.person_name(c.name))].add(person_id)
                if c.name_ml:
                    people_by_local_name[local_name_key(c.name_ml)][person_id] = c.name
                names_seen[text.normalise_key(text.person_name(c.name))].append(
                    f"{election.name_en}, {election.seat_type.upper()} {number}"
                )
                candidacy_public = ids.candidacy(contest_public, person_public)
                candidacy_id = self.ledger.entity(candidacy_public, "candidacy", STATE)
                self.ledger.identity(
                    "candidacy",
                    candidacy_id,
                    {
                        "state_code": STATE,
                        "contest_id": contest_id,
                        "person_id": person_id,
                    },
                )
                party = self.party(c.party, c.profile_cite, election.result_on)
                self._claims(
                    candidacy_id,
                    STATE,
                    {
                        "votes_evm": c.votes_evm,
                        "votes_postal": c.votes_postal,
                        "votes_total": c.votes_total,
                        "result": "won" if c.won else None,
                    },
                    election.result_on,
                    c.votes_cite,
                    seat_id,
                )
                self._claims(
                    candidacy_id,
                    STATE,
                    {
                        "name_on_ballot": c.name,
                        "party_id": party[1] if party else c.party,
                        "symbol.en": c.symbol,
                        "age_at_election": c.age,
                        "category": text.code(c.category) if c.category else None,
                    },
                    election.result_on,
                    c.profile_cite,
                    seat_id,
                )
                self._claims(
                    person_id,
                    STATE,
                    {
                        "name.en": text.person_name(c.name),
                        "name.ml": c.name_ml,
                        "gender_code": text.code(c.gender) if c.gender else None,
                    },
                    election.result_on,
                    c.profile_cite,
                )
                self.person_projection(person_id, person_public)
                if c.won:
                    winners[(election_key, number)] = (person_id, person_public, c)
            for totals in batch.contest_totals:
                if (totals.election_key, totals.seat_number) == (election_key, number):
                    self._claims(
                        contest_id,
                        STATE,
                        dict(totals.values),
                        election.result_on,
                        totals.cite,
                        seat_id,
                    )

        sitting = {(m.election_key, m.seat_number): m for m in batch.sitting}
        for (election_key, number), (person_id, person_public, c) in sorted(winners.items()):
            election = ELECTIONS[election_key]
            member = sitting.get((election_key, number))
            self._office_from_election(election, number, person_id, person_public, c, member)
        for name, places in sorted(names_seen.items()):
            if len(people_by_name[name]) > 1:  # same name, still more than one person
                self.report.possible_same_person.append(f"{name}: {'; '.join(places)}")
        for spellings in people_by_local_name.values():
            # One Malayalam name under different English spellings ("P Rajeev", "P Rajeeve").
            if len({text.normalise_key(text.person_name(n)) for n in spellings.values()}) > 1:
                self.report.possible_same_person.append(
                    f"same Malayalam name: {'; '.join(sorted(spellings.values()))}"
                )

    def _office_from_election(
        self,
        election: ElectionRef,
        number: int,
        person_id: UUID,
        person_public: str,
        c: Candidate,
        member: Any,
    ) -> None:
        seat_public = ids.constituency(STATE, election.seat_type, AC_DELIMITATION, number)
        seat_id = self.ledger.entity(seat_public, "constituency", STATE)
        role = ROLE_MLA if election.seat_type == "ac" else ROLE_MP
        post_public = ids.post(seat_public, role)
        post_id = self.ledger.entity(post_public, "post", STATE)
        self.ledger.identity(
            "post",
            post_id,
            {
                "state_code": STATE,
                "place_id": seat_id,
                "role_code": role,
            },
        )
        term_public = ids.office_term(post_public, str(election.year))
        term_id = self.ledger.entity(term_public, "office_term", STATE)
        self.ledger.identity(
            "office_term",
            term_id,
            {
                "state_code": STATE,
                "post_id": post_id,
                "person_id": person_id,
                "term_key": str(election.year),
            },
        )
        party = self.party(c.party, c.profile_cite, election.result_on)
        refs = self._claims(
            term_id,
            STATE,
            {
                "person_id": person_public,
                "party_id": party[1] if party else c.party,
                "start_kind_code": "by_election" if election.bye_seat else "elected",
            },
            election.result_on,
            c.votes_cite,
            seat_id,
        )
        columns: dict[str, Any] = {
            "post_id": post_id,
            "person_id": person_id,
            "place_id": seat_id,
            "party_id": party[0] if party else None,
            "start_kind_code": "by_election" if election.bye_seat else "elected",
            "legislature_term_id": self.legislature(election),
        }
        if member is not None:
            # "Chief Minister (Finance, ...)" describes the government office, not the seat: it
            # goes on that office's own term (_government_office).
            in_government = text.government_role(member.portfolio) is not None
            portfolio = None if in_government else member.portfolio
            # The official roster (niyamasabha.org / sansad.in) names the sitting member.
            refs |= self._claims(
                term_id,
                STATE,
                {
                    "start_on": member.term_start.isoformat() if member.term_start else None,
                    "portfolio.en": portfolio,
                },
                member.term_start or election.result_on,
                member.roster_cite,
                seat_id,
            )
            self._claims(
                person_id,
                STATE,
                {
                    "name.en": member.name,
                    "name.ml": member.name_ml,
                },
                member.term_start or election.result_on,
                member.roster_cite,
            )
            self.person_projection(person_id, person_public)
            self.sitting_people[person_id] = (member.name, person_public)
            columns["start_on"] = member.term_start
            columns["portfolio"] = {"en": portfolio} if portfolio else None
            self._government_office(election, person_id, party, member)
        self.ledger.upsert_current(
            "office_term_current",
            term_id,
            term_public,
            STATE,
            columns,
            {
                "person": refs.get("person_id"),
                "party": refs.get("party_id"),
                "start_on": refs.get("start_on"),
                "portfolio": refs.get("portfolio.en"),
            },
        )
        Projector(self.ledger).rebuild(term_id)

    def _state_place(self) -> tuple[UUID, str]:
        """The state as a place, so state-level posts (Chief Minister, ministers) can sit on it."""
        public_id = ids.state(STATE)
        entity_id = self._state_id(STATE)
        self.ledger.upsert_current(
            "place_current",
            entity_id,
            public_id,
            STATE,
            {"place_type_code": "state", "name": {"en": "Keralam"}, "slug": "keralam"},
            {},
        )
        # A sourced name (staff API, kind "state") replaces the plain label above.
        Projector(self.ledger).rebuild(entity_id)
        return entity_id, public_id

    def _government_office(
        self, election: ElectionRef, person_id: UUID, party: Any, member: Any
    ) -> None:
        """A Chief Minister or minister is also an office holder of the state, besides the seat."""
        role = text.government_role(member.portfolio)
        if role is None:
            return
        place_id, place_public = self._state_place()
        # Each minister's post is told apart by the portfolio; there is one Chief Minister post.
        post_key = text.slugify(member.portfolio)[:80] if role == "minister" else ""
        post_public = ids.post(place_public, role, post_key)
        post_id = self.ledger.entity(post_public, "post", STATE)
        self.ledger.identity(
            "post",
            post_id,
            {"state_code": STATE, "place_id": place_id, "role_code": role, "post_key": post_key},
        )
        term_public = ids.office_term(post_public, str(election.year))
        term_id = self.ledger.entity(term_public, "office_term", STATE)
        self.ledger.identity(
            "office_term",
            term_id,
            {
                "state_code": STATE,
                "post_id": post_id,
                "person_id": person_id,
                "term_key": str(election.year),
            },
        )
        start = member.term_start or election.result_on
        refs = self._claims(
            term_id,
            STATE,
            {
                "start_on": member.term_start.isoformat() if member.term_start else None,
                "portfolio.en": member.portfolio,
            },
            start,
            member.roster_cite,
            place_id,
        )
        self.ledger.upsert_current(
            "office_term_current",
            term_id,
            term_public,
            STATE,
            {
                "post_id": post_id,
                "person_id": person_id,
                "place_id": place_id,
                "party_id": party[0] if party else None,
                "start_on": member.term_start,
                "legislature_term_id": self.legislature(election),
                "portfolio": {"en": member.portfolio},
            },
            {"start_on": refs.get("start_on"), "portfolio": refs.get("portfolio.en")},
        )
        Projector(self.ledger).rebuild(term_id)

    def _portraits(self) -> None:
        """Attach each supplied photo to the sitting member it is named for (unpublished)."""
        used: set[str] = set()
        for person_id, (name, person_public) in self.sitting_people.items():
            photo = find_photo(self.photos, name)
            if photo is None:
                self.report.notes.append(f"no photo file for {name}")
                continue
            used.add(photo.sha256)
            if self.media_dir is not None:
                photos.store(photo, self.media_dir)
            source_id = self.ledger.photo_source(photo, f"Portrait of {name}", STATE)
            self.ledger.entity_image(person_id, person_public, source_id, STATE, "portrait")
            self.ledger.set_person_photo(person_id, STATE, photo.archive_key)
        for photo in self.photos.values():
            if photo.sha256 not in used:
                self.report.notes.append(f"photo file {photo.path.name} matched nobody")

    # ------------------------------------------------------------ MP fund (MPLADS)

    def fund_scheme(self, cite: Cite, valid_from: date) -> tuple[UUID, str]:
        """MPLADS: a union scheme, so its record is national (state_code 'in')."""
        public_id = ids.fund_scheme("in", MPLADS_SCHEME_CODE)
        entity_id = self.ledger.entity(public_id, "fund_scheme", "in")
        self.ledger.identity(
            "fund_scheme", entity_id, {"state_code": "in", "scheme_code": MPLADS_SCHEME_CODE}
        )
        values = {
            "name.en": MPLADS_NAME,
            "short_name.en": MPLADS_SHORT_NAME,
            "fund_group_code": "mp_fund",
            "government_level_code": "union",
        }
        refs = self._claims(entity_id, "in", values, valid_from, cite)
        self.ledger.upsert_current(
            "fund_scheme_current",
            entity_id,
            public_id,
            "in",
            {
                "scheme_code": MPLADS_SCHEME_CODE,
                "name": {"en": MPLADS_NAME},
                "short_name": {"en": MPLADS_SHORT_NAME},
                "fund_group_code": "mp_fund",
                "government_level_code": "union",
            },
            {
                "name": refs.get("name.en"),
                "short_name": refs.get("short_name.en"),
                "fund_group_code": refs.get("fund_group_code"),
                "government_level_code": refs.get("government_level_code"),
            },
        )
        Projector(self.ledger).rebuild(entity_id)
        return entity_id, public_id

    def _mp_fund(self) -> None:
        """One fund position per MP: the Lok Sabha seat is the recipient, the statement is the
        dashboard's tenure-to-date figures on the 'Data as on' day.

        The dashboard figures run from the start of the tenure, not one financial year; the
        position is filed under the financial year of the 'Data as on' day, and
        statement_key (esakshi/ls18) names the tenure series they belong to.
        """
        rows = self.batch.mp_fund
        first = min(rows, key=lambda r: r.statement_as_of)
        scheme_id, scheme_public = self.fund_scheme(first.cite, first.statement_as_of)
        for r in rows:
            seat_public = ids.constituency(STATE, "pc", PC_DELIMITATION, r.seat_number)
            found = self.ledger.fetchone(
                "SELECT id FROM entity WHERE public_id = %s", (seat_public,)
            )
            if found is None:
                raise RuntimeError(f"Lok Sabha seat PC {r.seat_number} missing: load its results")
            seat_id = UUID(str(found[0]))
            year = _financial_year_start(r.statement_as_of)
            statement_key = f"esakshi/{r.tenure_key}"
            public_id = ids.fund_position(
                scheme_public, seat_public, year, r.statement_as_of.isoformat(), statement_key
            )
            position_id = self.ledger.entity(public_id, "fund_position", STATE)
            self.ledger.identity(
                "fund_position",
                position_id,
                {
                    "state_code": STATE,
                    "scheme_id": scheme_id,
                    "recipient_id": seat_id,
                    "financial_year_start": year,
                    "statement_as_of": r.statement_as_of,
                    "statement_key": statement_key,
                },
            )
            refs = self._claims(
                position_id,
                STATE,
                {"currency_code": CURRENCY, **r.values},
                r.statement_as_of,
                r.cite,
                seat_id,
            )
            self.ledger.upsert_current(
                "fund_position_current",
                position_id,
                public_id,
                STATE,
                {
                    "scheme_id": scheme_id,
                    "recipient_id": seat_id,
                    "financial_year_start": year,
                    "statement_as_of": r.statement_as_of,
                    "statement_key": statement_key,
                    "currency_code": CURRENCY,
                    **{f: r.values.get(f) for f in FUND_STAGE_FIELDS},
                },
                {f: refs[f] for f in ("currency_code", *FUND_STAGE_FIELDS) if f in refs},
            )
            Projector(self.ledger).rebuild(position_id)

    # ------------------------------------------------------------ ward members

    def _ward_members(self) -> None:
        bodies: dict[str, tuple[UUID, str]] = {}
        councils: dict[str, UUID] = {}
        for m in self.batch.ward_members:
            if m.body.name_en not in bodies:
                bodies[m.body.name_en] = self.local_body(m.body, m.cite)
                body_id, body_public = bodies[m.body.name_en]
                council_public = ids.legislature_term(body_public, "local_council", COUNCIL_TERM)
                council_id = self.ledger.entity(council_public, "legislature_term", STATE)
                self.ledger.identity(
                    "legislature_term",
                    council_id,
                    {
                        "state_code": STATE,
                        "body_code": "local_council",
                        "body_place_id": body_id,
                        "term_key": COUNCIL_TERM,
                    },
                )
                councils[m.body.name_en] = council_id
            body_id, body_public = bodies[m.body.name_en]
            ward_id, ward_public = self.ward(body_id, body_public, m.body, m.ward_number, m.cite)

            person_id = self.ledger.find_external(STATE, "sec_kerala_member", m.sec_member_key)
            if person_id is None:
                person_id, person_public = self.ledger.mint_person(STATE)
                self.ledger.external_id(person_id, STATE, "sec_kerala_member", m.sec_member_key)
            else:
                row = self.ledger.fetch_required(
                    "SELECT public_id FROM entity WHERE id = %s", (person_id,)
                )
                person_public = str(row[0])
            # The SEC page shows the member as elected now; the council's start date is not
            # in the workbook, so values are dated from the day we first recorded them.
            self._claims(
                person_id, STATE, {"name.en": m.name, "name.ml": m.name_ml}, self.today, m.cite
            )
            self.person_projection(person_id, person_public)
            party = self.party(m.party, m.cite, self.today)
            ward_role = (
                ROLE_COUNCILLOR if m.body.type_code in ("mty", "mcorp") else ROLE_WARD_MEMBER
            )
            self._term(
                ward_id,
                ward_public,
                ward_role,
                person_id,
                person_public,
                party,
                m.party,
                councils[m.body.name_en],
                m.cite,
                ward_id,
                {"age_at_election": m.age},
            )
            if m.post not in WARD_POSTS:
                role = BODY_POSTS.get(m.post) or text.code(m.post)
                self._term(
                    body_id,
                    body_public,
                    role,
                    person_id,
                    person_public,
                    party,
                    m.party,
                    councils[m.body.name_en],
                    m.cite,
                    ward_id,
                    {},
                )

    def _term(
        self,
        place_id: UUID,
        place_public: str,
        role: str,
        person_id: UUID,
        person_public: str,
        party: tuple[UUID, str] | None,
        label: str | None,
        council_id: UUID,
        cite: Cite,
        scope: UUID,
        extra: dict[str, Any],
    ) -> None:
        post_public = ids.post(place_public, role)
        post_id = self.ledger.entity(post_public, "post", STATE)
        self.ledger.identity(
            "post",
            post_id,
            {
                "state_code": STATE,
                "place_id": place_id,
                "role_code": role,
            },
        )
        term_public = ids.office_term(post_public, COUNCIL_TERM)
        term_id = self.ledger.entity(term_public, "office_term", STATE)
        self.ledger.identity(
            "office_term",
            term_id,
            {
                "state_code": STATE,
                "post_id": post_id,
                "person_id": person_id,
                "term_key": COUNCIL_TERM,
            },
        )
        refs = self._claims(
            term_id,
            STATE,
            {
                "person_id": person_public,
                "party_id": party[1] if party else label,
                "start_kind_code": "elected",
                **extra,
            },
            self.today,
            cite,
            scope,
        )
        self.ledger.upsert_current(
            "office_term_current",
            term_id,
            term_public,
            STATE,
            {
                "post_id": post_id,
                "person_id": person_id,
                "place_id": place_id,
                "party_id": party[0] if party else None,
                "start_kind_code": "elected",
                "legislature_term_id": council_id,
            },
            {"person": refs.get("person_id"), "party": refs.get("party_id")},
        )
        Projector(self.ledger).rebuild(term_id)


def _financial_year_start(day: date) -> int:
    """Indian financial year (April to March): 4 Dec 2026 -> 2026, 1 Mar 2027 -> 2026."""
    return day.year if day.month >= 4 else day.year - 1


def _lgd_source(body: LocalBodyRef) -> SourceDef:
    reference = local_body_reference_row(body.name_en)
    url = reference["lgd_code_source"]
    official = "secc.gov.in" in url
    return SourceDef(
        f"lgd-{body.lgd_code}",
        f"LGD local body code for {body.name_en}",
        "Government of India (SECC report)" if official else "Wikidata",
        url,
        "reference_listing",
        source_kind_code=(
            SOURCE_KIND_OFFICIAL_DOCUMENT if official else SOURCE_KIND_COMMUNITY_DATA
        ),
    )


def local_body_reference_row(name: str) -> dict[str, str]:
    import csv

    with (REFERENCE_DIR / "kl_ernakulam_local_bodies.csv").open(encoding="utf-8") as handle:
        for row in csv.DictReader(handle):
            if row["name_en"] == name:
                return row
    raise KeyError(name)


__all__ = ["Importer", "Report", "local_body_reference"]
