"""What staff may edit: every record kind, its editable fields and their value types.

The console's forms come from this list (GET /staff/v1/kinds) and every write is checked
against it (pap/staff/checks.py). A field that is not listed can never be written through the
edit API: statuses and totals (computed, rules 5 and 6), public IDs and the keys inside
them (ward number, LGD code, seat number: IDs never change), hashes, and the `withdrawn`
flag (only DELETE and restore write it).

Value checks share the collection template's pick lists (pap/ingest/reference/
collection_v2.json), so the sheet and the console accept the same codes.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date
from typing import Any
from urllib.parse import urlsplit

from pap.ingest import birth_date
from pap.shared.constants import LANGUAGES

# Value types.
TEXT = "text"  # one language of a text map; the language is the key's suffix (name.en)
PLAIN = "plain"  # text with no language (a case number, an order reference)
DATE = "date"  # ISO date, YYYY-MM-DD
YEAR = "year"
WHOLE = "whole"  # whole number, 0 or more
PAISE = "paise"  # money as whole paise (never "35 lakh", never negative)
NUMBER = "number"  # a figure, 0 or more
BOOL = "bool"
URL = "url"  # http(s) link
CODE = "code"  # one code from a pick list
REF = "ref"  # the public ID of another record

TYPES = (TEXT, PLAIN, DATE, YEAR, WHOLE, PAISE, NUMBER, BOOL, URL, CODE, REF)


@dataclass(frozen=True)
class Field:
    key: str
    type: str
    label: str
    required: bool = False
    # CODE: the template pick list, and/or fixed codes when the template has none.
    list_name: str | None = None
    codes: tuple[str, ...] = ()
    # REF: the record kinds (entity types) the value may name, and plain words it may hold
    # instead (a term's party is "independent" when there is none).
    targets: tuple[str, ...] = ()
    literals: tuple[str, ...] = ()
    # REF: SQL taking the named record's public ID that returns a row only when it fits
    # (a parent seat must be a Lok Sabha seat), and the message when it does not.
    target_check: tuple[str, str] | None = None
    # Tidy a value before it is checked and stored (for example a person's name).
    normalise: Callable[[Any], Any] | None = None
    # Part of the record's ID (a link's URL): given when the record is created, never
    # edited afterwards (IDs never change). To change it, withdraw the record and add another.
    create_only: bool = False
    # Kept only in the record's identity row (a link's person), not as a claim.
    identity: bool = False
    # Required when the record is added, but never blocks an edit of a record added before
    # the rule (a person's Malayalam name, decision D2): clearing it is still refused.
    required_on_create: bool = False
    # Shown under the field in the console's forms (an example of what to type).
    placeholder: str | None = None
    help: str | None = None

    @property
    def language(self) -> str | None:
        """The BCP 47 tag of a TEXT field (`name.ml` -> `ml`)."""
        if self.type != TEXT:
            return None
        return self.key.partition(".")[2] or None

    def allowed(self) -> set[str]:
        """The codes a CODE field offers: its fixed codes and its template list's codes."""
        from pap.ingest.collection.spec import load_spec  # loads the template file once

        codes = set(self.codes)
        if self.list_name:
            codes |= set(load_spec().lists.get(self.list_name, {}).values())
        return codes

    def describe(self) -> dict[str, Any]:
        from pap.staff import labels

        out: dict[str, Any] = {
            "key": self.key,
            "type": self.type,
            "label": self.label,
            "required": self.required,
            "required_on_create": self.required or self.required_on_create,
        }
        if self.placeholder:
            out["placeholder"] = self.placeholder
        if self.help:
            out["help"] = self.help
        if self.language:
            out["language"] = self.language
        if self.type == CODE:
            out["list"] = labels.list_name_of(self)
            out["codes"] = sorted(self.allowed())
            out["options"] = labels.field_options(self)
        if self.type == REF:
            out["targets"] = list(self.targets)
            if self.literals:
                out["literals"] = list(self.literals)
        if self.create_only:
            out["create_only"] = True
        return out


# A rule over a record's values after an edit: returns problems as (field, message).
Rule = Callable[[dict[str, Any]], list[tuple[str, str]]]


@dataclass(frozen=True)
class Dependent:
    """Records that stay attached to this kind through an identity column (not a claim).

    `query` takes the record's entity ID and returns the IDs of the attached records."""

    kind: str
    query: str
    label: str


@dataclass(frozen=True)
class Kind:
    code: str  # the entity type
    label: str
    fields: tuple[Field, ...]
    projection: str | None = None  # the *_current table rebuilt after an edit
    # Its own children: withdrawn with it when the request says cascade=true.
    dependents: tuple[Dependent, ...] = ()
    # Records that hang on it but are not its own (a person's terms and candidacies): while
    # one is live the record cannot be withdrawn, cascade or not.
    blockers: tuple[Dependent, ...] = ()
    # The records this one hangs under (it cannot be restored while one is withdrawn).
    parents_query: str | None = None
    # The parents' projection rows include this record (a person's links): rebuild them.
    refresh_parents: bool = False
    # Records of this kind can be created through the API (pap/staff/creators.py).
    can_create: bool = False
    rules: tuple[Rule, ...] = ()
    # Text shown in lists: the field whose value names the record.
    title_field: str | None = None
    # Finding records when no single field names them: SQL taking (pattern, pattern, limit)
    # and giving (public_id, title, entity id).
    search_query: str | None = None
    # Rows outside the entity registry that depend on this record (a topic's department
    # label): SQL taking the record's entity ID and giving one plain label per row. While
    # one exists the record cannot be withdrawn.
    row_blockers: tuple[tuple[str, str], ...] = ()
    extra: dict[str, Any] = field(default_factory=dict)

    def field(self, key: str) -> Field | None:
        return next((f for f in self.fields if f.key == key), None)

    def describe(self) -> dict[str, Any]:
        from pap.staff import lists

        return {
            "kind": self.code,
            "label": self.label,
            "fields": [f.describe() for f in self.fields],
            "can_create": self.can_create,
            # Sources cite themselves: their forms have no Source box (A30).
            "needs_source": not self.extra.get("cites_itself", False),
            # The fields a table of this kind shows as columns (A19).
            "columns": lists.columns(self),
            "sections": [
                {"kind": s.kind, "via": s.via, "label": s.label} for s in lists.sections_for(self)
            ],
        }

    @property
    def editable(self) -> tuple[Field, ...]:
        """Fields PATCH and PUT may change (not the ones inside the record's ID)."""
        return tuple(f for f in self.fields if not f.create_only)


def at_least(key: str, limit: int) -> Rule:
    def rule(values: dict[str, Any]) -> list[tuple[str, str]]:
        found = values.get(key)
        if found is not None and float(found) < limit:
            return [(key, f"{key} ({found}) is less than {limit}")]
        return []

    return rule


def at_most(key: str, limit: int) -> Rule:
    def rule(values: dict[str, Any]) -> list[tuple[str, str]]:
        found = values.get(key)
        if found is not None and float(found) > limit:
            return [(key, f"{key} ({found}) is more than {limit}")]
        return []

    return rule


def end_not_before_start(start: str, end: str) -> Rule:
    def rule(values: dict[str, Any]) -> list[tuple[str, str]]:
        first, last = values.get(start), values.get(end)
        if first and last and str(last) < str(first):
            return [(end, f"{end} ({last}) is before {start} ({first})")]
        return []

    return rule


KINDS: dict[str, Kind] = {}


def register(kind: Kind) -> Kind:
    KINDS[kind.code] = kind
    return kind


def kind_of(code: str) -> Kind | None:
    return KINDS.get(code)


# ---------------------------------------------------------------- people

HONORIFICS = ("Adv.", "Dr.", "Prof.", "Shri", "Smt.")
_TITLE_EN = re.compile(
    r"^(?:shri|smt|sri|kum|dr|advocate|adv|professor|prof)(?:[.,]\s*|\s+)", re.IGNORECASE
)
_TITLE_ML = re.compile(r"^(?:അഡ്വ|ഡോ|പ്രൊഫ|ശ്രീ|ശ്രീമതി)\s*\.")


# The sites a profile link of each kind must be on (note A6); other kinds take any site.
LINK_SITES = {
    "wikipedia": ("wikipedia.org",),
    "facebook": ("facebook.com", "fb.com"),
    "instagram": ("instagram.com",),
    "x": ("x.com", "twitter.com"),
}


def link_fits_kind(values: dict[str, Any]) -> list[tuple[str, str]]:
    """A Wikipedia link is on wikipedia.org, a Facebook link on facebook.com, and so on."""
    sites = LINK_SITES.get(str(values.get("link_kind_code")))
    url = values.get("url")
    if not sites or not isinstance(url, str):
        return []
    host = (urlsplit(url).hostname or "").lower()
    if any(host == site or host.endswith("." + site) for site in sites):
        return []
    return [("url", f"a {values['link_kind_code']} link is on {' or '.join(sites)}")]


def name_without_title(values: dict[str, Any]) -> list[tuple[str, str]]:
    """A courtesy title goes in `honorific`, never in the name (as the loaders store it)."""
    problems = []
    for key, pattern in (("name.en", _TITLE_EN), ("name.ml", _TITLE_ML)):
        value = values.get(key)
        if isinstance(value, str) and pattern.match(value):
            problems.append((key, "starts with a title; put the title in `honorific` instead"))
    return problems


def plausible_birth_date(values: dict[str, Any]) -> list[tuple[str, str]]:
    born = values.get(birth_date.FIELD)
    wrong = birth_date.problem(date.fromisoformat(born)) if isinstance(born, str) else None
    return [(birth_date.FIELD, wrong)] if wrong else []


register(
    Kind(
        code="person",
        label="Person",
        projection="person_current",
        title_field="name.en",
        can_create=True,
        fields=(
            Field(
                "name.en",
                TEXT,
                "Name (English)",
                required=True,
                placeholder="Hibi Eden",
                help="The name as on official records, without a title such as Adv. or Dr.",
            ),
            Field(
                "name.ml",
                TEXT,
                "Name (Malayalam)",
                required_on_create=True,
                placeholder="ഹൈബി ഈഡൻ",
                help="In Malayalam script.",
            ),
            Field("honorific", CODE, "Title", codes=HONORIFICS, placeholder="Choose a title"),
            Field("gender_code", CODE, "Gender", list_name="gender", placeholder="Choose"),
            Field(
                birth_date.FIELD,
                DATE,
                "Date of birth (MP and MLA only)",
                placeholder="31-03-1970",
                help="Only as printed in the person's own affidavit or on their member profile on "
                "sansad.in or niyamasabha.org: choose that document as the source. Never work it "
                "out from an age. Staff only, never shown to the public.",
            ),
        ),
        rules=(name_without_title, plausible_birth_date),
        dependents=(
            Dependent("person_link", "SELECT id FROM person_link WHERE person_id = %s", "links"),
            Dependent(
                "entity_image", "SELECT id FROM entity_image WHERE subject_id = %s", "photos"
            ),
        ),
        blockers=(
            Dependent("office_term", "SELECT id FROM office_term WHERE person_id = %s", "terms"),
            Dependent("candidacy", "SELECT id FROM candidacy WHERE person_id = %s", "candidacies"),
            Dependent(
                "party_position",
                "SELECT id FROM party_position WHERE person_id = %s",
                "party positions",
            ),
        ),
    )
)

register(
    Kind(
        code="person_link",
        label="Profile link",
        title_field="url",
        can_create=True,
        rules=(link_fits_kind,),
        parents_query="SELECT person_id FROM person_link WHERE id = %s",
        refresh_parents=True,
        fields=(
            Field(
                "person_id",
                REF,
                "Person",
                required=True,
                targets=("person",),
                create_only=True,
                identity=True,
            ),
            Field(
                "link_kind_code",
                CODE,
                "Kind of link",
                required=True,
                list_name="link_type",
                create_only=True,
            ),
            Field("url", URL, "Link", required=True, create_only=True),
        ),
    )
)


# ---------------------------------------------------------------- offices


def end_kind_needs_end(values: dict[str, Any]) -> list[tuple[str, str]]:
    """A term that ended says when and how; one that did not says neither."""
    if values.get("end_kind_code") and not values.get("end_on"):
        return [("end_on", "give the end date when the term has an end kind")]
    if values.get("end_on") and not values.get("end_kind_code"):
        return [("end_kind_code", "give how the term ended (term_end, resigned, died, ...)")]
    return []


START_KINDS = ("elected", "by_election", "nominated", "elected_by_council")
_TERM_KEY = re.compile(r"[0-9a-z][0-9a-z._-]{0,39}")


def term_key_format(values: dict[str, Any]) -> list[tuple[str, str]]:
    """A term key is part of an ID: short, lower case, no spaces (2026, 2025-2030, 2031-bye)."""
    key = values.get("term_key")
    if key is not None and not _TERM_KEY.fullmatch(str(key)):
        return [("term_key", "use lower-case letters, digits, '-', '.' or '_' (like 2031-bye)")]
    return []


register(
    Kind(
        code="office_term",
        label="Office term",
        projection="office_term_current",
        can_create=True,
        # The holder and the post's place: their pages list the term, and a term cannot be
        # restored while either is withdrawn.
        parents_query=(
            "SELECT v.parent FROM office_term t JOIN post p ON p.id = t.post_id, "
            "LATERAL (VALUES (t.person_id), (p.place_id)) v(parent) WHERE t.id = %s"
        ),
        refresh_parents=True,
        search_query=(
            "SELECT e.public_id, coalesce(pc.name ->> 'en', '') || ' · ' || e.public_id, e.id "
            "FROM office_term t JOIN entity e ON e.id = t.id "
            "LEFT JOIN person_current pc ON pc.entity_id = t.person_id "
            "WHERE pc.name ->> 'en' ILIKE %s OR e.public_id ILIKE %s "
            "ORDER BY pc.name ->> 'en', e.public_id LIMIT %s"
        ),
        fields=(
            # The post and the term key make the term's ID; the House term is kept on the
            # term's page row (no claim), as the loader sets it.
            Field(
                "post_id",
                REF,
                "Post",
                required=True,
                targets=("post",),
                create_only=True,
                identity=True,
            ),
            Field(
                "legislature_term_id",
                REF,
                "House or council term",
                targets=("legislature_term",),
                create_only=True,
                identity=True,
            ),
            Field(
                "term_key",
                PLAIN,
                "Term key (only when two holders share one House term)",
                create_only=True,
                identity=True,
            ),
            Field(
                "person_id",
                REF,
                "Person",
                required=True,
                targets=("person",),
                create_only=True,
            ),
            Field(
                "party_id",
                REF,
                "Party",
                targets=("party",),
                literals=("independent",),
            ),
            Field("start_on", DATE, "Start date"),
            Field("start_kind_code", CODE, "How it began", codes=START_KINDS),
            Field("end_on", DATE, "End date"),
            Field("end_kind_code", CODE, "How it ended", list_name="end_kind"),
            Field("portfolio.en", TEXT, "Portfolio (English)"),
            Field("age_at_election", WHOLE, "Age when elected"),
            Field("age_at_start", WHOLE, "Age at the start"),
        ),
        rules=(end_not_before_start("start_on", "end_on"), end_kind_needs_end, term_key_format),
        extra={"one_sitting_holder": True},
    )
)


# ---------------------------------------------------------------- elections


def count_on_not_before_poll(values: dict[str, Any]) -> list[tuple[str, str]]:
    return end_not_before_start("poll_on", "count_on")(values)


def votes_within_electors(values: dict[str, Any]) -> list[tuple[str, str]]:
    """Stated figures of one contest agree with each other (no total is computed here)."""
    problems: list[tuple[str, str]] = []
    electors, polled = values.get("electors"), values.get("total_votes_polled")
    if isinstance(electors, int) and isinstance(polled, int) and polled > electors:
        problems.append(
            ("total_votes_polled", f"{polled} votes polled is more than {electors} electors")
        )
    if isinstance(polled, int):
        for key in ("valid_votes", "nota_votes", "rejected_votes", "tendered_votes"):
            figure = values.get(key)
            if isinstance(figure, int) and figure > polled:
                problems.append((key, f"{figure} is more than the {polled} votes polled"))
    return problems


def votes_add_up(values: dict[str, Any]) -> list[tuple[str, str]]:
    """A candidate's EVM and postal votes add up to the total the document states."""
    evm, postal, total = (values.get(k) for k in ("votes_evm", "votes_postal", "votes_total"))
    if not (isinstance(evm, int) and isinstance(postal, int) and isinstance(total, int)):
        return []
    if evm + postal != total:
        return [
            (
                "votes_total",
                f"the EVM ({evm}) and postal ({postal}) votes add up to {evm + postal}, "
                f"not {total}",
            )
        ]
    return []


RESULTS = ("won", "lost")
AUTHORITIES = ("eci", "sec")
# Stored election type: (ID kind, seat type of its contests), as the collection loader.
ELECTION_KINDS = {
    "ac_general": ("ac-general", "ac"),
    "ac_bye": ("ac-bye", "ac"),
    "pc_general": ("pc-general", "pc"),
    "pc_bye": ("pc-bye", "pc"),
    "lb_general": ("lb-general", "ward"),
    "lb_bye": ("lb-bye", "ward"),
}


def authority_fits_type(values: dict[str, Any]) -> list[tuple[str, str]]:
    """The State Election Commission runs local body polls; the ECI runs the others. A
    by-election names its seat (or ward) number, which goes into its ID."""
    problems: list[tuple[str, str]] = []
    authority, kind = values.get("authority_code"), values.get("election_type_code")
    if authority and kind and (authority == "sec") != str(kind).startswith("lb_"):
        problems.append(
            (
                "authority_code",
                "the State Election Commission runs local body polls, the ECI the others",
            )
        )
    if kind and str(kind).endswith("_bye") and values.get("seat_number") is None:
        problems.append(("seat_number", "a by-election names the seat or ward it fills"))
    if kind and not str(kind).endswith("_bye") and values.get("seat_number") is not None:
        problems.append(("seat_number", "only a by-election names one seat"))
    return problems


register(
    Kind(
        code="election",
        label="Election",
        projection="election_current",
        can_create=True,
        search_query=(
            "SELECT e.public_id, coalesce(c.name ->> 'en', e.public_id), e.id FROM entity e "
            "LEFT JOIN election_current c ON c.entity_id = e.id "
            "WHERE e.entity_type_code = 'election' "
            "AND (c.name ->> 'en' ILIKE %s OR e.public_id ILIKE %s) "
            "ORDER BY c.election_year DESC NULLS LAST, e.public_id LIMIT %s"
        ),
        fields=(
            # Authority, type, poll month (and a by-election's seat) make the ID.
            Field(
                "authority_code",
                CODE,
                "Authority",
                required=True,
                codes=AUTHORITIES,
                create_only=True,
                identity=True,
            ),
            Field(
                "election_type_code",
                CODE,
                "Election type",
                required=True,
                codes=tuple(ELECTION_KINDS),
                create_only=True,
                identity=True,
            ),
            Field(
                "seat_number",
                WHOLE,
                "Seat or ward number (by-elections)",
                create_only=True,
                identity=True,
            ),
            Field("name.en", TEXT, "Name (English)", required=True),
            Field("name.ml", TEXT, "Name (Malayalam)"),
            Field("poll_on", DATE, "Poll date", required=True),
            Field("count_on", DATE, "Counting date"),
        ),
        rules=(count_on_not_before_poll, authority_fits_type, at_least("seat_number", 1)),
        extra={"month_in_id": "poll_on"},
        blockers=(
            Dependent("contest", "SELECT id FROM contest WHERE election_id = %s", "contests"),
            Dependent("manifesto", "SELECT id FROM manifesto WHERE election_id = %s", "manifestos"),
        ),
    )
)

register(
    Kind(
        code="contest",
        label="Contest (one seat in one election)",
        can_create=True,
        search_query=(
            "SELECT e.public_id, coalesce(pc.name ->> 'en', '') || ' · ' "
            "|| coalesce(ec.name ->> 'en', ''), e.id FROM contest k "
            "JOIN entity e ON e.id = k.id "
            "LEFT JOIN place_current pc ON pc.entity_id = k.seat_id "
            "LEFT JOIN election_current ec ON ec.entity_id = k.election_id "
            "WHERE pc.name ->> 'en' ILIKE %s OR e.public_id ILIKE %s "
            "ORDER BY ec.election_year DESC NULLS LAST, e.public_id LIMIT %s"
        ),
        parents_query=(
            "SELECT v.parent FROM contest k, LATERAL (VALUES (k.election_id), (k.seat_id)) "
            "v(parent) WHERE k.id = %s"
        ),
        refresh_parents=True,
        fields=(
            Field(
                "election_id",
                REF,
                "Election",
                required=True,
                targets=("election",),
                create_only=True,
                identity=True,
            ),
            Field(
                "seat_id",
                REF,
                "Seat or ward",
                required=True,
                targets=("constituency", "ward"),
                create_only=True,
                identity=True,
            ),
            Field("electors", WHOLE, "Electors"),
            Field("total_votes_polled", WHOLE, "Votes polled (as stated)"),
            Field("nota_votes", WHOLE, "NOTA votes"),
            Field("rejected_votes", WHOLE, "Rejected votes"),
            Field("tendered_votes", WHOLE, "Tendered votes"),
            # Printed in the official report; the API computes its own total beside it.
            Field("valid_votes", WHOLE, "Valid votes, without NOTA (as stated)"),
        ),
        rules=(votes_within_electors,),
        dependents=(
            Dependent("candidacy", "SELECT id FROM candidacy WHERE contest_id = %s", "candidates"),
        ),
    )
)

register(
    Kind(
        code="candidacy",
        label="Candidacy",
        can_create=True,
        search_query=(
            "SELECT e.public_id, coalesce(p.name ->> 'en', '') || ' · ' || e.public_id, e.id "
            "FROM candidacy k JOIN entity e ON e.id = k.id "
            "LEFT JOIN person_current p ON p.entity_id = k.person_id "
            "WHERE p.name ->> 'en' ILIKE %s OR e.public_id ILIKE %s "
            "ORDER BY p.name ->> 'en', e.public_id LIMIT %s"
        ),
        parents_query=(
            "SELECT v.parent FROM candidacy k, LATERAL (VALUES (k.contest_id), (k.person_id)) "
            "v(parent) WHERE k.id = %s"
        ),
        refresh_parents=True,
        fields=(
            Field(
                "contest_id",
                REF,
                "Contest",
                required=True,
                targets=("contest",),
                create_only=True,
                identity=True,
            ),
            Field(
                "person_id",
                REF,
                "Person",
                required=True,
                targets=("person",),
                create_only=True,
                identity=True,
            ),
            Field("name_on_ballot", PLAIN, "Name on the ballot"),
            Field("honorific", CODE, "Title", codes=HONORIFICS),
            Field("party_id", REF, "Party", targets=("party",), literals=("independent",)),
            Field("symbol.en", TEXT, "Symbol (English)"),
            Field("age_at_election", WHOLE, "Age"),
            Field("category", CODE, "Category", list_name="category"),
            Field("votes_evm", WHOLE, "EVM votes"),
            Field("votes_postal", WHOLE, "Postal votes"),
            Field("votes_total", WHOLE, "Total votes (as stated)"),
            Field("result", CODE, "Declared result", codes=RESULTS),
        ),
        rules=(votes_add_up,),
        blockers=(
            Dependent(
                "affidavit", "SELECT id FROM affidavit WHERE candidacy_id = %s", "affidavits"
            ),
        ),
    )
)

HOUSES = ("lok_sabha", "state_assembly", "local_council")


def council_has_body(values: dict[str, Any]) -> list[tuple[str, str]]:
    """A council term names its local body; the Lok Sabha and an Assembly sit for a state."""
    body, place = values.get("body_code"), values.get("body_place_id")
    if body == "local_council" and place is None:
        return [("body_place_id", "a council term names its local body")]
    if body and body != "local_council" and place is not None:
        return [("body_place_id", "only a council term names a local body")]
    return []


register(
    Kind(
        code="legislature_term",
        label="House or council term",
        can_create=True,
        search_query=(
            "SELECT e.public_id, coalesce(pc.name ->> 'en', '') || ' · ' || k.body_code "
            "|| ' · ' || k.term_key, e.id FROM legislature_term k "
            "JOIN entity e ON e.id = k.id "
            "LEFT JOIN place_current pc ON pc.entity_id = k.body_place_id "
            "WHERE pc.name ->> 'en' ILIKE %s OR e.public_id ILIKE %s "
            "ORDER BY k.term_key DESC, e.public_id LIMIT %s"
        ),
        parents_query="SELECT body_place_id FROM legislature_term WHERE id = %s",
        fields=(
            # The House, its place (a council's local body) and the term key make the ID.
            Field(
                "body_code",
                CODE,
                "House",
                required=True,
                codes=HOUSES,
                create_only=True,
                identity=True,
            ),
            Field(
                "body_place_id",
                REF,
                "Local body (a council term)",
                targets=("local_body",),
                create_only=True,
                identity=True,
            ),
            Field(
                "term_key",
                PLAIN,
                "Term key (default: the election's year or the first sitting's)",
                create_only=True,
                identity=True,
            ),
            Field("name.en", TEXT, "Name (English)"),
            Field("name.ml", TEXT, "Name (Malayalam)"),
            Field("start_on", DATE, "First sitting"),
            Field("end_on", DATE, "Dissolved or ended"),
            Field("seat_count", WHOLE, "Seats"),
            Field("election_id", REF, "Election", targets=("election",)),
            Field("ruling_front_id", REF, "Ruling front", targets=("front",)),
        ),
        rules=(end_not_before_start("start_on", "end_on"), term_key_format, council_has_body),
        blockers=(
            Dependent(
                "office_term",
                "SELECT entity_id FROM office_term_current WHERE legislature_term_id = %s",
                "office terms",
            ),
        ),
    )
)


# ---------------------------------------------------------------- parties and fronts

_COLOUR = re.compile(r"#?([0-9A-Fa-f]{6})")


def tidy_colour(value: Any) -> Any:
    """`#1A2B3C`, `1a2b3c` -> `#1a2b3c` (the loader's form); anything else is left for the
    colour rule to refuse."""
    found = _COLOUR.fullmatch(value.strip()) if isinstance(value, str) else None
    return f"#{found.group(1).lower()}" if found else value


def colour_format(values: dict[str, Any]) -> list[tuple[str, str]]:
    colour = values.get("colour_hex")
    if colour is not None and not (
        isinstance(colour, str) and re.fullmatch(r"#[0-9a-f]{6}", colour)
    ):
        return [("colour_hex", f"a colour is six hex digits such as #1a2b3c, got {colour!r}")]
    return []


def _named_search(entity_type: str) -> str:
    """Parties and fronts by short or full name as their claims show them (a withdrawn one is
    found too, so it can be restored), or by ID. Takes (pattern, pattern, limit)."""
    if entity_type not in ("party", "front"):
        raise ValueError(entity_type)
    return (
        "WITH shown AS (SELECT DISTINCT ON (c.entity_id, c.field_key) c.entity_id, "  # noqa: S608 - entity_type is one of two literals, checked above
        "c.field_key, c.value #>> '{}' AS v FROM claim c JOIN entity e ON e.id = c.entity_id "
        f"WHERE e.entity_type_code = '{entity_type}' "
        "AND c.field_key IN ('name.en', 'short_name.en') "
        "ORDER BY c.entity_id, c.field_key, c.valid_from DESC, c.chain_seq DESC) "
        "SELECT e.public_id, coalesce(max(s.v) FILTER (WHERE s.field_key = 'short_name.en'), "
        "'') || ' · ' || coalesce(max(s.v) FILTER (WHERE s.field_key = 'name.en'), ''), e.id "
        "FROM shown s JOIN entity e ON e.id = s.entity_id GROUP BY e.id, e.public_id "
        "HAVING bool_or(s.v ILIKE %s) OR e.public_id ILIKE %s ORDER BY 2, 1 LIMIT %s"
    )


_TEXT_SEARCH: dict[str, str | tuple[str, ...]] = {
    "organisation": ("name.", "short_name."),
    "promise": "promise_text.",
    "government_claim": "statement.",
    "work": "title.",
    "field_observation": "observation.",
    "affidavit": "name_in_affidavit",
    "affidavit_education": "qualification.",
    "affidavit_case": "case_number",
    "fund_scheme": "name.",
    "loan": "lender_name.",
    "entity_image": "alt.",
    "council_decision": ("subject.", "decision."),
}


def _text_search(entity_type: str) -> str:
    """Records by the text their claims show (any language), or by ID. A withdrawn record is
    found too, so it can be restored. Takes (pattern, pattern, limit)."""
    found = _TEXT_SEARCH[entity_type]  # literals from the table above, never user input
    prefixes = (found,) if isinstance(found, str) else found
    keys = " OR ".join(f"c.field_key LIKE '{prefix}%%'" for prefix in prefixes)
    return (
        "WITH shown AS (SELECT DISTINCT ON (c.entity_id, c.field_key) c.entity_id, "  # noqa: S608 - literals from _TEXT_SEARCH
        "c.value #>> '{}' AS v FROM claim c JOIN entity e ON e.id = c.entity_id "
        f"WHERE e.entity_type_code = '{entity_type}' AND ({keys}) "
        "ORDER BY c.entity_id, c.field_key, c.valid_from DESC, c.chain_seq DESC) "
        "SELECT e.public_id, coalesce(string_agg(s.v, ' · ' ORDER BY s.v), e.public_id), e.id "
        f"FROM entity e LEFT JOIN shown s ON s.entity_id = e.id "
        f"WHERE e.entity_type_code = '{entity_type}' GROUP BY e.id, e.public_id "
        "HAVING bool_or(s.v ILIKE %s) OR e.public_id ILIKE %s ORDER BY 1 LIMIT %s"
    )


# Records that name a party or front through an identity column (not a claim).
_ISSUED = Dependent("manifesto", "SELECT id FROM manifesto WHERE issuer_id = %s", "manifestos")

register(
    Kind(
        code="party",
        label="Party",
        projection="party_current",
        can_create=True,
        search_query=_named_search("party"),
        fields=(
            Field("short_name.en", TEXT, "Short name (English)", required=True),
            Field("name.en", TEXT, "Full name (English)"),
            Field("name.ml", TEXT, "Full name (Malayalam)"),
            Field("recognition_code", CODE, "Recognition", list_name="recognition"),
            Field("colour_hex", PLAIN, "Colour", normalise=tidy_colour),
            Field("symbol.en", TEXT, "Symbol (English)"),
            Field("symbol.ml", TEXT, "Symbol (Malayalam)"),
        ),
        rules=(colour_format,),
        dependents=(
            Dependent(
                "front_membership",
                "SELECT id FROM front_membership WHERE party_id = %s",
                "front memberships",
            ),
        ),
        blockers=(
            _ISSUED,
            Dependent(
                "party_position",
                "SELECT id FROM party_position WHERE party_id = %s",
                "party positions",
            ),
        ),
        extra={"state": "in"},
    )
)

register(
    Kind(
        code="front",
        label="Front (alliance)",
        projection="party_current",
        can_create=True,
        search_query=_named_search("front"),
        fields=(
            Field("short_name.en", TEXT, "Short name (English)", required=True),
            Field("name.en", TEXT, "Full name (English)"),
            Field("name.ml", TEXT, "Full name (Malayalam)"),
        ),
        dependents=(
            Dependent(
                "front_membership",
                "SELECT id FROM front_membership WHERE front_id = %s",
                "members",
            ),
        ),
        blockers=(_ISSUED,),
        extra={"state": "in"},
    )
)

register(
    Kind(
        code="front_membership",
        label="Party in a front",
        can_create=True,
        search_query=(
            "SELECT e.public_id, coalesce(p.short_name ->> 'en', '') || ' in ' "
            "|| coalesce(f.short_name ->> 'en', '') || ' from ' || m.membership_key, e.id "
            "FROM front_membership m JOIN entity e ON e.id = m.id "
            "LEFT JOIN party_current p ON p.entity_id = m.party_id "
            "LEFT JOIN party_current f ON f.entity_id = m.front_id "
            "WHERE p.short_name ->> 'en' ILIKE %s OR f.short_name ->> 'en' ILIKE %s "
            "ORDER BY 2 LIMIT %s"
        ),
        parents_query=(
            "SELECT v.parent FROM front_membership m, "
            "LATERAL (VALUES (m.front_id), (m.party_id)) v(parent) WHERE m.id = %s"
        ),
        refresh_parents=True,
        fields=(
            Field(
                "front_id",
                REF,
                "Front",
                required=True,
                targets=("front",),
                create_only=True,
                identity=True,
            ),
            Field(
                "party_id",
                REF,
                "Party",
                required=True,
                targets=("party",),
                create_only=True,
                identity=True,
            ),
            # Part of the ID (a party may leave and rejoin), and a claim like the loader's.
            Field("from_on", DATE, "Joined on", required=True, create_only=True),
            Field("to_on", DATE, "Left on"),
        ),
        rules=(end_not_before_start("from_on", "to_on"),),
        extra={"state": "in", "one_front_at_a_time": True},
    )
)

# The levels a party role may have (decision D18).
PARTY_ROLE_LEVELS = ("national", "state", "district", "block", "local")


def role_named(values: dict[str, Any]) -> list[tuple[str, str]]:
    """A new party position names its role: a party role from the party's list, or at least
    the role in English (positions from before alter 0021)."""
    if values.get("party_role_id") or values.get("role.en"):
        return []
    return [("party_role_id", "choose the party role (or give the role in English)")]


register(
    Kind(
        code="party_role",
        label="Party role (a role inside a party, such as State Secretary)",
        can_create=True,
        title_field="name.en",
        parents_query="SELECT party_id FROM party_role WHERE id = %s",
        extra={"state": "in"},  # a role belongs to its party, which is national
        fields=(
            Field(
                "party_id",
                REF,
                "Party",
                required=True,
                targets=("party",),
                create_only=True,
                identity=True,
            ),
            Field(
                "name.en",
                TEXT,
                "Role (English)",
                required=True,
                placeholder="State Secretary",
                help="The role as the party names it, without the party's name.",
            ),
            Field(
                "name.ml",
                TEXT,
                "Role (Malayalam)",
                placeholder="സംസ്ഥാന സെക്രട്ടറി",
                help="In Malayalam script.",
            ),
            Field(
                "level_code",
                CODE,
                "Level",
                codes=PARTY_ROLE_LEVELS,
                placeholder="Choose the level",
                help="National, state, district, block or local (mandalam or ward).",
            ),
        ),
    )
)


register(
    Kind(
        code="party_position",
        label="Party position (a role inside a party, never a government office)",
        can_create=True,
        search_query=(
            "SELECT e.public_id, coalesce(pc.name ->> 'en', '') || ' · ' "
            "|| coalesce(p.short_name ->> 'en', '') || ' · ' || k.position_key, e.id "
            "FROM party_position k JOIN entity e ON e.id = k.id "
            "LEFT JOIN person_current pc ON pc.entity_id = k.person_id "
            "LEFT JOIN party_current p ON p.entity_id = k.party_id "
            "WHERE pc.name ->> 'en' ILIKE %s OR e.public_id ILIKE %s "
            "ORDER BY 2 LIMIT %s"
        ),
        # Restored only while its party and person are live.
        parents_query=(
            "SELECT v.parent FROM party_position k, "
            "LATERAL (VALUES (k.party_id), (k.person_id)) v(parent) WHERE k.id = %s"
        ),
        fields=(
            Field(
                "party_id",
                REF,
                "Party",
                required=True,
                targets=("party",),
                create_only=True,
                identity=True,
            ),
            Field(
                "person_id",
                REF,
                "Person",
                required=True,
                targets=("person",),
                create_only=True,
                identity=True,
            ),
            # The party role held (alter 0021): picked from the party's roles. Positions from
            # before it name the role only as text.
            Field(
                "party_role_id",
                REF,
                "Party role",
                targets=("party_role",),
                create_only=True,
                identity=True,
                placeholder="Search the party's roles",
            ),
            # The role and its start year make the key inside the ID; the role may still be
            # corrected later (the ID keeps the first spelling). Filled from the party role
            # when one is chosen.
            Field("role.en", TEXT, "Role (English)"),
            Field("role.ml", TEXT, "Role (Malayalam)"),
            Field("start_on", DATE, "From"),
            Field("end_on", DATE, "Until"),
        ),
        rules=(end_not_before_start("start_on", "end_on"), role_named),
    )
)


# ---------------------------------------------------------------- places


def _place_search(entity_type: str) -> str:
    """Places of one kind by the name their page shows, or by ID (a withdrawn one by ID).
    Takes (pattern, pattern, limit)."""
    if entity_type not in ("constituency", "local_body", "ward", "district", "state"):
        raise ValueError(entity_type)
    return (
        "SELECT e.public_id, coalesce(pc.name ->> 'en', pc.slug, e.public_id), e.id "  # noqa: S608 - entity_type is one of five literals, checked above
        "FROM entity e LEFT JOIN place_current pc ON pc.entity_id = e.id "
        f"WHERE e.entity_type_code = '{entity_type}' "
        "AND (pc.name ->> 'en' ILIKE %s OR e.public_id ILIKE %s) ORDER BY 2, 1 LIMIT %s"
    )


def _uses(table: str, column: str, label: str, kind: str | None = None) -> Dependent:
    return Dependent(kind or table, f"SELECT id FROM {table} WHERE {column} = %s", label)  # noqa: S608 - names from this module


# What hangs on any place: office terms of its posts, promises and works placed there,
# fund positions and government claims about it, its photos.
_PLACE_USES = (
    Dependent(
        "office_term",
        "SELECT t.id FROM office_term t JOIN post p ON p.id = t.post_id WHERE p.place_id = %s",
        "office terms",
    ),
    _uses("promise_place", "place_id", "promise places"),
    _uses("work_place", "place_id", "work places"),
    _uses("fund_position", "recipient_id", "fund positions"),
    _uses("government_claim", "subject_id", "government claims"),
)
_PLACE_IMAGES = _uses("entity_image", "subject_id", "photos")
_PLACE_BOUNDARIES = _uses("boundary", "place_id", "boundaries")
_IS_PC = (
    "SELECT 1 FROM place_current WHERE public_id = %s AND seat_type_code = 'pc'",
    "is not a Lok Sabha seat",
)
_IS_BLOCK = (
    "SELECT 1 FROM place_current WHERE public_id = %s AND local_body_type_code = 'bp'",
    "is not a block panchayat",
)
# A place's posts are its own: withdrawn with it (cascade). A post's live terms still block.
_PLACE_POSTS = _uses("post", "place_id", "posts")
_LGD = re.compile(r"[0-9A-Za-z]{1,20}")


def lgd_format(values: dict[str, Any]) -> list[tuple[str, str]]:
    code = values.get("lgd_code")
    if code is not None and not (isinstance(code, str) and _LGD.fullmatch(code)):
        return [("lgd_code", f"an LGD code is letters and digits only, got {code!r}")]
    return []


# The keys inside a place's ID: given when the place is added, never changed (IDs never
# change; to fix one, withdraw the place and add the right one). They are stored as claims
# too, so the page cites the document that gives them (an identifying code needs a source).
_DELIMITATION = Field(
    "delimitation_year", YEAR, "Delimitation year", required=True, create_only=True
)

register(
    Kind(
        code="constituency",
        label="Constituency (seat)",
        projection="place_current",
        search_query=_place_search("constituency"),
        can_create=True,
        fields=(
            Field(
                "seat_type_code",
                CODE,
                "Lok Sabha (pc) or Assembly (ac)",
                required=True,
                codes=("pc", "ac"),
                create_only=True,
            ),
            Field("eci_number", WHOLE, "Seat number (ECI)", required=True, create_only=True),
            _DELIMITATION,
            Field("name.en", TEXT, "Name (English)", required=True),
            Field("name.ml", TEXT, "Name (Malayalam)"),
            Field("reservation_code", CODE, "Reserved for", list_name="reservation_seat"),
            Field(
                "parent_pc_id",
                REF,
                "Lok Sabha seat it lies in",
                targets=("constituency",),
                target_check=_IS_PC,
            ),
        ),
        rules=(at_least("eci_number", 1), at_least("delimitation_year", 1950)),
        dependents=(_PLACE_IMAGES, _PLACE_BOUNDARIES, _PLACE_POSTS),
        blockers=(
            _uses("contest", "seat_id", "contests"),
            _uses("place_overlap", "assembly_seat_id", "overlapping wards and bodies"),
            *_PLACE_USES,
        ),
        extra={"parent_for_assembly_seats": True},
    )
)

register(
    Kind(
        code="local_body",
        label="Local body",
        projection="place_current",
        search_query=_place_search("local_body"),
        can_create=True,
        fields=(
            Field(
                "type_code",
                CODE,
                "Type",
                required=True,
                list_name="body_type",
                create_only=True,
            ),
            Field("lgd_code", PLAIN, "LGD code", required=True, create_only=True),
            Field("name.en", TEXT, "Name (English)", required=True),
            Field("name.ml", TEXT, "Name (Malayalam)"),
            Field(
                "block_panchayat_id",
                REF,
                "Block panchayat",
                targets=("local_body",),
                target_check=_IS_BLOCK,
            ),
        ),
        dependents=(
            _uses("ward", "local_body_id", "wards"),
            _uses("place_overlap", "place_id", "Assembly seat overlaps"),
            _uses("local_body_district", "local_body_id", "district links"),
            _PLACE_IMAGES,
            _PLACE_BOUNDARIES,
            _PLACE_POSTS,
        ),
        blockers=(
            _uses("legislature_term", "body_place_id", "council terms"),
            _uses("loan", "borrower_local_body_id", "loans"),
            _uses("manifesto", "scope_place_id", "manifestos"),
            _uses("council_meeting", "local_body_id", "council meetings"),
            *_PLACE_USES,
        ),
        rules=(lgd_format,),
        extra={"not_itself": ("block_panchayat_id",)},
    )
)

register(
    Kind(
        code="ward",
        label="Ward",
        projection="place_current",
        search_query=_place_search("ward"),
        parents_query="SELECT local_body_id FROM ward WHERE id = %s",
        refresh_parents=True,
        can_create=True,
        fields=(
            # A ward is its body, the delimitation and its number: the 2025 renumbering
            # reused numbers, so a ward is never matched across delimitations by number.
            Field(
                "local_body_id",
                REF,
                "Local body",
                required=True,
                targets=("local_body",),
                create_only=True,
                identity=True,
            ),
            _DELIMITATION,
            Field("ward_number", WHOLE, "Ward number", required=True, create_only=True),
            Field("name.en", TEXT, "Name (English)"),
            Field("name.ml", TEXT, "Name (Malayalam)"),
            Field("reservation_code", CODE, "Reserved for", list_name="reservation_ward"),
            Field("effective_from", DATE, "In force from"),
            Field("effective_to", DATE, "In force until"),
        ),
        rules=(
            end_not_before_start("effective_from", "effective_to"),
            at_least("ward_number", 1),
            at_least("delimitation_year", 1950),
        ),
        dependents=(
            _uses("place_overlap", "place_id", "Assembly seat overlaps"),
            _uses("pin_code_ward", "ward_id", "PIN codes"),
            _PLACE_IMAGES,
            _PLACE_BOUNDARIES,
            _PLACE_POSTS,
        ),
        blockers=(
            _uses("contest", "seat_id", "contests"),
            _uses("field_observation", "ward_id", "field observations"),
            _uses("manifesto", "scope_place_id", "manifestos"),
            *_PLACE_USES,
        ),
    )
)

register(
    Kind(
        code="district",
        label="District",
        projection="place_current",
        search_query=_place_search("district"),
        can_create=True,
        fields=(
            Field("lgd_code", PLAIN, "LGD code", required=True, create_only=True),
            Field("name.en", TEXT, "Name (English)", required=True),
            Field("name.ml", TEXT, "Name (Malayalam)"),
        ),
        rules=(lgd_format,),
        dependents=(_PLACE_IMAGES, _PLACE_BOUNDARIES, _PLACE_POSTS),
        blockers=(_uses("local_body_district", "district_id", "local bodies"), *_PLACE_USES),
    )
)

# The states come from bootstrap.sql, so none is added here; an editor gives the name a source.
register(
    Kind(
        code="state",
        label="State",
        projection="place_current",
        search_query=_place_search("state"),
        fields=(
            Field("name.en", TEXT, "Name (English)", required=True),
            Field("name.ml", TEXT, "Name (Malayalam)"),
        ),
        dependents=(_PLACE_IMAGES, _PLACE_BOUNDARIES, _PLACE_POSTS),
        blockers=(
            Dependent(
                "constituency",
                "SELECT e.id FROM entity e JOIN entity s ON s.state_code = e.state_code "
                "WHERE s.id = %s AND e.entity_type_code = 'constituency'",
                "seats",
            ),
            _uses("legislature_term", "body_place_id", "house terms"),
            *_PLACE_USES,
        ),
    )
)


# ---------------------------------------------------------------- posts
# A post is an office at a place (the MLA of a seat, the member of a ward, each minister of
# the state). It holds no facts of its own beyond its role: the people are office terms. Its
# place, role and key are its ID. The role must fit the place (an MP sits for a Lok Sabha
# seat, a ward member for a ward, a minister for the state).

COMMITTEE_ROLES = ("standing_committee_chairperson", "standing_committee_member")
# The kind of place each role sits for: an entity type, and for seats the seat type.
ROLE_PLACES: dict[str, tuple[str, str | None]] = {
    "mp": ("constituency", "pc"),
    "mla": ("constituency", "ac"),
    "chief_minister": ("state", None),
    "minister": ("state", None),
    "ward_member": ("ward", None),
    "councillor": ("ward", None),
    "president": ("local_body", None),
    "vice_president": ("local_body", None),
    "chairperson": ("local_body", None),
    "vice_chairperson": ("local_body", None),
    "mayor": ("local_body", None),
    "deputy_mayor": ("local_body", None),
    **dict.fromkeys(COMMITTEE_ROLES, ("local_body", None)),
}
KEYED_ROLES = (*COMMITTEE_ROLES,)  # one post per committee: the key names it
ROLE_PLACES_KINDS = ("state", "district", "constituency", "local_body", "ward")

register(
    Kind(
        code="post",
        label="Post (an office at a place)",
        can_create=True,
        search_query=(
            "SELECT e.public_id, coalesce(pc.name ->> 'en', pe.public_id) || ' · ' || p.role_code "
            "|| CASE WHEN p.post_key <> '' THEN ' · ' || p.post_key ELSE '' END, e.id "
            "FROM post p JOIN entity e ON e.id = p.id JOIN entity pe ON pe.id = p.place_id "
            "LEFT JOIN place_current pc ON pc.entity_id = p.place_id "
            "WHERE pc.name ->> 'en' ILIKE %s OR e.public_id ILIKE %s ORDER BY 2 LIMIT %s"
        ),
        parents_query="SELECT place_id FROM post WHERE id = %s",
        fields=(
            Field(
                "place_id",
                REF,
                "Place",
                required=True,
                targets=tuple(ROLE_PLACES_KINDS),
                create_only=True,
                identity=True,
            ),
            # The role is a claim too, so the post cites the document that creates it.
            Field(
                "role_code",
                CODE,
                "Role",
                required=True,
                list_name="post",
                codes=COMMITTEE_ROLES,
                create_only=True,
            ),
            Field(
                "post_key",
                PLAIN,
                "Which one (the ministry, or the committee)",
                create_only=True,
                identity=True,
            ),
        ),
        blockers=(_uses("office_term", "post_id", "office terms"),),
    )
)


# ---------------------------------------------------------------- manifestos and promises
# A promise's status is never a field: it is worked out from its evidence links (rule 6).


_PLACE_KINDS = ("state", "district", "constituency", "local_body", "ward")


def needs_text(prefix: str, what: str) -> Rule:
    """At least one language of a text map is given (a promise, a statement, an observation
    says something)."""

    def rule(values: dict[str, Any]) -> list[tuple[str, str]]:
        keys = [f"{prefix}.{lang}" for lang in LANGUAGES]
        if any(values.get(k) for k in keys):
            return []
        return [(keys[0], f"give the {what} in at least one language")]

    return rule


register(
    Kind(
        code="manifesto",
        label="Manifesto",
        can_create=True,
        search_query=(
            "SELECT e.public_id, coalesce(i.short_name ->> 'en', p.name ->> 'en', '') || ' · ' "
            "|| coalesce(ec.name ->> 'en', ''), e.id FROM manifesto m "
            "JOIN entity e ON e.id = m.id "
            "LEFT JOIN party_current i ON i.entity_id = m.issuer_id "
            "LEFT JOIN person_current p ON p.entity_id = m.issuer_id "
            "LEFT JOIN election_current ec ON ec.entity_id = m.election_id "
            "WHERE coalesce(i.short_name ->> 'en', p.name ->> 'en') ILIKE %s "
            "OR e.public_id ILIKE %s ORDER BY 2, 1 LIMIT %s"
        ),
        parents_query=(
            "SELECT v.parent FROM manifesto m, LATERAL (VALUES (m.election_id), (m.issuer_id)) "
            "v(parent) WHERE m.id = %s"
        ),
        fields=(
            # Election, issuer, the place it covers and its language make the ID.
            Field(
                "election_id",
                REF,
                "Election",
                required=True,
                targets=("election",),
                create_only=True,
                identity=True,
            ),
            Field(
                "issuer_id",
                REF,
                "Issued by (party, front or person)",
                required=True,
                targets=("party", "front", "person"),
                create_only=True,
                identity=True,
            ),
            Field(
                "scope_place_id",
                REF,
                "Local body or ward it covers (a local manifesto)",
                targets=("local_body", "ward"),
                create_only=True,
                identity=True,
            ),
            Field(
                "language_tag",
                CODE,
                "Language it is written in",
                required=True,
                codes=LANGUAGES,
                create_only=True,
            ),
            Field("title.en", TEXT, "Title (English)"),
            Field("title.ml", TEXT, "Title (Malayalam)"),
            Field("issued_on", DATE, "Released on"),
            Field("page_count", WHOLE, "Pages"),
            Field("how_obtained_code", CODE, "How we got it", list_name="manifesto_how"),
        ),
        dependents=(_uses("promise", "manifesto_id", "promises"),),
    )
)

register(
    Kind(
        code="promise",
        label="Promise",
        projection="promise_current",
        can_create=True,
        search_query=_text_search("promise"),
        parents_query="SELECT manifesto_id FROM promise WHERE id = %s",
        refresh_parents=True,
        fields=(
            # The manifesto and the promise's number in it make the ID.
            Field(
                "manifesto_id",
                REF,
                "Manifesto",
                required=True,
                targets=("manifesto",),
                create_only=True,
                identity=True,
            ),
            Field(
                "sequence_no",
                WHOLE,
                "Number in the manifesto",
                required=True,
                create_only=True,
                identity=True,
            ),
            Field("promise_text.en", TEXT, "Promise (English)"),
            Field("promise_text.ml", TEXT, "Promise (Malayalam)"),
            Field(
                "translation_method_code",
                CODE,
                "How it was translated",
                list_name="translation_method",
            ),
            Field("topic_code", CODE, "Topic", list_name="topic"),
            Field("department_id", REF, "Department", targets=("organisation",)),
            Field("department_name.en", TEXT, "Department (as written, when not on record)"),
            Field("target_quantity", NUMBER, "Target (number)"),
            Field("target_unit_code", CODE, "Target unit", list_name="target_unit"),
            Field("due_on", DATE, "Due by"),
        ),
        rules=(at_least("sequence_no", 1), needs_text("promise_text", "promise")),
        dependents=(
            _uses("promise_place", "promise_id", "places"),
            _uses("evidence_link", "promise_id", "evidence"),
            _uses("government_claim", "subject_id", "government statements"),
        ),
        extra={
            "go_together": {
                "target_quantity": ("target_unit_code", "a target needs both a number and a unit")
            },
            "one_of": {
                "department_id": (
                    "department_name.en",
                    "name the department either as a record or as written, not both",
                )
            },
            "original_text": (
                "SELECT m.manifesto_key FROM promise p JOIN manifesto m ON m.id = p.manifesto_id "
                "WHERE p.id = %s"
            ),
        },
    )
)

register(
    Kind(
        code="promise_place",
        label="Place a promise applies to",
        can_create=True,
        search_query=(
            "SELECT e.public_id, coalesce(pc.name ->> 'en', '') || ' · ' || pe.public_id, e.id "
            "FROM promise_place x JOIN entity e ON e.id = x.id "
            "JOIN entity pe ON pe.id = x.promise_id "
            "LEFT JOIN place_current pc ON pc.entity_id = x.place_id "
            "WHERE pc.name ->> 'en' ILIKE %s OR e.public_id ILIKE %s ORDER BY 2 LIMIT %s"
        ),
        parents_query=(
            "SELECT v.parent FROM promise_place x, "
            "LATERAL (VALUES (x.promise_id), (x.place_id)) v(parent) WHERE x.id = %s"
        ),
        fields=(
            Field(
                "promise_id",
                REF,
                "Promise",
                required=True,
                targets=("promise",),
                create_only=True,
                identity=True,
            ),
            # Part of the ID, and a claim like the loader's.
            Field("place_id", REF, "Place", required=True, targets=_PLACE_KINDS, create_only=True),
        ),
    )
)

register(
    Kind(
        code="evidence_link",
        label="Evidence for a promise",
        can_create=True,
        search_query=(
            "SELECT e.public_id, x.evidence_key, e.id FROM evidence_link x "
            "JOIN entity e ON e.id = x.id "
            "WHERE x.evidence_key ILIKE %s OR e.public_id ILIKE %s "
            "ORDER BY e.public_id LIMIT %s"
        ),
        parents_query=(
            "SELECT v.parent FROM evidence_link x, "
            "LATERAL (VALUES (x.promise_id), (x.work_id)) v(parent) "
            "WHERE x.id = %s AND v.parent IS NOT NULL"
        ),
        fields=(
            Field(
                "promise_id",
                REF,
                "Promise",
                required=True,
                targets=("promise",),
                create_only=True,
                identity=True,
            ),
            # The kind and date of the document's event and the work it names are part of the
            # link (its ID names them, and pages read the work from the link): to change one,
            # withdraw the link and add the right one.
            Field(
                "event_type_code",
                CODE,
                "What the document records",
                required=True,
                list_name="evidence_event",
                create_only=True,
            ),
            Field("event_on", DATE, "Dated", required=True, create_only=True),
            Field("work_id", REF, "Work it names", targets=("work",), create_only=True),
            Field("documented_quantity", NUMBER, "Quantity it documents"),
            Field("order_target", NUMBER, "Target in the order"),
            Field("is_cumulative", BOOL, "Quantity is a running total"),
        ),
        extra={
            "dated_by": "event_on",  # as the loader: the link holds from the event
            # A link added again after a withdrawal gets ~2, ~3: only one of them may be live.
            "twins": (
                "SELECT o.id, oe.public_id FROM evidence_link x JOIN evidence_link o "
                "ON o.promise_id = x.promise_id AND o.evidence_source_id = x.evidence_source_id "
                "AND split_part(o.evidence_key, '~', 1) = split_part(x.evidence_key, '~', 1) "
                "AND o.id <> x.id JOIN entity oe ON oe.id = o.id WHERE x.id = %s"
            ),
        },
    )
)

register(
    Kind(
        code="government_claim",
        label="Government statement",
        can_create=True,
        search_query=_text_search("government_claim"),
        parents_query="SELECT subject_id FROM government_claim WHERE id = %s",
        # Shown beside the documented status, never merged into it. Its document is the
        # request's source; the subject and the statement's words and date make the ID.
        fields=(
            Field(
                "subject_id",
                REF,
                "About (a promise or a place)",
                required=True,
                targets=("promise", *_PLACE_KINDS),
                create_only=True,
                identity=True,
            ),
            Field("issued_by.en", TEXT, "Issued by"),
            Field("statement.en", TEXT, "Statement (English)"),
            Field("statement.ml", TEXT, "Statement (Malayalam)"),
            Field("issued_on", DATE, "Issued on"),
            Field("period_from", DATE, "Period from"),
            Field("period_to", DATE, "Period to"),
            Field("stated_figure", NUMBER, "Figure it states"),
            Field("stated_total", NUMBER, "Total it states"),
        ),
        rules=(
            end_not_before_start("period_from", "period_to"),
            needs_text("statement", "statement"),
        ),
    )
)


# ---------------------------------------------------------------- works and money
# A work's status and its sanctioned, released and spent totals are never fields: they are
# worked out from its money events (rules 5 and 6).

_IS_AC = (
    "SELECT 1 FROM place_current WHERE public_id = %s AND seat_type_code = 'ac'",
    "is not an Assembly seat",
)
AMOUNT_BASES = ("transaction", "cumulative", "revised_total")

register(
    Kind(
        code="work",
        label="Work (project)",
        projection="work_current",
        can_create=True,
        search_query=_text_search("work"),
        parents_query="SELECT place_id FROM work_place WHERE work_id = %s",
        fields=(
            Field("title.en", TEXT, "Title (English)", required=True),
            Field("title.ml", TEXT, "Title (Malayalam)"),
            # The fund and the seat are part of the work's ID (as the loader mints it).
            Field(
                "scheme_id",
                REF,
                "Fund scheme",
                required=True,
                targets=("fund_scheme",),
                create_only=True,
            ),
            Field(
                "assembly_seat_id",
                REF,
                "Assembly seat",
                required=True,
                targets=("constituency",),
                target_check=_IS_AC,
                create_only=True,
                identity=True,
            ),
            Field("sanction_financial_year_start", CODE, "Year sanctioned", list_name="fy"),
            Field("project_reference", PLAIN, "Order number"),
            Field("implementing_office_name.en", TEXT, "Carried out by (office)"),
            Field("implementing_office_name.ml", TEXT, "Carried out by (office, Malayalam)"),
            Field("location_description.en", TEXT, "Where (as written)"),
            Field("proposed_by_name", PLAIN, "Proposed by (as written)"),
            # The MP or MLA who recommended the work, only when a document names them
            # (an MPLADS "Works Recommended" report lists the recommending MP).
            Field("proposed_by_person_id", REF, "Proposed by (person)", targets=("person",)),
            Field("recommended_on", DATE, "Recommended on"),
            Field("category_code", CODE, "Work category", list_name="work_category"),
            Field(
                "is_multi_seat",
                BOOL,
                "Spans several seats (left out of seat totals)",
                required_on_create=True,
            ),
            Field(
                "place_not_stated",
                BOOL,
                "The official record names no place",
                help="Only for a work without a place: it says why the place is empty.",
            ),
            Field("planned_start_on", DATE, "Planned start"),
            Field("due_on", DATE, "Due by"),
        ),
        rules=(end_not_before_start("planned_start_on", "due_on"),),
        # One work per order number within a fund (the loader's alias).
        extra={
            "external_key": ("project_reference", "work_order_reference", "scheme_id"),
            "only_without_place": "place_not_stated",
        },
        dependents=(
            _uses("money_event", "work_id", "money events"),
            _uses("work_place", "work_id", "places"),
            _uses("field_observation", "work_id", "site checks"),
        ),
        blockers=(_uses("evidence_link", "work_id", "promise evidence"),),
    )
)

register(
    Kind(
        code="money_event",
        label="Money event (order, release, bill, certificate)",
        can_create=True,
        search_query=(
            "SELECT e.public_id, x.event_key, e.id FROM money_event x "
            "JOIN entity e ON e.id = x.id "
            "WHERE x.event_key ILIKE %s OR e.public_id ILIKE %s ORDER BY e.public_id LIMIT %s"
        ),
        parents_query="SELECT work_id FROM money_event WHERE id = %s",
        fields=(
            Field(
                "work_id",
                REF,
                "Work",
                required=True,
                targets=("work",),
                create_only=True,
                identity=True,
            ),
            # The kind of step, its date and its order are the event's identity (a corrected
            # amount supersedes; it is never a second step): to change one, withdraw the
            # event and add the right one.
            Field(
                "event_type_code",
                CODE,
                "Step",
                required=True,
                list_name="event_type",
                create_only=True,
            ),
            Field("event_on", DATE, "Dated", required=True, create_only=True),
            Field("order_reference", PLAIN, "Order number", create_only=True),
            Field("amount_paise", PAISE, "Amount (paise)"),
            Field("amount_basis_code", CODE, "The amount is", codes=AMOUNT_BASES),
            Field("stage_in_record_code", CODE, "Stage the record names", list_name="stage"),
        ),
        extra={
            "dated_by": "event_on",
            "twins": (
                "SELECT o.id, oe.public_id FROM money_event x JOIN money_event o "
                "ON o.work_id = x.work_id "
                "AND split_part(o.event_key, '~', 1) = split_part(x.event_key, '~', 1) "
                "AND o.id <> x.id JOIN entity oe ON oe.id = o.id WHERE x.id = %s"
            ),
        },
    )
)

register(
    Kind(
        code="work_place",
        label="Place a work is in",
        can_create=True,
        search_query=(
            "SELECT e.public_id, coalesce(pc.name ->> 'en', '') || ' · ' || we.public_id, e.id "
            "FROM work_place x JOIN entity e ON e.id = x.id "
            "JOIN entity we ON we.id = x.work_id "
            "LEFT JOIN place_current pc ON pc.entity_id = x.place_id "
            "WHERE pc.name ->> 'en' ILIKE %s OR e.public_id ILIKE %s ORDER BY 2 LIMIT %s"
        ),
        parents_query=(
            "SELECT v.parent FROM work_place x, "
            "LATERAL (VALUES (x.work_id), (x.place_id)) v(parent) WHERE x.id = %s"
        ),
        fields=(
            Field(
                "work_id",
                REF,
                "Work",
                required=True,
                targets=("work",),
                create_only=True,
                identity=True,
            ),
            Field("place_id", REF, "Place", required=True, targets=_PLACE_KINDS, create_only=True),
        ),
    )
)

VISIT_KINDS = ("work_site_check", "ward_sabha_visit")


def visit_names_its_subject(values: dict[str, Any]) -> list[tuple[str, str]]:
    """A site check names its work, a ward sabha visit its ward, never both."""
    kind = values.get("visit_kind_code")
    if kind is None:
        return []
    wanted, other = ("work_id", "ward_id") if kind == "work_site_check" else ("ward_id", "work_id")
    problems = []
    if values.get(wanted) is None:
        problems.append((wanted, f"a {kind.replace('_', ' ')} names its {wanted[:-3]}"))
    if values.get(other) is not None:
        problems.append((other, f"a {kind.replace('_', ' ')} does not name a {other[:-3]}"))
    return problems


register(
    Kind(
        code="field_observation",
        label="Field observation (site check, ward sabha visit)",
        can_create=True,
        search_query=_text_search("field_observation"),
        parents_query=("SELECT coalesce(work_id, ward_id) FROM field_observation WHERE id = %s"),
        # Seen by the team, never an official figure (it is shown beside one, never
        # instead). The day and the words are its identity.
        fields=(
            Field(
                "visit_kind_code",
                CODE,
                "Kind of visit",
                required=True,
                codes=VISIT_KINDS,
                create_only=True,
                identity=True,
            ),
            Field(
                "work_id",
                REF,
                "Work checked (a site check)",
                targets=("work",),
                create_only=True,
                identity=True,
            ),
            Field(
                "ward_id",
                REF,
                "Ward visited (a ward sabha visit)",
                targets=("ward",),
                create_only=True,
                identity=True,
            ),
            Field("observed_on", DATE, "Seen on", required=True, create_only=True),
            Field("observation.en", TEXT, "What was seen (English)"),
            Field("observation.ml", TEXT, "What was seen (Malayalam)"),
            Field("how_known_code", CODE, "How it is known", list_name="how_known"),
            Field("stage_seen_code", CODE, "Stage seen", list_name="stage"),
            Field("work_done_pct", NUMBER, "Work done (%)"),
            Field("amount_spent_stated_paise", PAISE, "Amount spent, as told (paise)"),
            Field("expected_on", DATE, "Expected to finish"),
        ),
        rules=(
            at_most("work_done_pct", 100),
            visit_names_its_subject,
            needs_text("observation", "observation"),
        ),
        # Its claims are our observation, never an official figure, whatever the document.
        extra={"source_kind": "observation", "dated_by": "observed_on"},
    )
)


# ---------------------------------------------------------------- affidavits
# What a candidate declared stands only on their affidavit (Form 26), never on news: a new
# line, or a declared value corrected with a new document, must cite one. Criminal cases are
# shown only as declared, with "A pending case is not a conviction."

AFFIDAVIT_DOCUMENTS = ("affidavit_form_26",)
_LINE_PARENT = Field(
    "affidavit_id",
    REF,
    "Affidavit",
    required=True,
    targets=("affidavit",),
    create_only=True,
    identity=True,
)


def _declared(*fields: Field) -> tuple[str, ...]:
    return tuple(f.key for f in fields if not f.identity)


def _line_search(table: str) -> str:
    if table not in ("affidavit_asset", "affidavit_liability"):
        raise ValueError(table)
    return (
        f"SELECT e.public_id, x.line_key, e.id FROM {table} x "  # noqa: S608 - one of two literals, checked above
        "JOIN entity e ON e.id = x.id "
        "WHERE x.line_key ILIKE %s OR e.public_id ILIKE %s ORDER BY e.public_id LIMIT %s"
    )


_AFFIDAVIT_FIELDS = (
    Field(
        "candidacy_id",
        REF,
        "Candidacy",
        required=True,
        targets=("candidacy",),
        create_only=True,
        identity=True,
    ),
    # The filing date is part of the affidavit's ID.
    Field("filed_on", DATE, "Filed on", create_only=True),
    Field("name_in_affidavit", PLAIN, "Name as written in the affidavit"),
    Field("age_at_filing", WHOLE, "Age when filed"),
    Field("occupation.en", TEXT, "Occupation"),
    Field("highest_education_code", CODE, "Highest education", list_name="education"),
    Field("declared_case_count", WHOLE, "Pending cases declared"),
    Field("declared_conviction_count", WHOLE, "Convictions declared"),
)
register(
    Kind(
        code="affidavit",
        label="Affidavit (Form 26)",
        projection="affidavit_current",
        can_create=True,
        search_query=_text_search("affidavit"),
        parents_query="SELECT candidacy_id FROM affidavit WHERE id = %s",
        fields=_AFFIDAVIT_FIELDS,
        rules=(at_least("age_at_filing", 18), at_most("age_at_filing", 120)),
        extra={"document_types": (_declared(*_AFFIDAVIT_FIELDS), AFFIDAVIT_DOCUMENTS)},
        dependents=(
            _uses("affidavit_education", "affidavit_id", "education lines"),
            _uses("affidavit_asset", "affidavit_id", "assets"),
            _uses("affidavit_liability", "affidavit_id", "liabilities"),
            _uses("affidavit_case", "affidavit_id", "criminal cases"),
        ),
    )
)

_EDUCATION_FIELDS = (
    _LINE_PARENT,
    Field("qualification.en", TEXT, "Qualification", required=True),
    Field("institution.en", TEXT, "Institution"),
    Field("year", PLAIN, "Year"),
)
_ASSET_FIELDS = (
    _LINE_PARENT,
    # The item number and the owner are the line's identity (7A-i, self).
    Field(
        "line_key",
        PLAIN,
        "Item number in the affidavit",
        required=True,
        create_only=True,
        identity=True,
    ),
    Field("owner_code", CODE, "Owner", required=True, list_name="owner", create_only=True),
    Field("asset_kind_code", CODE, "Movable or immovable", list_name="asset_kind"),
    Field("asset_type_code", CODE, "Type", list_name="asset_type"),
    Field("amount_paise", PAISE, "Value (paise)"),
    Field("description.en", TEXT, "Description"),
    Field("is_subtotal", BOOL, "A subtotal (left out of the totals)"),
)
_LIABILITY_FIELDS = (
    _LINE_PARENT,
    Field(
        "line_key",
        PLAIN,
        "Item number in the affidavit",
        required=True,
        create_only=True,
        identity=True,
    ),
    Field("owner_code", CODE, "Owner", required=True, list_name="owner", create_only=True),
    Field("liability_type_code", CODE, "Type", list_name="liability_type"),
    Field("amount_paise", PAISE, "Amount (paise)"),
    Field("description.en", TEXT, "Description"),
)
_CASE_DECLARED = (
    _LINE_PARENT,
    Field("case_number", PLAIN, "Case number", required=True, create_only=True),
    Field("court.en", TEXT, "Court"),
    Field("police_station.en", TEXT, "Police station"),
    Field("sections", PLAIN, "Sections / offence"),
    Field("declared_status_code", CODE, "Status when declared", list_name="case_status"),
    Field("convicted", BOOL, "Convicted (as declared)"),
    Field("sentence.en", TEXT, "Sentence (as declared)"),
)
# The court's own record of the case now, kept beside the declared status (never instead).
_CASE_CHECK = (
    Field("court_status_code", CODE, "Status now (court record)", list_name="case_status"),
    Field("status_checked_on", DATE, "Checked on"),
    Field("next_hearing_on", DATE, "Next hearing"),
    Field("judgment_on", DATE, "Judgment on"),
)

for code, label, fields, search in (
    ("affidavit_education", "Education (affidavit)", _EDUCATION_FIELDS, None),
    ("affidavit_asset", "Asset (affidavit)", _ASSET_FIELDS, _line_search("affidavit_asset")),
    (
        "affidavit_liability",
        "Liability (affidavit)",
        _LIABILITY_FIELDS,
        _line_search("affidavit_liability"),
    ),
    ("affidavit_case", "Criminal case (affidavit)", _CASE_DECLARED + _CASE_CHECK, None),
):
    register(
        Kind(
            code=code,
            label=label,
            can_create=True,
            search_query=search or _text_search(code),
            parents_query=f"SELECT affidavit_id FROM {code} WHERE id = %s",  # noqa: S608 - a literal kind code
            fields=fields,
            extra={
                "document_types": (
                    _declared(*(_CASE_DECLARED if code == "affidavit_case" else fields)),
                    AFFIDAVIT_DOCUMENTS,
                )
            },
        )
    )


# ---------------------------------------------------------------- funds and loans
# A fund statement's figures and a loan's balance are the official numbers as published:
# raw values, corrected from a newer or better document. Nothing here is a total we work out
# (rule 5): seat and scheme totals are summed when asked.

# The template's gov_level list says "national"; the MP and MLA workbook files MPLADS as
# "union". Both mean a national record (state 'in').
NATIONAL_LEVELS = ("national", "union")
_CURRENCY = Field("currency_code", CODE, "Currency", required=True, codes=("INR",))

register(
    Kind(
        code="fund_scheme",
        label="Fund scheme",
        projection="fund_scheme_current",
        can_create=True,
        search_query=_text_search("fund_scheme"),
        fields=(
            # The code is the scheme's ID (pap-scheme:kl/sdf): never changed.
            Field("scheme_code", PLAIN, "Code", required=True, create_only=True, identity=True),
            Field("name.en", TEXT, "Name (English)", required=True),
            Field("name.ml", TEXT, "Name (Malayalam)"),
            Field("short_name.en", TEXT, "Short name"),
            Field("fund_group_code", CODE, "Fund group", list_name="fund_group"),
            Field(
                "government_level_code",
                CODE,
                "Government level",
                list_name="gov_level",
                codes=NATIONAL_LEVELS,
            ),
            Field("administering_org_id", REF, "Run by", targets=("organisation",)),
            Field("administering_body_name.en", TEXT, "Run by (as written, when not on record)"),
        ),
        extra={
            "one_of": {
                "administering_org_id": (
                    "administering_body_name.en",
                    "name the body either as a record or as written, not both",
                )
            },
        },
        blockers=(
            _uses("fund_position", "scheme_id", "fund statements"),
            Dependent(
                "work",
                "SELECT entity_id FROM work_current WHERE scheme_id = %s",
                "works",
            ),
        ),
    )
)

register(
    Kind(
        code="fund_position",
        label="Fund statement (allocated, sanctioned, released, spent)",
        projection="fund_position_current",
        can_create=True,
        search_query=(
            "SELECT e.public_id, coalesce(p.name ->> 'en', '') || ' · ' || "
            "x.financial_year_start::text || ' · ' || x.statement_as_of::text, e.id "
            "FROM fund_position x JOIN entity e ON e.id = x.id "
            "LEFT JOIN place_current p ON p.entity_id = x.recipient_id "
            "WHERE p.name ->> 'en' ILIKE %s OR e.public_id ILIKE %s ORDER BY 2 LIMIT %s"
        ),
        parents_query=(
            "SELECT v.parent FROM fund_position x, "
            "LATERAL (VALUES (x.scheme_id), (x.recipient_id)) v(parent) WHERE x.id = %s"
        ),
        fields=(
            # Which fund, which place, which year and which statement: the ID.
            Field(
                "scheme_id",
                REF,
                "Fund scheme",
                required=True,
                targets=("fund_scheme",),
                create_only=True,
                identity=True,
            ),
            Field(
                "recipient_id",
                REF,
                "Place it is for",
                required=True,
                targets=_PLACE_KINDS,
                create_only=True,
                identity=True,
            ),
            Field(
                "financial_year_start",
                YEAR,
                "Financial year (its first year)",
                required=True,
                create_only=True,
                identity=True,
            ),
            Field(
                "statement_as_of",
                DATE,
                "Figures as of",
                required=True,
                create_only=True,
                identity=True,
            ),
            _CURRENCY,
            Field("allocated_paise", PAISE, "Allocated (paise)"),
            Field("sanctioned_paise", PAISE, "Sanctioned (paise)"),
            Field("released_paise", PAISE, "Released (paise)"),
            Field("spent_paise", PAISE, "Spent (paise)"),
        ),
        extra={"dated_by": "statement_as_of"},
    )
)

register(
    Kind(
        code="loan",
        label="Loan of a local body",
        projection="loan_current",
        can_create=True,
        search_query=_text_search("loan"),
        parents_query="SELECT borrower_local_body_id FROM loan WHERE id = %s",
        fields=(
            Field(
                "borrower_local_body_id",
                REF,
                "Borrower (local body)",
                required=True,
                targets=("local_body",),
                create_only=True,
                identity=True,
            ),
            Field("lender_name.en", TEXT, "Lender", required=True),
            Field("lender_org_id", REF, "Lender on record", targets=("organisation",)),
            Field("agreement_reference", PLAIN, "Agreement number"),
            Field("purpose.en", TEXT, "Purpose"),
            _CURRENCY,
            Field("sanctioned_paise", PAISE, "Sanctioned (paise)"),
            Field("borrowed_paise", PAISE, "Borrowed (paise)"),
            Field("outstanding_paise", PAISE, "Outstanding (paise)"),
            Field("balance_as_of", DATE, "Balance as of"),
            Field("interest_rate_pct", NUMBER, "Interest rate (%)"),
            Field("start_on", DATE, "Started on"),
            Field("end_on", DATE, "Ends on"),
            Field("last_repayment_year", YEAR, "Last year of repayment"),
        ),
        rules=(
            at_most("interest_rate_pct", 100),
            end_not_before_start("start_on", "end_on"),
            end_not_before_start("start_on", "balance_as_of"),
        ),
        extra={"dated_by": "balance_as_of"},
    )
)


# ---------------------------------------------------------------- sources and images
# A source record is a stored document or link. Its file, hash and link are its identity and
# never change (rule 2); an editor corrects what we wrote about it (title, issuer, reference,
# date, type, pages). A licence only tightens: a link-only source never becomes publishable
# here (rule 10). A source cited by any live record cannot be withdrawn (rule 1).

register(
    Kind(
        code="source_record",
        label="Source (document or link)",
        projection="source_current",
        can_create=True,
        search_query=(
            "SELECT e.public_id, coalesce(r.title ->> 'en', '') || ' · ' || "
            "coalesce(r.original_url, ''), e.id FROM source_record r "
            "JOIN entity e ON e.id = r.id "
            "WHERE r.title ->> 'en' ILIKE %s OR e.public_id ILIKE %s ORDER BY 2 LIMIT %s"
        ),
        fields=(
            # A web link added here; an uploaded file has its own endpoint. The link (with the
            # first title) is the source's identity.
            Field("url", URL, "Link", required=True, create_only=True, identity=True),
            Field("title.en", TEXT, "Title (English)", required=True),
            Field("title.ml", TEXT, "Title (Malayalam)"),
            Field("issuer_name.en", TEXT, "Published by", required=True),
            Field("official_reference", PLAIN, "Official number (G.O., circular)"),
            Field("document_on", DATE, "Dated"),
            Field("record_type_code", CODE, "Type", list_name="document_type"),
            Field("page_count", WHOLE, "Pages"),
            Field("publishable", BOOL, "May be republished (false: link only)"),
        ),
        rules=(at_least("page_count", 1),),
        extra={"cites_itself": True, "only_tightens": "publishable"},
        blockers=(
            Dependent(
                "claim",
                "SELECT c.entity_id FROM claim c WHERE c.source_record_id = %s "
                "AND c.field_key <> 'withdrawn' AND c.entity_id <> c.source_record_id",
                "records citing it",
            ),
            _uses("evidence_link", "evidence_source_id", "promise evidence"),
            _uses("government_claim", "source_record_id", "government statements"),
            _uses("entity_image", "source_record_id", "images"),
            Dependent(
                "field_observation",
                "SELECT observation_id FROM field_observation_source WHERE source_record_id = %s",
                "field observations",
            ),
        ),
    )
)

register(
    Kind(
        code="entity_image",
        label="Image (portrait, picture, symbol)",
        search_query=_text_search("entity_image"),
        parents_query="SELECT subject_id FROM entity_image WHERE id = %s",
        # A person's page shows their newest live portrait: withdrawing one rebuilds it.
        refresh_parents=True,
        fields=(
            Field("alt.en", TEXT, "Description (English)"),
            Field("alt.ml", TEXT, "Description (Malayalam)"),
            Field("credit", PLAIN, "Credit"),
            Field("licence_code", CODE, "Licence", list_name="licence"),
        ),
    )
)


# A sourced shape of a place, sent as GeoJSON (POST records/{place}/boundaries, see
# pap/staff/files.py). The shape itself never changes: a new shape is a new version. Its
# digest is the claim that cites the source (never listed here, like every hash).
register(
    Kind(
        code="boundary",
        label="Boundary (one sourced version of a place's shape)",
        parents_query="SELECT place_id FROM boundary WHERE id = %s",
        # The place's page names its newest live boundary: withdrawing one rebuilds it.
        refresh_parents=True,
        fields=(
            Field("version_on", DATE, "Version date"),
            Field("is_provisional", BOOL, "Provisional"),
        ),
    )
)

# ---------------------------------------------------------------- council meetings
# What a local council met about and decided, as its minutes record it. The minutes are the
# source; a decision names a work only when the minutes name it.

MEETING_KINDS = ("ordinary", "special", "emergency")

register(
    Kind(
        code="council_meeting",
        label="Council meeting",
        can_create=True,
        search_query=(
            "SELECT e.public_id, coalesce(pc.name ->> 'en', '') || ' · ' || m.meeting_key, e.id "
            "FROM council_meeting m JOIN entity e ON e.id = m.id "
            "LEFT JOIN place_current pc ON pc.entity_id = m.local_body_id "
            "WHERE pc.name ->> 'en' ILIKE %s OR e.public_id ILIKE %s "
            "ORDER BY m.meeting_key DESC, e.public_id LIMIT %s"
        ),
        parents_query="SELECT local_body_id FROM council_meeting WHERE id = %s",
        fields=(
            # The council, the day and (when it met twice that day) the meeting's number make
            # the ID.
            Field(
                "local_body_id",
                REF,
                "Local body",
                required=True,
                targets=("local_body",),
                create_only=True,
                identity=True,
            ),
            Field("met_on", DATE, "Met on", required=True, create_only=True),
            Field("sitting_number", PLAIN, "Meeting number (as in the minutes)", create_only=True),
            Field("meeting_kind_code", CODE, "Kind of meeting", codes=MEETING_KINDS),
            Field("summary.en", TEXT, "Summary (English)"),
            Field("summary.ml", TEXT, "Summary (Malayalam)"),
        ),
        dependents=(_uses("council_decision", "meeting_id", "decisions"),),
        extra={"dated_by": "met_on"},
    )
)

register(
    Kind(
        code="council_decision",
        label="Council decision (one item of the minutes)",
        can_create=True,
        search_query=_text_search("council_decision"),
        parents_query="SELECT meeting_id FROM council_decision WHERE id = %s",
        fields=(
            Field(
                "meeting_id",
                REF,
                "Meeting",
                required=True,
                targets=("council_meeting",),
                create_only=True,
                identity=True,
            ),
            Field(
                "item_number",
                PLAIN,
                "Item number (as in the minutes)",
                required=True,
                create_only=True,
                identity=True,
            ),
            Field("subject.en", TEXT, "Subject (English)"),
            Field("subject.ml", TEXT, "Subject (Malayalam)"),
            Field("decision.en", TEXT, "What was decided (English)"),
            Field("decision.ml", TEXT, "What was decided (Malayalam)"),
            Field("work_id", REF, "Work the minutes name", targets=("work",)),
            Field("amount_paise", PAISE, "Amount it names (paise)"),
        ),
        rules=(needs_text("subject", "subject"),),
    )
)


# ---------------------------------------------------------------- organisations
# Departments, agencies, offices, fund authorities and lenders. Promises, works, fund schemes,
# loans and sources name them; a topic card's department label (topic_organisation) does too.
# The ID comes from the name (pap-org:kl/kerala-water-authority), so a corrected name keeps
# the ID. A Union body is a national record ('in'): its government level decides that when it
# is added, and a correction may not move it between national and state.

register(
    Kind(
        code="organisation",
        label="Organisation (department, agency, office, lender)",
        projection="organisation_current",
        can_create=True,
        search_query=_text_search("organisation"),
        fields=(
            Field("name.en", TEXT, "Name (English)", required=True),
            Field("name.ml", TEXT, "Name (Malayalam)"),
            Field("short_name.en", TEXT, "Short name"),
            Field("org_kind_code", CODE, "Kind", required=True, list_name="org_kind"),
            Field(
                "parent_org_id",
                REF,
                "Part of",
                targets=("organisation",),
            ),
            Field("government_level_code", CODE, "Government level", list_name="gov_level"),
        ),
        row_blockers=(
            (
                "SELECT 'topic card label: ' || t.code FROM topic_organisation x "
                "JOIN topic t ON t.id = x.topic_id WHERE x.organisation_id = %s",
                "topic labels",
            ),
            (
                "SELECT 'source issuer: ' || e.public_id FROM source_record r "
                "JOIN entity e ON e.id = r.id WHERE r.issuer_org_id = %s",
                "sources",
            ),
        ),
        extra={
            "not_itself": ("parent_org_id",),
            "no_cycle": ("parent_org_id", "organisation_current", "parent_org_id"),
            "national_by": "government_level_code",
        },
    )
)


# ---------------------------------------------------------------- place links
# How places relate: a local body's district (dated), the Assembly segment a ward or body lies
# in (they overlap, they do not nest), and the PIN codes a ward covers. Each link is its own
# record, so a wrong one is withdrawn and the public pages stop using it. Every link's other
# end is a claim too, so the link cites the document that records it (rule 1).

_PIN = re.compile(r"[1-9][0-9]{5}")


def pin_format(values: dict[str, Any]) -> list[tuple[str, str]]:
    pin = values.get("pin_code")
    if pin is not None and not (isinstance(pin, str) and _PIN.fullmatch(pin)):
        return [("pin_code", f"a PIN code is six digits not starting with 0, got {pin!r}")]
    return []


def _two_ends(table: str, first: str, second: str) -> str:
    """parents_query for a link: both records it joins."""
    return (
        f"SELECT v.parent FROM {table} x, LATERAL (VALUES (x.{first}), (x.{second})) "  # noqa: S608 - names from this module
        "v(parent) WHERE x.id = %s"
    )


register(
    Kind(
        code="local_body_district",
        label="District of a local body",
        can_create=True,
        search_query=(
            "SELECT e.public_id, coalesce(b.name ->> 'en', '') || ' in ' || "
            "coalesce(d.name ->> 'en', ''), e.id FROM local_body_district x "
            "JOIN entity e ON e.id = x.id "
            "LEFT JOIN place_current b ON b.entity_id = x.local_body_id "
            "LEFT JOIN place_current d ON d.entity_id = x.district_id "
            "WHERE b.name ->> 'en' ILIKE %s OR d.name ->> 'en' ILIKE %s ORDER BY 2 LIMIT %s"
        ),
        parents_query=_two_ends("local_body_district", "local_body_id", "district_id"),
        refresh_parents=True,  # the body's page lists its district (place_current.district_ids)
        fields=(
            Field(
                "local_body_id",
                REF,
                "Local body",
                required=True,
                targets=("local_body",),
                create_only=True,
                identity=True,
            ),
            Field(
                "district_id",
                REF,
                "District",
                required=True,
                targets=("district",),
                create_only=True,
            ),
            Field("from_on", DATE, "In this district from"),
            Field("to_on", DATE, "Until"),
        ),
        rules=(end_not_before_start("from_on", "to_on"),),
        extra={
            "one_at_a_time": (
                "SELECT y.id FROM local_body_district x JOIN local_body_district y "
                "ON y.local_body_id = x.local_body_id AND y.id <> x.id WHERE x.id = %s",
                "from_on",
                "to_on",
                "a local body is in one district at a time; end the other link first",
            )
        },
    )
)

register(
    Kind(
        code="place_overlap",
        label="Assembly segment of a ward or local body",
        can_create=True,
        search_query=(
            "SELECT e.public_id, coalesce(p.name ->> 'en', '') || ' in ' || "
            "coalesce(s.name ->> 'en', ''), e.id FROM place_overlap x "
            "JOIN entity e ON e.id = x.id "
            "LEFT JOIN place_current p ON p.entity_id = x.place_id "
            "LEFT JOIN place_current s ON s.entity_id = x.assembly_seat_id "
            "WHERE p.name ->> 'en' ILIKE %s OR s.name ->> 'en' ILIKE %s ORDER BY 2 LIMIT %s"
        ),
        parents_query=_two_ends("place_overlap", "place_id", "assembly_seat_id"),
        refresh_parents=True,
        fields=(
            Field(
                "place_id",
                REF,
                "Ward or local body",
                required=True,
                targets=("ward", "local_body"),
                create_only=True,
                identity=True,
            ),
            Field(
                "assembly_seat_id",
                REF,
                "Assembly seat",
                required=True,
                targets=("constituency",),
                target_check=_IS_AC,
                create_only=True,
            ),
            Field("overlap_kind_code", CODE, "Whole or part", list_name="overlap_kind"),
            Field("electors_in_part", WHOLE, "Electors in the part"),
        ),
        extra={"whole_alone": True},
    )
)

register(
    Kind(
        code="pin_code_ward",
        label="PIN code of a ward",
        can_create=True,
        search_query=(
            "SELECT e.public_id, x.pin_code || ' · ' || coalesce(w.name ->> 'en', w.slug, ''), "
            "e.id FROM pin_code_ward x JOIN entity e ON e.id = x.id "
            "LEFT JOIN place_current w ON w.entity_id = x.ward_id "
            "WHERE x.pin_code ILIKE %s OR w.name ->> 'en' ILIKE %s ORDER BY 2 LIMIT %s"
        ),
        parents_query="SELECT ward_id FROM pin_code_ward WHERE id = %s",
        fields=(
            Field(
                "ward_id",
                REF,
                "Ward",
                required=True,
                targets=("ward",),
                create_only=True,
                identity=True,
            ),
            Field("pin_code", PLAIN, "PIN code", required=True, create_only=True),
        ),
        rules=(pin_format,),
    )
)
