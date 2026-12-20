"""Public ID builders (doc 4). IDs are permanent: change these only with an ADR.

Places use Open Civic Data division IDs with the delimitation year inside; people get a
UUIDv7 minted by the importer after matching; other records use a pap-<kind>: prefix.
"""

from __future__ import annotations

import hashlib

from pap.shared.constants import (
    PREFIX_AFFIDAVIT,
    PREFIX_BOUNDARY,
    PREFIX_CANDIDACY,
    PREFIX_CONTEST,
    PREFIX_COUNCIL_DECISION,
    PREFIX_COUNCIL_MEETING,
    PREFIX_COUNTRY,
    PREFIX_DISTRICT_LINK,
    PREFIX_ELECTION,
    PREFIX_EVIDENCE,
    PREFIX_FRONT,
    PREFIX_FRONT_MEMBERSHIP,
    PREFIX_FUND_POSITION,
    PREFIX_GOVERNMENT_CLAIM,
    PREFIX_IMAGE,
    PREFIX_LEGISLATURE,
    PREFIX_LOAN,
    PREFIX_MANIFESTO,
    PREFIX_MONEY_EVENT,
    PREFIX_OBSERVATION,
    PREFIX_ORGANISATION,
    PREFIX_OVERLAP,
    PREFIX_PARTY,
    PREFIX_PARTY_POSITION,
    PREFIX_PARTY_ROLE,
    PREFIX_PERSON,
    PREFIX_PERSON_LINK,
    PREFIX_PIN_WARD,
    PREFIX_POST,
    PREFIX_PROMISE,
    PREFIX_PROMISE_PLACE,
    PREFIX_SCHEME,
    PREFIX_SOURCE_HASH,
    PREFIX_SOURCE_LINK,
    PREFIX_TERM,
    PREFIX_WORK,
    PREFIX_WORK_PLACE,
)

COUNTRY = PREFIX_COUNTRY


def state(state_code: str) -> str:
    """The national record (state_code 'in') is the country division itself."""
    return COUNTRY if state_code == "in" else f"{COUNTRY}/state:{state_code}"


def constituency(state_code: str, seat_type: str, delimitation: int, number: int) -> str:
    return f"{state(state_code)}/delimitation:{delimitation}/{seat_type}:{number}"


def local_body(state_code: str, type_code: str, lgd_code: str) -> str:
    return f"{state(state_code)}/{type_code}:{lgd_code}"


def ward(body_public_id: str, delimitation: int, number: int) -> str:
    return f"{body_public_id}/delimitation:{delimitation}/ward:{number}"


def person(uuid: str) -> str:
    return f"{PREFIX_PERSON}{uuid}"


def party(code: str) -> str:
    return f"{PREFIX_PARTY}in/{code}"


def election(authority: str, state_code: str, poll_month: str, kind: str) -> str:
    """pap-election:eci/kl/2026-04/ac-general"""
    return f"{PREFIX_ELECTION}{authority}/{state_code}/{poll_month}/{kind}"


def contest(election_public_id: str, seat_public_id: str) -> str:
    return f"{PREFIX_CONTEST}{election_public_id.removeprefix(PREFIX_ELECTION)}#{seat_public_id}"


def candidacy(contest_public_id: str, person_public_id: str) -> str:
    return f"{PREFIX_CANDIDACY}{contest_public_id.removeprefix(PREFIX_CONTEST)}#{person_public_id}"


def post(place_public_id: str, role_code: str, post_key: str = "") -> str:
    """A post. post_key tells apart several posts of one role at one place (each minister)."""
    suffix = f":{post_key}" if post_key else ""
    return f"{PREFIX_POST}{place_public_id}#{role_code}{suffix}"


def office_term(post_public_id: str, term_key: str) -> str:
    return f"{PREFIX_TERM}{post_public_id.removeprefix(PREFIX_POST)}@{term_key}"


def legislature_term(body_place_public_id: str, body_code: str, term_key: str) -> str:
    return f"{PREFIX_LEGISLATURE}{body_place_public_id}#{body_code}@{term_key}"


def overlap(place_public_id: str, seat_public_id: str) -> str:
    return f"{PREFIX_OVERLAP}{place_public_id}@{seat_public_id}"


def source(sha256_hex: str) -> str:
    return f"{PREFIX_SOURCE_HASH}{sha256_hex}"


def link_source(link_key_hex: str) -> str:
    """A source known only by its link (alter 0010)."""
    return f"{PREFIX_SOURCE_LINK}{link_key_hex}"


def image(subject_public_id: str, role_code: str, image_key: str) -> str:
    return f"{PREFIX_IMAGE}{subject_public_id}#{role_code}:{image_key}"


def fund_scheme(state_code: str, scheme_code: str) -> str:
    """pap-scheme:in/mplads (a national scheme is routed to 'in')."""
    return f"{PREFIX_SCHEME}{state_code}/{scheme_code}"


def fund_position(
    scheme_public_id: str,
    recipient_public_id: str,
    financial_year_start: int,
    statement_as_of: str,
    statement_key: str,
) -> str:
    """One statement: pap-fundposition:in/mplads#<recipient>@2026/2026-12-04/esakshi/ls18"""
    scheme = scheme_public_id.removeprefix(PREFIX_SCHEME)
    return (
        f"{PREFIX_FUND_POSITION}{scheme}#{recipient_public_id}"
        f"@{financial_year_start}/{statement_as_of}/{statement_key}"
    )


# ---------------------------------------------------------------- collection template records
# A record without an official identifier is named by its parent and the key the template
# gives it (a line number, a date, an order number). Where the document gives no key, a
# short hash of the defining text stands in (key_hash), so the same row always gets the
# same ID and a re-upload finds it again.


def key_hash(*parts: object) -> str:
    joined = "\x1f".join("" if p is None else str(p) for p in parts)
    return hashlib.sha256(joined.encode()).hexdigest()[:16]


def district(state_code: str, slug: str) -> str:
    return f"{state(state_code)}/district:{slug}"


def front(code: str) -> str:
    return f"{PREFIX_FRONT}in/{code}"


def front_membership(front_public_id: str, party_public_id: str, from_on: str) -> str:
    return f"{PREFIX_FRONT_MEMBERSHIP}{front_public_id}#{party_public_id}@{from_on}"


def organisation(state_code: str, slug: str) -> str:
    return f"{PREFIX_ORGANISATION}{state_code}/{slug}"


def body_district(body_public_id: str, district_public_id: str) -> str:
    return f"{PREFIX_DISTRICT_LINK}{body_public_id}@{district_public_id}"


def person_link(person_public_id: str, kind: str, link_key: str) -> str:
    return f"{PREFIX_PERSON_LINK}{person_public_id}#{kind}:{link_key}"


def affidavit(candidacy_public_id: str, filing_key: str) -> str:
    return f"{PREFIX_AFFIDAVIT}{candidacy_public_id.removeprefix(PREFIX_CANDIDACY)}@{filing_key}"


def affidavit_line(affidavit_public_id: str, part: str, line_key: str) -> str:
    """pap-affidavit:...#asset:7a-iv:self (part: asset, liability, case, education)."""
    return f"{affidavit_public_id}#{part}:{line_key}"


def work(state_code: str, scheme_code: str, key: str) -> str:
    """No OC4IDS publisher prefix is registered yet; the order number or a hash is the key."""
    return f"{PREFIX_WORK}{state_code}/{scheme_code}/{key}"


def work_place(work_public_id: str, place_public_id: str) -> str:
    return f"{PREFIX_WORK_PLACE}{work_public_id.removeprefix(PREFIX_WORK)}@{place_public_id}"


def money_event(work_public_id: str, event_key: str) -> str:
    return f"{PREFIX_MONEY_EVENT}{work_public_id.removeprefix(PREFIX_WORK)}#{event_key}"


def observation(subject_public_id: str, observation_key: str) -> str:
    return f"{PREFIX_OBSERVATION}{subject_public_id}#{observation_key}"


def loan(body_public_id: str, loan_key: str) -> str:
    return f"{PREFIX_LOAN}{body_public_id}#{loan_key}"


def manifesto(election_public_id: str, issuer_public_id: str, manifesto_key: str) -> str:
    return (
        f"{PREFIX_MANIFESTO}{election_public_id.removeprefix(PREFIX_ELECTION)}"
        f"#{issuer_public_id}@{manifesto_key}"
    )


def promise(manifesto_public_id: str, sequence_no: int) -> str:
    return f"{PREFIX_PROMISE}{manifesto_public_id.removeprefix(PREFIX_MANIFESTO)}#{sequence_no}"


def promise_place(promise_public_id: str, place_public_id: str) -> str:
    return (
        f"{PREFIX_PROMISE_PLACE}{promise_public_id.removeprefix(PREFIX_PROMISE)}@{place_public_id}"
    )


def evidence(promise_public_id: str, evidence_key: str) -> str:
    return f"{PREFIX_EVIDENCE}{promise_public_id.removeprefix(PREFIX_PROMISE)}#{evidence_key}"


def government_claim(subject_public_id: str, statement_key: str) -> str:
    return f"{PREFIX_GOVERNMENT_CLAIM}{subject_public_id}#{statement_key}"


def pin_ward(ward_public_id: str, pin_code: str) -> str:
    return f"{PREFIX_PIN_WARD}{ward_public_id}#{pin_code}"


def party_role(party_public_id: str, role_key: str) -> str:
    """pap-partyrole:pap-party:in/cpim#state-secretary"""
    return f"{PREFIX_PARTY_ROLE}{party_public_id}#{role_key}"


def party_position(party_public_id: str, person_public_id: str, position_key: str) -> str:
    return f"{PREFIX_PARTY_POSITION}{party_public_id}#{person_public_id}@{position_key}"


def council_meeting(body_public_id: str, meeting_key: str) -> str:
    return f"{PREFIX_COUNCIL_MEETING}{body_public_id}@{meeting_key}"


def council_decision(meeting_public_id: str, decision_key: str) -> str:
    return f"{PREFIX_COUNCIL_DECISION}{meeting_public_id}#{decision_key}"


def boundary(place_public_id: str, version_key: str) -> str:
    return f"{PREFIX_BOUNDARY}{place_public_id}@{version_key}"
