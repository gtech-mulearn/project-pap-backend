"""Find what a cell names: a seat, local body, ward, election, party, scheme or person.

Places, elections and the rest are looked up in the database (the importer writes each tab
before the tabs that point at it, so rows of this workbook are found the same way). A label
that names nothing is reported and the row is skipped; nothing is created from a guess.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date
from typing import Any
from uuid import UUID

from pap.ingest import ids, text
from pap.ingest.collection.constants import ELECTION_NOISE_WORDS
from pap.ingest.ledger import Ledger
from pap.shared.constants import WITHDRAWN
from pap.util.names import local_name_key

_SEAT_LABEL = re.compile(r"^\s*(?:(?:AC|PC)\s*)?(\d+)\s*[-\u2013\u2014.:]?\s*(.*)$", re.IGNORECASE)
_BODY_CODE = re.compile(r"^(?:[a-z]{2}/)?([a-z]+):([0-9A-Za-z]+)$")


@dataclass(frozen=True)
class Ref:
    id: UUID
    public_id: str
    kind: str  # ac, pc, local_body, ward, district, state, election, party, front, ...
    name: str = ""
    extra: Any = None


@dataclass(frozen=True)
class HeldTerm:
    """An office term recorded for a post, and who holds it once merges are followed."""

    id: UUID
    public_id: str
    person_id: UUID
    kept_id: UUID
    term_key: str
    start_on: date | None
    end_on: date | None
    withdrawn: bool

    def same_term(self, term_key: str, start: date) -> bool:
        """Of the same House term (the first holder's key, or a successor's "key@date"), or
        starting the same day."""
        return (
            self.term_key == term_key
            or self.term_key.startswith(f"{term_key}@")
            or self.start_on == start
        )

    def ended_by(self, day: date) -> bool:
        return self.end_on is not None and self.end_on <= day


def name_key(value: Any) -> str:
    return text.normalise_key(str(value or ""))


def name_words(value: Any) -> list[str]:
    """The words of a person's name, lower case, without a courtesy title or punctuation."""
    return [w for w in re.split(r"[^\w]+|_", text.person_name(str(value or "")).lower()) if w]


def _words_fit(declared: list[str], candidate: list[str]) -> bool:
    """Every declared word is a word of the candidate's name, or one is the other's initial."""
    for word in declared:
        if word in candidate:
            continue
        if len(word) == 1 and any(c.startswith(word) for c in candidate):
            continue
        if any(len(c) == 1 and word.startswith(c) for c in candidate):
            continue
        return False
    return True


def _same_age(stated: Any, declared: Any) -> bool:
    try:
        return abs(float(stated) - float(declared)) <= 1
    except (TypeError, ValueError):
        return False


def election_key(value: Any) -> str:
    """'Kerala Assembly election 2026' and 'Kerala Assembly 2026' compare equal."""
    return " ".join(w for w in name_key(value).split() if w not in ELECTION_NOISE_WORDS)


class Resolver:
    def __init__(self, ledger: Ledger, state_code: str) -> None:
        self.ledger = ledger
        self.state = state_code

    # ------------------------------------------------------------ helpers

    def _rows(self, query: str, params: tuple[Any, ...]) -> list[tuple[Any, ...]]:
        self.ledger.cursor.execute(query, params)
        return [tuple(r) for r in self.ledger.cursor.fetchall()]

    def entity(self, public_id: str) -> UUID | None:
        row = self.ledger.fetchone("SELECT id FROM entity WHERE public_id = %s", (public_id,))
        return UUID(str(row[0])) if row else None

    # ------------------------------------------------------------ places

    def state_place(self) -> Ref:
        public_id = ids.state(self.state)
        found = self.entity(public_id)
        if found is None:
            raise RuntimeError(f"state {self.state} is not in the registry: run bootstrap.sql")
        return Ref(found, public_id, "state")

    def seat(
        self, label: Any, types: tuple[str, ...] = ("ac", "pc")
    ) -> tuple[Ref | None, str | None]:
        """'83 Thrikkakara' -> the seat. The number decides; the name must agree."""
        match = _SEAT_LABEL.match(str(label or ""))
        if not match:
            return None, f"{label!r} is not a seat ('<number> <name>', e.g. 83 Thrikkakara)"
        number, name = int(match.group(1)), name_key(match.group(2))
        rows = self._rows(
            "SELECT entity_id, public_id, seat_type_code, name->>'en', delimitation_year "
            "FROM place_current WHERE state_code = %s AND eci_number = %s "
            "AND seat_type_code = ANY(%s) ORDER BY delimitation_year DESC",
            (self.state, number, list(types)),
        )
        if not rows:
            return None, f"seat {label!r} is not known yet: add it on the Seats tab"
        latest: dict[str, Any] = {}
        for row in rows:  # the newest delimitation of each seat type
            latest.setdefault(row[2], row)
        named = [r for r in latest.values() if name and name_key(r[3]) == name]
        if len(named) == 1 or len(latest) == 1:
            row = named[0] if named else next(iter(latest.values()))
            note = None
            if name and name_key(row[3]) != name:
                note = f"seat {number} is {row[3]} in the record, the cell says {label!r}"
            return Ref(UUID(str(row[0])), row[1], row[2], row[3] or "", row[4]), note
        return None, f"{label!r} matches more than one seat: write the name as in the Seats tab"

    def local_body(self, label: Any) -> Ref | None:
        value = str(label or "").strip()
        code = _BODY_CODE.match(value)
        if code:
            public_id = ids.local_body(self.state, code.group(1), code.group(2))
            found = self.entity(public_id)
            return Ref(found, public_id, "local_body", value) if found else None
        if value.isdigit():  # an LGD code
            rows = self._rows(
                "SELECT entity_id, public_id, name->>'en' FROM place_current "
                "WHERE state_code = %s AND place_type_code = 'local_body' AND lgd_code = %s",
                (self.state, value),
            )
        else:
            rows = [
                r
                for r in self._rows(
                    "SELECT entity_id, public_id, name->>'en' FROM place_current "
                    "WHERE state_code = %s AND place_type_code = 'local_body'",
                    (self.state,),
                )
                if name_key(r[2]) == name_key(value)
            ]
        if len(rows) != 1:
            return None
        return Ref(UUID(str(rows[0][0])), rows[0][1], "local_body", rows[0][2] or "")

    def ward(
        self, body: Ref, number: int, delimitation: int | None = None
    ) -> tuple[Ref | None, str | None]:
        """A ward by number, or why it cannot be named.

        Ward numbers change between delimitations (the 2025 renumbering), so a number is
        never matched across them: without a delimitation year it is matched only when the
        local body has wards under one delimitation alone."""
        if delimitation is None:
            years = [
                r[0]
                for r in self._rows(
                    "SELECT DISTINCT delimitation_year FROM place_current "
                    "WHERE state_code = %s AND place_type_code = 'ward' AND local_body_id = %s "
                    "ORDER BY 1",
                    (self.state, body.id),
                )
            ]
            if len(years) > 1:
                return None, (
                    f"{body.name} has wards under more than one delimitation "
                    f"({', '.join(map(str, years))}) and this row names none, so ward {number} "
                    "is not linked (ward numbers changed between them)"
                )
        rows = self._rows(
            "SELECT entity_id, public_id, delimitation_year FROM place_current "
            "WHERE state_code = %s AND place_type_code = 'ward' AND local_body_id = %s "
            "AND ward_number = %s AND (%s::int IS NULL OR delimitation_year = %s::int)",
            (self.state, body.id, number, delimitation, delimitation),
        )
        if len(rows) != 1:
            return None, f"ward {number} of {body.name} is not known yet: add it on the Wards tab"
        ref = Ref(
            UUID(str(rows[0][0])), rows[0][1], "ward", f"{body.name} ward {number}", rows[0][2]
        )
        return ref, None

    def district(self, label: Any) -> Ref | None:
        rows = [
            r
            for r in self._rows(
                "SELECT entity_id, public_id, name->>'en' FROM place_current "
                "WHERE state_code = %s AND place_type_code = 'district'",
                (self.state,),
            )
            if name_key(r[2]) == name_key(label)
        ]
        if len(rows) != 1:
            return None
        return Ref(UUID(str(rows[0][0])), rows[0][1], "district", rows[0][2] or "")

    def place(self, label: Any, ward_number: int | None = None) -> tuple[Ref | None, str | None]:
        """A seat, a local body (or one of its wards), a district or the state."""
        if name_key(label) in (name_key(self.state), "state") or (
            self._state_name() and name_key(label) == name_key(self._state_name())
        ):
            return self.state_place(), None
        body = self.local_body(label)
        if body is not None:
            if ward_number is None:
                return body, None
            return self.ward(body, ward_number)
        if _SEAT_LABEL.match(str(label or "")) and str(label).strip()[:1].isdigit():
            return self.seat(label)
        district = self.district(label)
        if district is not None:
            return district, None
        return None, f"place {label!r} is not known yet: add it on its tab (Seats or Local bodies)"

    def _state_name(self) -> str | None:
        row = self.ledger.fetchone(
            "SELECT name->>'en' FROM place_current WHERE public_id = %s", (ids.state(self.state),)
        )
        return str(row[0]) if row and row[0] else None

    # ------------------------------------------------------------ elections

    def election(self, label: Any) -> Ref | None:
        """By name: the Elections tab writes the names it defines, older loads wrote theirs."""
        wanted = election_key(label)
        rows = self._rows(
            "SELECT entity_id, public_id, state_code, name->>'en', election_type_code, "
            "election_year, count_on FROM election_current WHERE state_code IN (%s, 'in')",
            (self.state,),
        )
        found = [r for r in rows if election_key(r[3]) == wanted]
        if not found:
            # Names saved by the collection loader keep every name the election was given.
            found = [
                r
                for r in rows
                for alias in self._aliases(UUID(str(r[0])))
                if election_key(alias) == wanted
            ]
        if len({r[0] for r in found}) != 1:
            return None
        row = found[0]
        return Ref(UUID(str(row[0])), row[1], "election", row[3] or "", row)

    def _aliases(self, entity_id: UUID) -> list[str]:
        rows = self._rows(
            "SELECT value #>> '{}' FROM claim WHERE entity_id = %s AND field_key = 'name.en'",
            (entity_id,),
        )
        return [str(r[0]) for r in rows]

    # ------------------------------------------------------------ parties, fronts, schemes

    def party(self, label: Any) -> Ref | None:
        """By ID, short name, full name or a listed other spelling. A short bracket is part of
        the name: KEC, KEC(J) and KEC(M) are three parties."""
        found = self._named("party", label, ids.party(text.code(str(label or "x"))))
        if found is not None or not label:
            return found
        wanted = name_key(label)
        rows = self._rows(
            "SELECT DISTINCT c.entity_id, c.public_id, c.short_name->>'en' FROM party_current c "
            "JOIN claim o ON o.entity_id = c.entity_id AND o.state_code = 'in' "
            "AND o.field_key = 'other_spellings' AND jsonb_typeof(o.value) = 'array' "
            "CROSS JOIN LATERAL jsonb_array_elements_text(o.value) AS s(spelling) "
            "WHERE trim(regexp_replace(lower(s.spelling), '[^a-z0-9]+', ' ', 'g')) = %s",
            (wanted,),
        )
        if len(rows) != 1:
            return None
        return Ref(UUID(str(rows[0][0])), rows[0][1], "party", rows[0][2] or "")

    def front(self, label: Any) -> Ref | None:
        short = re.sub(r"\s*\(.*\)\s*$", "", str(label or ""))
        return self._named("front", label, ids.front(text.code(short or "x")))

    def _named(self, kind: str, label: Any, guess: str) -> Ref | None:
        """A party or front by its ID, short name or full name (party_current holds both)."""
        found = self.entity(guess)
        if found is not None:
            return Ref(found, guess, kind, str(label))
        # "UDF (United Democratic Front)" is UDF; "KEC(J)" is not KEC.
        note = r"\s*\([^()]{4,}\)\s*$" if kind == "party" else r"\s*\(.*\)\s*$"
        exact = name_key(label)
        wanted = {exact, name_key(re.sub(note, "", str(label or "")))} - {""}
        rows = [
            r
            for r in self._rows(
                "SELECT c.entity_id, c.public_id, c.short_name->>'en', c.name->>'en' "
                "FROM party_current c JOIN entity e ON e.id = c.entity_id "
                "WHERE e.entity_type_code = %s",
                (kind,),
            )
            if wanted & {name_key(r[2]), name_key(r[3])}
        ]
        if len(rows) != 1:
            return None
        return Ref(UUID(str(rows[0][0])), rows[0][1], kind, rows[0][2] or rows[0][3] or "")

    def fund_scheme(self, label: Any) -> Ref | None:
        """'MPLADS (MP fund)', 'MPLADS', 'mplads' or the full name."""
        full = name_key(label)
        short = name_key(re.sub(r"\s*\(.*\)\s*$", "", str(label or "")))
        rows = [
            r
            for r in self._rows(
                "SELECT entity_id, public_id, scheme_code, name->>'en', short_name->>'en' "
                "FROM fund_scheme_current WHERE state_code IN (%s, 'in')",
                (self.state,),
            )
            if {full, short} & {name_key(r[2]), name_key(r[3]), name_key(r[4])}
        ]
        if len(rows) != 1:
            return None
        return Ref(UUID(str(rows[0][0])), rows[0][1], "fund_scheme", rows[0][3] or "", rows[0][2])

    def organisation(self, label: Any) -> Ref | None:
        wanted = name_key(label)
        rows = [
            r
            for r in self._rows(
                "SELECT entity_id, public_id, name->>'en', short_name->>'en' "
                "FROM organisation_current WHERE state_code IN (%s, 'in')",
                (self.state,),
            )
            if wanted in (name_key(r[2]), name_key(r[3]))
        ]
        if len(rows) != 1:
            return None
        return Ref(UUID(str(rows[0][0])), rows[0][1], "organisation", rows[0][2] or "")

    # ------------------------------------------------------------ people

    def office_terms(self, post_id: UUID) -> list[HeldTerm]:
        """Every term recorded for this post, oldest record first; withdrawn ones too."""
        rows = self._rows(
            "SELECT t.id, e.public_id, t.person_id, coalesce(p.target_person_id, t.person_id), "
            "t.term_key, c.start_on, c.end_on, coalesce((SELECT w.value = 'true'::jsonb "
            " FROM claim w WHERE w.state_code = t.state_code AND w.entity_id = t.id "
            " AND w.field_key = %s ORDER BY w.valid_from DESC, w.chain_seq DESC LIMIT 1), false) "
            "FROM office_term t JOIN entity e ON e.id = t.id "
            "LEFT JOIN office_term_current c ON c.entity_id = t.id "
            "LEFT JOIN person_redirect p ON p.retired_person_id = t.person_id "
            "WHERE t.post_id = %s ORDER BY t.created_at, e.public_id",
            (WITHDRAWN, post_id),
        )
        return [
            HeldTerm(UUID(str(i)), pid, UUID(str(who)), UUID(str(kept)), key, start, end, gone)
            for i, pid, who, kept, key, start, end, gone in rows
        ]

    def kept_person(self, person_id: UUID) -> UUID:
        """The person an editor merged this one into, or the person themselves."""
        row = self.ledger.fetchone(
            "SELECT target_person_id FROM person_redirect WHERE retired_person_id = %s",
            (person_id,),
        )
        return UUID(str(row[0])) if row else person_id

    def person_name_keys(self, person_id: UUID) -> set[str]:
        """The key of every English spelling recorded for a person and for everyone an editor
        merged with them: the sheet may still use the spelling of the record merged away."""
        kept = self.kept_person(person_id)
        rows = self._rows(
            "SELECT DISTINCT value #>> '{}' FROM claim WHERE field_key = 'name.en' "
            "AND entity_id IN (SELECT %s::uuid UNION SELECT retired_person_id "
            "FROM person_redirect WHERE target_person_id = %s)",
            (kept, kept),
        )
        names = [str(r[0]) for r in rows if r[0]] or [self.person_name(kept)]
        return {name_key(text.person_name(name)) for name in names}

    def person_name(self, person_id: UUID) -> str:
        row = self.ledger.fetchone(
            "SELECT name->>'en' FROM person_current WHERE entity_id = %s", (person_id,)
        )
        return str(row[0]) if row and row[0] else ""

    def people_named(self, name: str) -> list[tuple[UUID, str]]:
        """Every person of this state whose current English name has the same key."""
        key = name_key(text.person_name(name))
        rows = self._rows(
            "SELECT entity_id, public_id, name->>'en' FROM person_current WHERE state_code = %s",
            (self.state,),
        )
        return [
            (UUID(str(r[0])), r[1]) for r in rows if name_key(text.person_name(r[2] or "")) == key
        ]

    def office_holders_named(
        self, name: str, period: tuple[date, date] | None
    ) -> list[tuple[UUID, str]]:
        """Everyone of this name who held an office in the period (any time, without one).

        One person may be on record twice, once for each term, until an editor merges them:
        the period tells which record is meant, and a merged pair counts as one person."""
        named = {self.kept_person(person_id) for person_id, _ in self.people_named(name)}
        if not named:
            return []
        first, last = period or (date.min, date.max)
        rows = self._rows(
            "SELECT DISTINCT e.id, e.public_id FROM office_term_current t "
            "LEFT JOIN person_redirect p ON p.retired_person_id = t.person_id "
            "JOIN entity e ON e.id = coalesce(p.target_person_id, t.person_id) "
            "WHERE e.id = ANY(%s::uuid[]) AND (t.start_on IS NULL OR t.start_on <= %s) "
            "AND (t.end_on IS NULL OR t.end_on >= %s) ORDER BY e.public_id",
            ([str(i) for i in named], last, first),
        )
        return [(UUID(str(r[0])), str(r[1])) for r in rows]

    def people_named_locally(self, name: str | None, lang: str) -> list[tuple[UUID, str]]:
        """Every person of this state with the same name in the local script. It catches one
        person under two English spellings ("P Rajeev", "P Rajeeve")."""
        key = local_name_key(name)
        if not key:
            return []
        rows = self._rows(
            "SELECT entity_id, public_id, name->>%s FROM person_current WHERE state_code = %s",
            (lang, self.state),
        )
        return [(UUID(str(r[0])), r[1]) for r in rows if local_name_key(r[2]) == key]

    def candidacy_named(self, contest_id: UUID, name: str) -> tuple[UUID, str, UUID, str] | None:
        """The candidacy in a contest whose ballot name or person name is this name."""
        key = name_key(text.person_name(name))
        rows = self._rows(
            "SELECT cd.id, e.public_id, cd.person_id, pe.public_id, p.name->>'en', "
            "(SELECT value #>> '{}' FROM claim WHERE entity_id = cd.id "
            " AND field_key = 'name_on_ballot' ORDER BY chain_seq DESC LIMIT 1) "
            "FROM candidacy cd JOIN entity e ON e.id = cd.id JOIN entity pe ON pe.id = "
            "cd.person_id "
            "LEFT JOIN person_current p ON p.entity_id = cd.person_id WHERE cd.contest_id = %s",
            (contest_id,),
        )
        found = [
            r
            for r in rows
            if key
            in (name_key(text.person_name(r[4] or "")), name_key(text.person_name(r[5] or "")))
        ]
        if len(found) != 1:
            return None
        r = found[0]
        return UUID(str(r[0])), r[1], UUID(str(r[2])), r[3]

    def candidacy_titled(
        self, contest_id: UUID, title: str | None, age: Any
    ) -> tuple[UUID, str, UUID, str] | None:
        """The one candidate of the declared age whose full ballot name stands in the title of
        the affidavit's own source ('Form 26 affidavit, Manoj Moothedan, 74 Perumbavoor'), for
        an affidavit signed with initials only ('Manoj M P')."""
        if not title or age is None:
            return None
        wanted = f" {name_key(title)} "
        rows = self._rows(
            "SELECT cd.id, e.public_id, cd.person_id, pe.public_id, "
            "(SELECT value #>> '{}' FROM claim WHERE entity_id = cd.id "
            " AND field_key = 'name_on_ballot' ORDER BY chain_seq DESC LIMIT 1), "
            "(SELECT value #>> '{}' FROM claim WHERE entity_id = cd.id "
            " AND field_key = 'age_at_election' ORDER BY chain_seq DESC LIMIT 1) "
            "FROM candidacy cd JOIN entity e ON e.id = cd.id "
            "JOIN entity pe ON pe.id = cd.person_id WHERE cd.contest_id = %s",
            (contest_id,),
        )
        matches = [
            r
            for r in rows
            if _same_age(r[5], age)
            and len(name_words(r[4] or "")) > 1
            and f" {name_key(r[4])} " in wanted
        ]
        if len(matches) != 1:
            return None
        r = matches[0]
        return UUID(str(r[0])), r[1], UUID(str(r[2])), r[3]

    def candidacy_declared(
        self, contest_id: UUID, name: str, age: Any
    ) -> tuple[UUID, str, UUID, str] | None:
        """The candidacy an affidavit belongs to.

        First by the name as written (candidacy_named). An affidavit often gives the name in
        another form ('TONY' for 'Tony Chammany', 'Abdul Gafoor V.E' for 'V E Abdul Gafoor'),
        so then: the one candidate whose ballot or person name holds every word of the
        declared name (an initial stands for a word with that letter) and whose age on the
        ballot is the declared age, give or take a year. Anything else matches nothing."""
        found = self.candidacy_named(contest_id, name)
        if found is not None or age is None:
            return found
        declared = name_words(name)
        if not declared:
            return None
        rows = self._rows(
            "SELECT cd.id, e.public_id, cd.person_id, pe.public_id, p.name->>'en', "
            "(SELECT value #>> '{}' FROM claim WHERE entity_id = cd.id "
            " AND field_key = 'name_on_ballot' ORDER BY chain_seq DESC LIMIT 1), "
            "(SELECT value #>> '{}' FROM claim WHERE entity_id = cd.id "
            " AND field_key = 'age_at_election' ORDER BY chain_seq DESC LIMIT 1) "
            "FROM candidacy cd JOIN entity e ON e.id = cd.id JOIN entity pe ON pe.id = "
            "cd.person_id "
            "LEFT JOIN person_current p ON p.entity_id = cd.person_id WHERE cd.contest_id = %s",
            (contest_id,),
        )
        matches = [
            r
            for r in rows
            if _same_age(r[6], age)
            and any(_words_fit(declared, name_words(n)) for n in (r[4], r[5]) if n)
        ]
        if len(matches) != 1:
            return None
        r = matches[0]
        return UUID(str(r[0])), r[1], UUID(str(r[2])), r[3]
