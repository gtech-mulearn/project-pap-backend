"""Public ID builders (doc 4). IDs are permanent: change these only with an ADR.

Places use Open Civic Data division IDs with the delimitation year inside; people get a
UUIDv7 minted by the importer after matching; other records use a pap-<kind>: prefix.
"""

from __future__ import annotations

from pap.shared.constants import (
    PREFIX_CANDIDACY,
    PREFIX_CONTEST,
    PREFIX_COUNTRY,
    PREFIX_ELECTION,
    PREFIX_FUND_POSITION,
    PREFIX_IMAGE,
    PREFIX_LEGISLATURE,
    PREFIX_OVERLAP,
    PREFIX_PARTY,
    PREFIX_PERSON,
    PREFIX_POST,
    PREFIX_SCHEME,
    PREFIX_SOURCE_HASH,
    PREFIX_SOURCE_LINK,
    PREFIX_TERM,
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
