"""Make the identity of a new record (POST /staff/v1/kinds/{kind}/records).

A creator mints the record's ID the way the loaders do (pap/ingest/ids.py) and writes its
identity row; the edit service then writes one claim per value, with the request's source
and reason. Only the importer decides identity elsewhere; here an editor does, so every
creator refuses a likely duplicate instead of minting a second record for one real thing
(rule 3).
"""

from __future__ import annotations

import re
from collections.abc import Callable
from datetime import date
from typing import TYPE_CHECKING, Any
from uuid import UUID, uuid4

from pap.ingest import ids, text
from pap.ingest.collection.resolve import election_key, name_key
from pap.ingest.workbooks import SourceDef
from pap.shared.constants import (
    LANGUAGES,
    PLACE_ASSEMBLY,
    PLACE_DISTRICT,
    PLACE_LOCAL_BODY,
    PLACE_LOK_SABHA,
    PLACE_WARD,
)
from pap.staff.edits import EditError, Record
from pap.staff.registry import ELECTION_KINDS, KEYED_ROLES, NATIONAL_LEVELS, ROLE_PLACES
from pap.util import names

if TYPE_CHECKING:
    from pap.staff import registry as r
    from pap.staff.edits import Editor

Creator = Callable[["Editor", "r.Kind", dict[str, Any], str, bool], Record]
MAX_CANDIDATES = 20


def person(
    editor: Editor, kind: r.Kind, values: dict[str, Any], state: str, force_new: bool
) -> Record:
    """A new person. People named the same (by the folded search key) are listed and the
    request refused unless it says force_new: one person row per real person, and a match
    needs more than a name (father's name, age, district), which only an editor can judge."""
    key = names.search_key(values["name.en"])
    editor.ledger.cursor.execute(
        "SELECT public_id, name->>'en' FROM person_current WHERE search_key = %s "
        "ORDER BY public_id LIMIT %s",
        (key, MAX_CANDIDATES),
    )
    same = [{"id": pid, "name": name} for pid, name in editor.ledger.cursor.fetchall()]
    if same and not force_new:
        raise EditError(
            409,
            "possible_duplicate",
            f"{len(same)} person(s) have this name already. If this is one of them, edit that "
            "record; if not, send force_new=true.",
            {"same_name": same},
        )
    entity_id, public_id = editor.ledger.mint_person(state)
    return Record(entity_id, public_id, kind, state)


def person_link(
    editor: Editor, kind: r.Kind, values: dict[str, Any], state: str, force_new: bool
) -> Record:
    """A profile link of a person (ID = person + kind + a hash of the URL, as the loader)."""
    holder = editor.find_any(values["person_id"])
    link_kind, url = values["link_kind_code"], values["url"]
    link_key = ids.key_hash(url)[:12]
    public_id = ids.person_link(holder[1], link_kind, link_key)
    found = editor.ledger.fetchone("SELECT id FROM entity WHERE public_id = %s", (public_id,))
    if found is not None:
        withdrawn = UUID(str(found[0])) in editor.withdrawn_among([UUID(str(found[0]))])
        raise EditError(
            409,
            "exists",
            "This link is already recorded"
            + (" and withdrawn; restore it instead." if withdrawn else "."),
            {"id": public_id},
        )
    # The same page under another kind, or with a trailing slash or other capitals, is the
    # same link (note A6).
    same = editor.ledger.fetchone(
        "SELECT e.public_id FROM person_link l JOIN entity e ON e.id = l.id "
        "JOIN claim c ON c.entity_id = l.id AND c.field_key = 'url' "
        "WHERE l.person_id = %s AND lower(rtrim(c.value #>> '{}', '/')) = lower(rtrim(%s, '/')) "
        "LIMIT 1",
        (holder[0], url),
    )
    if same is not None:
        raise EditError(409, "exists", "This person already has this link.", {"id": same[0]})
    entity_id = editor.ledger.entity(public_id, "person_link", holder[3])
    editor.ledger.identity(
        "person_link",
        entity_id,
        {
            "state_code": holder[3],
            "person_id": holder[0],
            "link_kind_code": link_kind,
            "link_key": link_key,
        },
    )
    return Record(entity_id, public_id, kind, holder[3])


def _taken(editor: Editor, public_id: str, what: str) -> None:
    """409 when the ID is already minted (an ID is never reused, rule 3)."""
    found = editor.ledger.fetchone("SELECT id FROM entity WHERE public_id = %s", (public_id,))
    if found is not None:
        withdrawn = UUID(str(found[0])) in editor.withdrawn_among([UUID(str(found[0]))])
        raise EditError(
            409,
            "exists",
            f"This {what} is already recorded"
            + (" and withdrawn; restore it instead." if withdrawn else "."),
            {"id": public_id},
        )


def _compact(name: str | None) -> str:
    """A name folded with spaces and dots dropped: "T.P.A.", "T P A" and "tpa" are one."""
    return "".join(ch for ch in name_key(name or "") if ch.isalnum())


def _party_like(
    editor: Editor, kind: r.Kind, values: dict[str, Any], state: str, force_new: bool
) -> Record:
    """A party or front, ID from its short name as the loaders mint it. One with the same
    short or full name (folded) is listed and the request refused unless force_new: "INC"
    and "I.N.C." are one party."""
    short = values["short_name.en"]
    code = text.code(short)
    public_id = ids.party(code) if kind.code == "party" else ids.front(code)
    _taken(editor, public_id, kind.label.lower())
    wanted = {key for key in (_compact(short), _compact(values.get("name.en"))) if key}
    editor.ledger.cursor.execute(
        "SELECT c.public_id, c.short_name ->> 'en', c.name ->> 'en' FROM party_current c "
        "JOIN entity e ON e.id = c.entity_id WHERE e.entity_type_code = %s ORDER BY 1",
        (kind.code,),
    )
    same = [
        {"id": pid, "short_name": s, "name": n}
        for pid, s, n in editor.ledger.cursor.fetchall()
        if {_compact(s), _compact(n)} & wanted
    ][:MAX_CANDIDATES]
    if same and not force_new:
        raise EditError(
            409,
            "possible_duplicate",
            f"{len(same)} {kind.label.lower()}(s) have this name already. If this is one of "
            "them, edit that record; if not, send force_new=true.",
            {"same_name": same},
        )
    entity_id = editor.ledger.entity(public_id, kind.code, state)
    editor.ledger.identity(kind.code, entity_id, {"state_code": state})
    return Record(entity_id, public_id, kind, state)


def front_membership(
    editor: Editor, kind: r.Kind, values: dict[str, Any], state: str, force_new: bool
) -> Record:
    """A party joining a front on a date (ID = front + party + date, as the loader)."""
    front, party = editor.find_any(values["front_id"]), editor.find_any(values["party_id"])
    from_on = values["from_on"]
    public_id = ids.front_membership(front[1], party[1], from_on)
    _taken(editor, public_id, "membership")
    entity_id = editor.ledger.entity(public_id, "front_membership", state)
    editor.ledger.identity(
        "front_membership",
        entity_id,
        {
            "state_code": state,
            "front_id": front[0],
            "party_id": party[0],
            "membership_key": from_on,
        },
    )
    return Record(entity_id, public_id, kind, state)


def promise_place(
    editor: Editor, kind: r.Kind, values: dict[str, Any], state: str, force_new: bool
) -> Record:
    """A place a promise applies to (ID = promise + place, as the loader)."""
    promise, place = editor.find_any(values["promise_id"]), editor.find_any(values["place_id"])
    public_id = ids.promise_place(promise[1], place[1])
    _taken(editor, public_id, "place link")
    entity_id = editor.ledger.entity(public_id, "promise_place", promise[3])
    editor.ledger.identity(
        "promise_place",
        entity_id,
        {"state_code": promise[3], "promise_id": promise[0], "place_id": place[0]},
    )
    return Record(entity_id, public_id, kind, promise[3])


def evidence_link(
    editor: Editor, kind: r.Kind, values: dict[str, Any], state: str, force_new: bool
) -> Record:
    """A document that records progress on a promise. The ID names the promise, the event,
    its date and the document (as the loader mints it); the document is the request's source.
    A link already on record is refused; one that was withdrawn (a wrong work, say) is left
    withdrawn and the new link gets the next free ID (~2, ~3), so a reload of the sheet finds
    the withdrawn one and nothing is counted twice."""
    source = editor.creating_source
    if source is None or not source.hash12:
        raise EditError(400, "bad_request", "evidence needs a document: name its source")
    promise = editor.find_any(values["promise_id"])
    linked = editor.find_any(values["work_id"]) if values.get("work_id") else None
    base = f"{values['event_type_code']}@{values['event_on']}#{source.hash12}"
    key, public_id = _free_id(editor, base, lambda k: ids.evidence(promise[1], k), "evidence")
    entity_id = editor.ledger.entity(public_id, "evidence_link", promise[3])
    editor.ledger.identity(
        "evidence_link",
        entity_id,
        {
            "state_code": promise[3],
            "promise_id": promise[0],
            "work_id": linked[0] if linked else None,
            "evidence_source_id": source.id,
            "evidence_key": key,
        },
    )
    return Record(entity_id, public_id, kind, promise[3])


def _free_id(editor: Editor, base: str, make: Callable[[str], str], what: str) -> tuple[str, str]:
    """(key, public ID) for a record keyed by what its document says. One already live is
    refused; one that was withdrawn (a wrong amount or work, say) stays withdrawn and the
    new record gets the next free key (~2, ~3), so a reload of the sheet finds the withdrawn
    one and nothing counts twice. Restoring a withdrawn twin is refused while one is live."""
    key = base
    for attempt in range(2, 100):
        public_id = make(key)
        found = editor.ledger.fetchone("SELECT id FROM entity WHERE public_id = %s", (public_id,))
        if found is None:
            return key, public_id
        if UUID(str(found[0])) not in editor.withdrawn_among([UUID(str(found[0]))]):
            raise EditError(409, "exists", f"This {what} is already recorded.", {"id": public_id})
        key = f"{base}~{attempt}"
    raise EditError(409, "exists", f"Too many withdrawn records of this {what}.")


def _seat_of(editor: Editor, work_id: UUID) -> UUID | None:
    """The Assembly seat a work's claims are scoped to (the loader scopes them so)."""
    found = editor.ledger.fetchone(
        "SELECT scope_place_id FROM claim WHERE entity_id = %s AND scope_place_id IS NOT NULL "
        "ORDER BY chain_seq LIMIT 1",
        (work_id,),
    )
    return UUID(str(found[0])) if found else None


def work(
    editor: Editor, kind: r.Kind, values: dict[str, Any], state: str, force_new: bool
) -> Record:
    """A new work, keyed like the loader's: by its order number within its fund, else by a
    fresh key. One already on record under that order number is refused; a work in the same
    seat and fund with the same title is a likely duplicate (force_new to add it anyway).
    The work is linked to its Assembly seat, as the loader links it."""
    scheme = editor.find_any(values["scheme_id"])
    seat = editor.find_any(values["assembly_seat_id"])
    if seat[3] != state:
        raise EditError(400, "bad_request", f"the seat is in state {seat[3]!r}, not {state!r}")
    code = editor.ledger.fetchone(
        "SELECT scheme_code FROM fund_scheme_current WHERE entity_id = %s", (scheme[0],)
    )
    if code is None or not code[0]:
        raise EditError(400, "bad_request", "the fund scheme has no code on record")
    order = values.get("project_reference")
    if order:
        holder = editor.ledger.find_external(state, "work_order_reference", str(order), scheme[1])
        if holder is not None:
            found = editor.ledger.fetch_required(
                "SELECT public_id FROM entity WHERE id = %s", (holder,)
            )
            raise EditError(
                409, "exists", "A work with this order number is recorded.", {"id": found[0]}
            )
    editor.ledger.cursor.execute(
        "SELECT w.public_id, w.title ->> 'en' FROM work_current w "
        "JOIN work_place wp ON wp.work_id = w.entity_id "
        "WHERE w.scheme_id = %s AND wp.place_id = %s ORDER BY w.public_id",
        (scheme[0], seat[0]),
    )
    wanted = name_key(values["title.en"])
    same = [
        {"id": pid, "title": title}
        for pid, title in editor.ledger.cursor.fetchall()
        if name_key(title) == wanted
    ]
    if same and not force_new:
        raise EditError(
            409,
            "possible_duplicate",
            "A work with this title is recorded in this seat and fund. If it is that one, "
            "edit it; if not, send force_new=true.",
            {"same_title": same},
        )
    key = text.slugify(str(order))[:80] if order else f"staff-{uuid4().hex[:12]}"
    public_id = ids.work(state, str(code[0]), key)
    _taken(editor, public_id, "work")
    entity_id = editor.ledger.entity(public_id, "work", state)
    editor.ledger.identity("work", entity_id, {"state_code": state})
    if order:
        editor.ledger.external_id(
            entity_id, state, "work_order_reference", str(order), scope=scheme[1]
        )
    link = ids.work_place(public_id, seat[1])
    link_id = editor.ledger.entity(link, "work_place", state)
    editor.ledger.identity(
        "work_place", link_id, {"state_code": state, "work_id": entity_id, "place_id": seat[0]}
    )
    return Record(entity_id, public_id, kind, state, scope=seat[0])


def money_event(
    editor: Editor, kind: r.Kind, values: dict[str, Any], state: str, force_new: bool
) -> Record:
    """One step on a work's money trail, keyed like the loader's: the step, its date and its
    order number (else a fresh key). Never the amount: a corrected amount supersedes."""
    owner = editor.find_any(values["work_id"])
    order = values.get("order_reference")
    anchor = name_key(order) or f"staff:{uuid4().hex}"
    base = f"{values['event_type_code']}@{values['event_on']}#{ids.key_hash(anchor)[:8]}"
    key, public_id = _free_id(editor, base, lambda k: ids.money_event(owner[1], k), "step")
    entity_id = editor.ledger.entity(public_id, "money_event", owner[3])
    editor.ledger.identity(
        "money_event",
        entity_id,
        {"state_code": owner[3], "work_id": owner[0], "event_key": key},
    )
    return Record(entity_id, public_id, kind, owner[3], scope=_seat_of(editor, owner[0]))


def work_place(
    editor: Editor, kind: r.Kind, values: dict[str, Any], state: str, force_new: bool
) -> Record:
    """A place a work is in (ID = work + place, as the loader)."""
    owner, place = editor.find_any(values["work_id"]), editor.find_any(values["place_id"])
    public_id = ids.work_place(owner[1], place[1])
    _taken(editor, public_id, "place link")
    entity_id = editor.ledger.entity(public_id, "work_place", owner[3])
    editor.ledger.identity(
        "work_place",
        entity_id,
        {"state_code": owner[3], "work_id": owner[0], "place_id": place[0]},
    )
    return Record(entity_id, public_id, kind, owner[3], scope=_seat_of(editor, owner[0]))


def affidavit(
    editor: Editor, kind: r.Kind, values: dict[str, Any], state: str, force_new: bool
) -> Record:
    """An affidavit of a candidacy, keyed by its filing date (as the loader). Its claims are
    scoped to the contest's seat. The document is the request's source (an affidavit)."""
    candidacy = editor.find_any(values["candidacy_id"])
    filing_key = str(values["filed_on"]) if values.get("filed_on") else "undated"
    public_id = ids.affidavit(candidacy[1], filing_key)
    _taken(editor, public_id, "affidavit")
    entity_id = editor.ledger.entity(public_id, "affidavit", candidacy[3])
    editor.ledger.identity(
        "affidavit",
        entity_id,
        {"state_code": candidacy[3], "candidacy_id": candidacy[0], "filing_key": filing_key},
    )
    seat = editor.ledger.fetchone(
        "SELECT c.seat_id FROM candidacy y JOIN contest c ON c.id = y.contest_id WHERE y.id = %s",
        (candidacy[0],),
    )
    return Record(
        entity_id, public_id, kind, candidacy[3], scope=UUID(str(seat[0])) if seat else None
    )


def _line_key(kind: str, values: dict[str, Any]) -> tuple[str, str]:
    """(part, key) of an affidavit line, as the loader keys it."""
    if kind == "affidavit_education":
        return "education", ids.key_hash(
            name_key(values.get("qualification.en")),
            name_key(values.get("institution.en")),
            values.get("year"),
        )[:12]
    if kind == "affidavit_case":
        return "case", text.slugify(str(values["case_number"]))[:80]
    part = kind.removeprefix("affidavit_")
    return part, f"{text.slugify(str(values['line_key']))}:{values['owner_code']}"


def affidavit_line(
    editor: Editor, kind: r.Kind, values: dict[str, Any], state: str, force_new: bool
) -> Record:
    """One line of an affidavit: education, an asset, a liability or a criminal case."""
    owner = editor.find_any(values["affidavit_id"])
    part, key = _line_key(kind.code, values)
    if not key.strip(":"):
        raise EditError(400, "bad_request", "the line needs an item number or case number")
    public_id = ids.affidavit_line(owner[1], part, key)
    _taken(editor, public_id, "line")
    entity_id = editor.ledger.entity(public_id, kind.code, owner[3])
    editor.ledger.identity(
        kind.code,
        entity_id,
        {"state_code": owner[3], "affidavit_id": owner[0], "line_key": key},
    )
    scope = editor.ledger.fetchone(
        "SELECT scope_place_id FROM claim WHERE entity_id = %s AND scope_place_id IS NOT NULL "
        "ORDER BY chain_seq LIMIT 1",
        (owner[0],),
    )
    return Record(
        entity_id, public_id, kind, owner[3], scope=UUID(str(scope[0])) if scope else None
    )


def fund_scheme(
    editor: Editor, kind: r.Kind, values: dict[str, Any], state: str, force_new: bool
) -> Record:
    """A fund scheme, keyed by its code. A union scheme is a national record ('in'), as the
    loaders file MPLADS. A scheme with the same name is a likely duplicate."""
    code = text.code(str(values["scheme_code"]))
    if not code:
        raise EditError(400, "bad_request", "the code needs letters (for example sdf)")
    home = "in" if values.get("government_level_code") in NATIONAL_LEVELS else state
    editor.ledger.cursor.execute(
        "SELECT public_id, name ->> 'en' FROM fund_scheme_current "
        "WHERE state_code IN (%s, 'in') ORDER BY public_id",
        (home,),
    )
    wanted = name_key(values["name.en"])
    same = [
        {"id": pid, "name": name}
        for pid, name in editor.ledger.cursor.fetchall()
        if name_key(name) == wanted
    ]
    if same and not force_new:
        raise EditError(
            409,
            "possible_duplicate",
            "A fund scheme with this name is recorded. If it is that one, edit it; if not, "
            "send force_new=true.",
            {"same_name": same},
        )
    public_id = ids.fund_scheme(home, code)
    _taken(editor, public_id, "fund scheme")
    entity_id = editor.ledger.entity(public_id, "fund_scheme", home)
    editor.ledger.identity("fund_scheme", entity_id, {"state_code": home, "scheme_code": code})
    return Record(entity_id, public_id, kind, home)


def fund_position(
    editor: Editor, kind: r.Kind, values: dict[str, Any], state: str, force_new: bool
) -> Record:
    """One statement of a fund for a place, keyed like the loader's: fund, place, year, the
    statement's date and the document it came from."""
    scheme, place = editor.find_any(values["scheme_id"]), editor.find_any(values["recipient_id"])
    source = editor.creating_source
    if source is None or not source.hash12:
        raise EditError(400, "bad_request", "a fund statement needs its document: name its source")
    year, as_of = int(values["financial_year_start"]), str(values["statement_as_of"])
    statement_key = f"staff/{source.hash12}"
    public_id = ids.fund_position(scheme[1], place[1], year, as_of, statement_key)
    _taken(editor, public_id, "fund statement")
    entity_id = editor.ledger.entity(public_id, "fund_position", place[3])
    editor.ledger.identity(
        "fund_position",
        entity_id,
        {
            "state_code": place[3],
            "scheme_id": scheme[0],
            "recipient_id": place[0],
            "financial_year_start": year,
            "statement_as_of": as_of,
            "statement_key": statement_key,
        },
    )
    return Record(entity_id, public_id, kind, place[3], scope=place[0])


def loan(
    editor: Editor, kind: r.Kind, values: dict[str, Any], state: str, force_new: bool
) -> Record:
    """A loan of a local body, keyed like the loader's: its agreement number, else the
    lender, purpose and start date."""
    body = editor.find_any(values["borrower_local_body_id"])
    reference = values.get("agreement_reference")
    key = (
        text.slugify(str(reference))[:80]
        if reference
        else ids.key_hash(
            name_key(values.get("lender_name.en")),
            name_key(values.get("purpose.en")),
            values.get("start_on"),
        )
    )
    public_id = ids.loan(body[1], key)
    _taken(editor, public_id, "loan")
    entity_id = editor.ledger.entity(public_id, "loan", body[3])
    editor.ledger.identity(
        "loan",
        entity_id,
        {"state_code": body[3], "borrower_local_body_id": body[0], "loan_key": key},
    )
    return Record(entity_id, public_id, kind, body[3], scope=body[0])


def organisation(
    editor: Editor, kind: r.Kind, values: dict[str, Any], state: str, force_new: bool
) -> Record:
    """An organisation, ID from its name as the loader mints it (pap-org:<state>/<slug>). A
    national body is filed under 'in'. One with the same name or short name (folded) is a
    likely duplicate; with force_new, a different body that shares the slug gets -2, -3."""
    home = "in" if values.get("government_level_code") in NATIONAL_LEVELS else state
    slug = text.slugify(values["name.en"])[:80]
    if not slug:
        raise EditError(400, "bad_request", "the name needs letters or numbers")
    wanted = {_compact(values["name.en"]), _compact(values.get("short_name.en"))} - {""}
    editor.ledger.cursor.execute(
        "SELECT public_id, name ->> 'en', short_name ->> 'en' FROM organisation_current "
        "WHERE state_code IN (%s, 'in') ORDER BY public_id",
        (home,),
    )
    same = [
        {"id": pid, "name": n, "short_name": s}
        for pid, n, s in editor.ledger.cursor.fetchall()
        if {_compact(n), _compact(s)} & wanted
    ][:MAX_CANDIDATES]
    if same and not force_new:
        raise EditError(
            409,
            "possible_duplicate",
            f"{len(same)} organisation(s) have this name already. If this is one of them, edit "
            "that record; if not, send force_new=true.",
            {"same_name": same},
        )
    public_id = ids.organisation(home, slug)
    if force_new:
        for attempt in range(2, 100):
            if (
                editor.ledger.fetchone("SELECT 1 FROM entity WHERE public_id = %s", (public_id,))
                is None
            ):
                break
            public_id = ids.organisation(home, f"{slug}-{attempt}")
    _taken(editor, public_id, "organisation")
    entity_id = editor.ledger.entity(public_id, "organisation", home)
    editor.ledger.identity(
        "organisation", entity_id, {"state_code": home, "org_kind_code": values["org_kind_code"]}
    )
    return Record(entity_id, public_id, kind, home)


def _same_state(*refs: tuple[UUID, str, str, str]) -> str:
    """The one state all linked records are in (a link never crosses states)."""
    states = {ref[3] for ref in refs}
    if len(states) != 1:
        raise EditError(
            400,
            "bad_request",
            "these records are in different states (" + ", ".join(sorted(states)) + "); a link "
            "joins records of one state",
        )
    return states.pop()


def local_body_district(
    editor: Editor, kind: r.Kind, values: dict[str, Any], state: str, force_new: bool
) -> Record:
    """A local body's district (ID = body + district, as the loader)."""
    body, district = (
        editor.find_any(values["local_body_id"]),
        editor.find_any(values["district_id"]),
    )
    home = _same_state(body, district)
    public_id = ids.body_district(body[1], district[1])
    _taken(editor, public_id, "district link")
    entity_id = editor.ledger.entity(public_id, "local_body_district", home)
    editor.ledger.identity(
        "local_body_district",
        entity_id,
        {
            "state_code": home,
            "local_body_id": body[0],
            "district_id": district[0],
            "assignment_key": str(values.get("from_on") or "current"),
        },
    )
    return Record(entity_id, public_id, kind, home)


def place_overlap(
    editor: Editor, kind: r.Kind, values: dict[str, Any], state: str, force_new: bool
) -> Record:
    """A ward or body in an Assembly segment (ID = place + seat, as the loader); the mapping
    is keyed by the seat's delimitation."""
    place, seat = editor.find_any(values["place_id"]), editor.find_any(values["assembly_seat_id"])
    home = _same_state(place, seat)
    year = editor.ledger.fetch_required(
        "SELECT delimitation_year FROM constituency WHERE id = %s", (seat[0],)
    )[0]
    public_id = ids.overlap(place[1], seat[1])
    _taken(editor, public_id, "overlap")
    entity_id = editor.ledger.entity(public_id, "place_overlap", home)
    editor.ledger.identity(
        "place_overlap",
        entity_id,
        {
            "state_code": home,
            "place_id": place[0],
            "assembly_seat_id": seat[0],
            "mapping_key": f"delimitation-{year}",
        },
    )
    return Record(entity_id, public_id, kind, home, scope=seat[0])


def pin_code_ward(
    editor: Editor, kind: r.Kind, values: dict[str, Any], state: str, force_new: bool
) -> Record:
    """A PIN code a ward covers (ID = ward + PIN)."""
    ward = editor.find_any(values["ward_id"])
    pin = str(values["pin_code"])
    public_id = ids.pin_ward(ward[1], pin)
    _taken(editor, public_id, "PIN code link")
    entity_id = editor.ledger.entity(public_id, "pin_code_ward", ward[3])
    editor.ledger.identity(
        "pin_code_ward", entity_id, {"state_code": ward[3], "pin_code": pin, "ward_id": ward[0]}
    )
    return Record(entity_id, public_id, kind, ward[3], scope=ward[0])


def _same_named_places(
    editor: Editor,
    entity_type: str,
    state: str,
    name: str,
    extra: str = "",
    params: tuple[Any, ...] = (),
) -> list[dict[str, str]]:
    """Live places of one kind and state whose English name folds to the same key."""
    editor.ledger.cursor.execute(
        "SELECT pc.public_id, pc.name ->> 'en' FROM place_current pc "  # noqa: S608 - extra is a literal from this module
        "JOIN entity e ON e.id = pc.entity_id WHERE e.entity_type_code = %s "
        f"AND pc.state_code = %s {extra} ORDER BY pc.public_id",
        (entity_type, state, *params),
    )
    wanted = name_key(name)
    return [
        {"id": pid, "name": shown}
        for pid, shown in editor.ledger.cursor.fetchall()
        if name_key(shown) == wanted
    ][:MAX_CANDIDATES]


def _refuse_same_name(same: list[dict[str, str]], what: str, force_new: bool) -> None:
    if same and not force_new:
        raise EditError(
            409,
            "possible_duplicate",
            f"{len(same)} {what}(s) have this name already. If this is one of them, edit that "
            "record; if not, send force_new=true.",
            {"same_name": same},
        )


def _new_place(
    editor: Editor,
    kind: r.Kind,
    public_id: str,
    state: str,
    identity: dict[str, Any],
    row: dict[str, Any],
    scope: UUID | None = None,
) -> Record:
    """Register a place, its identity row and the first row of its page. The page row holds
    what the ID says (type, number, year, body); the claims written next give the rest, and
    the projector rebuilds the row from them."""
    _taken(editor, public_id, kind.label.lower())
    entity_id = editor.ledger.entity(public_id, kind.code, state)
    editor.ledger.identity(kind.code, entity_id, {"state_code": state, **identity})
    editor.ledger.upsert_current("place_current", entity_id, public_id, state, row, {})
    return Record(entity_id, public_id, kind, state, scope=scope)


def constituency(
    editor: Editor, kind: r.Kind, values: dict[str, Any], state: str, force_new: bool
) -> Record:
    """A Lok Sabha or Assembly seat (ID = state, delimitation, type, number). A seat of the
    same type and delimitation with the same name is a likely duplicate."""
    seat_type, number = values["seat_type_code"], int(values["eci_number"])
    year = int(values["delimitation_year"])
    same = _same_named_places(
        editor,
        "constituency",
        state,
        values["name.en"],
        "AND pc.seat_type_code = %s AND pc.delimitation_year = %s",
        (seat_type, year),
    )
    _refuse_same_name(same, "seat", force_new)
    public_id = ids.constituency(state, seat_type, year, number)
    return _new_place(
        editor,
        kind,
        public_id,
        state,
        {"seat_type_code": seat_type, "eci_number": number, "delimitation_year": year},
        {
            "place_type_code": PLACE_ASSEMBLY if seat_type == "ac" else PLACE_LOK_SABHA,
            "slug": text.slugify(values["name.en"]),
            "eci_number": number,
            "seat_type_code": seat_type,
            "delimitation_year": year,
        },
    )


def local_body(
    editor: Editor, kind: r.Kind, values: dict[str, Any], state: str, force_new: bool
) -> Record:
    """A local body (ID = state, type, LGD code). One of the same type and state with the
    same name is a likely duplicate. Its district is added as a district link."""
    type_code, lgd = values["type_code"], str(values["lgd_code"])
    same = _same_named_places(
        editor,
        "local_body",
        state,
        values["name.en"],
        "AND pc.local_body_type_code = %s",
        (type_code,),
    )
    _refuse_same_name(same, "local body", force_new)
    public_id = ids.local_body(state, type_code, lgd)
    return _new_place(
        editor,
        kind,
        public_id,
        state,
        {"type_code": type_code, "lgd_code": lgd},
        {
            "place_type_code": PLACE_LOCAL_BODY,
            "slug": text.slugify(values["name.en"]),
            "lgd_code": lgd,
            "local_body_type_code": type_code,
        },
    )


def ward(
    editor: Editor, kind: r.Kind, values: dict[str, Any], state: str, force_new: bool
) -> Record:
    """A ward of a local body in one delimitation (ID = body, year, number). Its state is
    its body's. A ward numbered the same in another delimitation is another ward."""
    body = editor.find_any(values["local_body_id"])
    year, number = int(values["delimitation_year"]), int(values["ward_number"])
    body_type = editor.ledger.fetchone(
        "SELECT local_body_type_code FROM place_current WHERE entity_id = %s", (body[0],)
    )
    public_id = ids.ward(body[1], year, number)
    return _new_place(
        editor,
        kind,
        public_id,
        body[3],
        {"local_body_id": body[0], "delimitation_year": year, "ward_number": number},
        {
            "place_type_code": PLACE_WARD,
            "slug": f"ward-{number}",
            "ward_number": number,
            "delimitation_year": year,
            "local_body_id": body[0],
            "local_body_type_code": body_type[0] if body_type else None,
        },
        scope=body[0],
    )


def district(
    editor: Editor, kind: r.Kind, values: dict[str, Any], state: str, force_new: bool
) -> Record:
    """A district (ID = state and LGD code). One with the same name is a likely duplicate."""
    lgd = str(values["lgd_code"])
    _refuse_same_name(
        _same_named_places(editor, "district", state, values["name.en"]), "district", force_new
    )
    public_id = ids.district(state, lgd)
    return _new_place(
        editor,
        kind,
        public_id,
        state,
        {"lgd_code": lgd},
        {"place_type_code": PLACE_DISTRICT, "slug": text.slugify(values["name.en"])},
    )


def post(
    editor: Editor, kind: r.Kind, values: dict[str, Any], state: str, force_new: bool
) -> Record:
    """An office at a place (ID = place, role and key, as the loaders mint it). The role must
    fit the place; a committee post names its committee; a minister's key is the ministry."""
    place = editor.find_any(values["place_id"])
    role = values["role_code"]
    fits = ROLE_PLACES.get(role)
    if fits is not None:
        wanted_type, seat_type = fits
        found_seat = (
            editor.ledger.fetchone(
                "SELECT seat_type_code FROM constituency WHERE id = %s", (place[0],)
            )
            if place[2] == "constituency"
            else None
        )
        if place[2] != wanted_type or (seat_type and (found_seat or [None])[0] != seat_type):
            where = {"pc": "a Lok Sabha seat", "ac": "an Assembly seat"}.get(
                seat_type or "", f"a {wanted_type.replace('_', ' ')}"
            )
            raise EditError(
                422,
                "rule_broken",
                "The post would break a rule.",
                {"fields": {"place_id": f"a {role.replace('_', ' ')} sits for {where}"}},
            )
    raw_key = values.get("post_key") or ""
    if role in KEYED_ROLES and not raw_key:
        raise EditError(
            422,
            "rule_broken",
            "The post would break a rule.",
            {"fields": {"post_key": "a committee post names its committee"}},
        )
    key = text.slugify(raw_key)[:80] if role == "minister" else raw_key
    public_id = ids.post(place[1], role, key)
    _taken(editor, public_id, "post")
    entity_id = editor.ledger.entity(public_id, "post", place[3])
    editor.ledger.identity(
        "post",
        entity_id,
        {"state_code": place[3], "place_id": place[0], "role_code": role, "post_key": key},
    )
    return Record(entity_id, public_id, kind, place[3], scope=place[0])


# ---------------------------------------------------------------- elections and terms

_BYE_SEAT = re.compile(r"-bye-(\d+)$")
# House that sits after each kind of election (the collection loader's pairing).
_HOUSE_OF = {"ac": "state_assembly", "pc": "lok_sabha", "lb": "local_council"}
# House a post's holder sits in; a post not listed here has no House term.
_POST_HOUSE = {
    "mp": "lok_sabha",
    "mla": "state_assembly",
    "chief_minister": "state_assembly",
    "minister": "state_assembly",
}


def _broken(field: str, message: str, what: str = "record") -> EditError:
    return EditError(
        422, "rule_broken", f"The {what} would break a rule.", {"fields": {field: message}}
    )


def election(
    editor: Editor, kind: r.Kind, values: dict[str, Any], state: str, force_new: bool
) -> Record:
    """An election (ID = authority, state, poll month, kind, as the collection loader). A Lok
    Sabha poll is national; a by-election's kind names its seat. One with the same name (the
    loader's folded election key) in the state or the country is a likely duplicate."""
    stored = values["election_type_code"]
    id_kind = ELECTION_KINDS[stored][0]
    if stored.endswith("_bye"):
        id_kind = f"{id_kind}-{int(values['seat_number'])}"
    home = "in" if stored.startswith("pc_") else state
    public_id = ids.election(values["authority_code"], home, str(values["poll_on"])[:7], id_kind)
    _taken(editor, public_id, "election")
    editor.ledger.cursor.execute(
        "SELECT public_id, name ->> 'en' FROM election_current WHERE state_code IN (%s, 'in') "
        "ORDER BY public_id",
        (home,),
    )
    wanted = election_key(values["name.en"])
    same = [
        {"id": pid, "name": shown}
        for pid, shown in editor.ledger.cursor.fetchall()
        if shown and election_key(shown) == wanted
    ][:MAX_CANDIDATES]
    _refuse_same_name(same, "election", force_new)
    entity_id = editor.ledger.entity(public_id, "election", home)
    editor.ledger.identity(
        "election",
        entity_id,
        {
            "state_code": home,
            "authority_code": values["authority_code"],
            "election_type_code": stored,
        },
    )
    return Record(entity_id, public_id, kind, home)


def contest(
    editor: Editor, kind: r.Kind, values: dict[str, Any], state: str, force_new: bool
) -> Record:
    """One seat in one election (ID = election + seat, as the loader). The seat fits the
    election: an Assembly seat in an Assembly poll, a Lok Sabha seat in a Lok Sabha poll, a
    ward in a local body poll; a by-election's seat is the one its ID names."""
    poll, seat = editor.find_any(values["election_id"]), editor.find_any(values["seat_id"])
    stored = editor.ledger.fetch_required(
        "SELECT election_type_code FROM election WHERE id = %s", (poll[0],)
    )[0]
    wanted = ELECTION_KINDS.get(stored, ("", ""))[1]
    if seat[2] == "constituency":
        seat_type, number = editor.ledger.fetch_required(
            "SELECT seat_type_code, eci_number FROM constituency WHERE id = %s", (seat[0],)
        )
    else:
        seat_type, number = (
            "ward",
            editor.ledger.fetch_required("SELECT ward_number FROM ward WHERE id = %s", (seat[0],))[
                0
            ],
        )
    if seat_type != wanted:
        where = {"ac": "an Assembly seat", "pc": "a Lok Sabha seat", "ward": "a ward"}
        raise _broken(
            "seat_id", f"this election is fought in {where.get(wanted, wanted)}", "contest"
        )
    if poll[3] not in ("in", seat[3]):
        raise _broken("seat_id", f"the seat is in {seat[3]}, the election in {poll[3]}", "contest")
    bye = _BYE_SEAT.search(poll[1])
    if bye and int(bye.group(1)) != int(number):
        raise _broken(
            "seat_id",
            f"this by-election fills seat or ward {bye.group(1)}, not {number}",
            "contest",
        )
    public_id = ids.contest(poll[1], seat[1])
    _taken(editor, public_id, "contest")
    entity_id = editor.ledger.entity(public_id, "contest", seat[3])
    editor.ledger.identity(
        "contest",
        entity_id,
        {"state_code": seat[3], "election_id": poll[0], "seat_id": seat[0]},
    )
    return Record(entity_id, public_id, kind, seat[3], scope=seat[0])


def candidacy(
    editor: Editor, kind: r.Kind, values: dict[str, Any], state: str, force_new: bool
) -> Record:
    """A person standing in a contest (ID = contest + person, as the loader): once each."""
    race, person = editor.find_any(values["contest_id"]), editor.find_any(values["person_id"])
    seat = editor.ledger.fetch_required("SELECT seat_id FROM contest WHERE id = %s", (race[0],))[0]
    public_id = ids.candidacy(race[1], person[1])
    _taken(editor, public_id, "candidacy")
    entity_id = editor.ledger.entity(public_id, "candidacy", race[3])
    editor.ledger.identity(
        "candidacy",
        entity_id,
        {"state_code": race[3], "contest_id": race[0], "person_id": person[0]},
    )
    return Record(entity_id, public_id, kind, race[3], scope=UUID(str(seat)))


def legislature_term(
    editor: Editor, kind: r.Kind, values: dict[str, Any], state: str, force_new: bool
) -> Record:
    """A term of the Lok Sabha, an Assembly or a council (ID = House place, House, term key,
    as the loader). The key is the one given, else the election's year, else a council's
    first and last sitting years, else the first sitting's year. A term of the same House
    from the same year is a likely duplicate."""
    body = values["body_code"]
    if body == "local_council":
        place = editor.find_any(values["body_place_id"])
    else:
        place = editor.find_any(ids.state("in" if body == "lok_sabha" else state))
    home = place[3]
    poll = editor.find_any(values["election_id"]) if values.get("election_id") else None
    year = None
    if poll is not None:
        stored, year = editor.ledger.fetch_required(
            "SELECT e.election_type_code, c.election_year FROM election e "
            "LEFT JOIN election_current c ON c.entity_id = e.id WHERE e.id = %s",
            (poll[0],),
        )
        if _HOUSE_OF.get(str(stored)[:2]) != body:
            raise _broken("election_id", "this election does not fill this House", "term")
    start, end = values.get("start_on"), values.get("end_on")
    key = values.get("term_key")
    if not key:
        if year:
            key = str(year)
        elif body == "local_council" and start and end:
            key = f"{str(start)[:4]}-{str(end)[:4]}"
        elif start:
            key = str(start)[:4]
        else:
            raise _broken("start_on", "give the first sitting, the election or a term key", "term")
    public_id = ids.legislature_term(place[1], body, str(key))
    _taken(editor, public_id, "House term")
    editor.ledger.cursor.execute(
        "SELECT e.public_id FROM legislature_term t JOIN entity e ON e.id = t.id "
        "WHERE t.body_code = %s AND t.body_place_id = %s AND left(t.term_key, 4) = %s "
        "ORDER BY e.public_id",
        (body, place[0], str(key)[:4]),
    )
    same = [{"id": row[0]} for row in editor.ledger.cursor.fetchall()][:MAX_CANDIDATES]
    if same and not force_new:
        raise EditError(
            409,
            "possible_duplicate",
            "This House already has a term from the same year. If this is it, edit that "
            "record; if not, send force_new=true.",
            {"same_term": same},
        )
    entity_id = editor.ledger.entity(public_id, "legislature_term", home)
    editor.ledger.identity(
        "legislature_term",
        entity_id,
        {"state_code": home, "body_code": body, "body_place_id": place[0], "term_key": str(key)},
    )
    return Record(entity_id, public_id, kind, home)


def office_term(
    editor: Editor, kind: r.Kind, values: dict[str, Any], state: str, force_new: bool
) -> Record:
    """A person holding a post for a term (ID = post + term key, as the loader). The key is
    the one given, else the House term's, else the start year. The House term must be the
    one the post sits in. Its first page row carries the post, person, place and House term;
    the claims written next give the rest."""
    post_ref, person = editor.find_any(values["post_id"]), editor.find_any(values["person_id"])
    place_id, role, place_type = editor.ledger.fetch_required(
        "SELECT p.place_id, p.role_code, e.entity_type_code FROM post p "
        "JOIN entity e ON e.id = p.place_id WHERE p.id = %s",
        (post_ref[0],),
    )
    house = None
    house_key = None
    if values.get("legislature_term_id"):
        house = editor.find_any(values["legislature_term_id"])
        body, body_place, house_key = editor.ledger.fetch_required(
            "SELECT body_code, body_place_id, term_key FROM legislature_term WHERE id = %s",
            (house[0],),
        )
        if place_type == "ward":
            council = editor.ledger.fetch_required(
                "SELECT local_body_id FROM ward WHERE id = %s", (place_id,)
            )[0]
        else:
            council = place_id
        wanted = _POST_HOUSE.get(role, "local_council")
        fits = body == wanted and (wanted != "local_council" or body_place == council)
        if not fits:
            raise _broken(
                "legislature_term_id",
                f"a {role.replace('_', ' ')} does not sit in this House term",
                "term",
            )
    key = values.get("term_key") or house_key
    if not key and values.get("start_on"):
        key = str(values["start_on"])[:4]
    if not key:
        raise _broken("start_on", "give the start date, the House term or a term key", "term")
    public_id = ids.office_term(post_ref[1], str(key))
    found = editor.ledger.fetchone(
        "SELECT e.id, pc.name ->> 'en' FROM entity e JOIN office_term t ON t.id = e.id "
        "LEFT JOIN person_current pc ON pc.entity_id = t.person_id WHERE e.public_id = %s",
        (public_id,),
    )
    if found is not None:
        withdrawn = UUID(str(found[0])) in editor.withdrawn_among([UUID(str(found[0]))])
        raise EditError(
            409,
            "exists",
            f"This post already has a term {key}"
            + (f" (held by {found[1]})" if found[1] else "")
            + (
                ", withdrawn; restore it instead."
                if withdrawn
                else ". A second holder in the same House term (after a by-election) needs "
                f"its own term_key, such as {key}-2."
            ),
            {"id": public_id},
        )
    entity_id = editor.ledger.entity(public_id, "office_term", post_ref[3])
    editor.ledger.identity(
        "office_term",
        entity_id,
        {
            "state_code": post_ref[3],
            "post_id": post_ref[0],
            "person_id": person[0],
            "term_key": str(key),
        },
    )
    editor.ledger.upsert_current(
        "office_term_current",
        entity_id,
        public_id,
        post_ref[3],
        {
            "post_id": post_ref[0],
            "person_id": person[0],
            "place_id": place_id,
            "legislature_term_id": house[0] if house else None,
        },
        {},
    )
    return Record(entity_id, public_id, kind, post_ref[3], scope=UUID(str(place_id)))


def party_role(
    editor: Editor, kind: r.Kind, values: dict[str, Any], state: str, force_new: bool
) -> Record:
    """A role inside a party (ID = party + the role's English name), shared by everyone who
    holds it (alter 0021). National, like the party it belongs to."""
    party = editor.find_any(values["party_id"])
    key = text.slugify(values["name.en"])[:60]
    if not key or key == "item":
        raise _broken("name.en", "the role needs letters or digits in English", "party role")
    public_id = ids.party_role(party[1], key)
    _taken(editor, public_id, "party role")
    entity_id = editor.ledger.entity(public_id, "party_role", state)
    editor.ledger.identity(
        "party_role",
        entity_id,
        {"state_code": state, "party_id": party[0], "role_key": key},
    )
    return Record(entity_id, public_id, kind, state)


def party_position(
    editor: Editor, kind: r.Kind, values: dict[str, Any], state: str, force_new: bool
) -> Record:
    """A documented role inside a party (ID = party + person + role and start year). Filed
    under the person's state: a party is national, the role is held somewhere. A party role
    picked from the party's list (alter 0021) must be a role of the same party, and gives
    the role's name when none was typed."""
    party, person = editor.find_any(values["party_id"]), editor.find_any(values["person_id"])
    held = None
    if values.get("party_role_id"):
        held = editor.find_any(values["party_role_id"])
        owner = editor.ledger.fetch_required(
            "SELECT party_id FROM party_role WHERE id = %s", (held[0],)
        )[0]
        if UUID(str(owner)) != party[0]:
            raise _broken("party_role_id", "this role belongs to another party", "position")
        if not values.get("role.en"):
            name = editor.ledger.fetchone(
                "SELECT c.value #>> '{}' FROM claim c WHERE c.entity_id = %s "
                "AND c.field_key = 'name.en' ORDER BY c.valid_from DESC, c.chain_seq DESC "
                "LIMIT 1",
                (held[0],),
            )
            values["role.en"] = name[0] if name else held[1].rsplit("#", 1)[-1]
    role = text.slugify(values["role.en"])[:60]
    if not role:
        raise _broken("role.en", "the role needs letters or digits in English", "position")
    start = values.get("start_on")
    key = f"{role}-{str(start)[:4]}" if start else role
    public_id = ids.party_position(party[1], person[1], key)
    _taken(editor, public_id, "party position")
    entity_id = editor.ledger.entity(public_id, "party_position", person[3])
    editor.ledger.identity(
        "party_position",
        entity_id,
        {
            "state_code": person[3],
            "party_id": party[0],
            "person_id": person[0],
            "position_key": key,
            **({"party_role_id": held[0]} if held else {}),
        },
    )
    return Record(entity_id, public_id, kind, person[3])


# ---------------------------------------------------------------- manifestos and statements


def manifesto(
    editor: Editor, kind: r.Kind, values: dict[str, Any], state: str, force_new: bool
) -> Record:
    """A manifesto (ID = election, issuer, language and the place it covers, as the
    collection loader). A local manifesto covers a local body or ward of a local poll."""
    poll, issuer = editor.find_any(values["election_id"]), editor.find_any(values["issuer_id"])
    scope = editor.find_any(values["scope_place_id"]) if values.get("scope_place_id") else None
    if scope is not None:
        stored = editor.ledger.fetch_required(
            "SELECT election_type_code FROM election WHERE id = %s", (poll[0],)
        )[0]
        if not str(stored).startswith("lb_"):
            raise _broken(
                "scope_place_id", "only a local body poll has local manifestos", "manifesto"
            )
    home = scope[3] if scope else (state if poll[3] == "in" else poll[3])
    key = values["language_tag"]
    public_id = ids.manifesto(poll[1], issuer[1], key + (f"@{scope[1]}" if scope else ""))
    _taken(editor, public_id, "manifesto")
    entity_id = editor.ledger.entity(public_id, "manifesto", home)
    editor.ledger.identity(
        "manifesto",
        entity_id,
        {
            "state_code": home,
            "election_id": poll[0],
            "issuer_id": issuer[0],
            "scope_place_id": scope[0] if scope else None,
            "manifesto_key": key,
        },
    )
    return Record(entity_id, public_id, kind, home, scope=scope[0] if scope else None)


def promise(
    editor: Editor, kind: r.Kind, values: dict[str, Any], state: str, force_new: bool
) -> Record:
    """A promise, numbered as in its manifesto (ID = manifesto + number, as the loader). Its
    words in the manifesto's own language are required: a translation is never the only
    text (rule 8)."""
    book = editor.find_any(values["manifesto_id"])
    original = editor.ledger.fetch_required(
        "SELECT manifesto_key FROM manifesto WHERE id = %s", (book[0],)
    )[0]
    wanted = f"promise_text.{original}"
    if original in LANGUAGES and not values.get(wanted):
        raise _broken(wanted, "give the promise in the manifesto's own language", "promise")
    public_id = ids.promise(book[1], int(values["sequence_no"]))
    _taken(editor, public_id, "promise")
    entity_id = editor.ledger.entity(public_id, "promise", book[3])
    editor.ledger.identity(
        "promise",
        entity_id,
        {"state_code": book[3], "manifesto_id": book[0], "sequence_no": int(values["sequence_no"])},
    )
    return Record(entity_id, public_id, kind, book[3])


def government_claim(
    editor: Editor, kind: r.Kind, values: dict[str, Any], state: str, force_new: bool
) -> Record:
    """What a government says about a promise or a place ("97% done"), kept apart from the
    documented status. The document is the request's source; the ID is the subject and a
    hash of the words and date, as the loader mints it. A statement about the same subject
    on the same day in the same document is a likely duplicate (in another language)."""
    source = editor.creating_source
    if source is None:
        raise EditError(400, "bad_request", "a government statement needs its document")
    subject = editor.find_any(values["subject_id"])
    words = values.get("statement.ml") or values.get("statement.en")
    issued = values.get("issued_on")
    key = ids.key_hash(name_key(words), issued)[:12]
    public_id = ids.government_claim(subject[1], key)
    _taken(editor, public_id, "government statement")
    editor.ledger.cursor.execute(
        "SELECT e.public_id FROM government_claim g JOIN entity e ON e.id = g.id "
        "WHERE g.subject_id = %s AND g.source_record_id = %s ORDER BY 1",
        (subject[0], source.id),
    )
    same = [{"id": row[0]} for row in editor.ledger.cursor.fetchall()][:MAX_CANDIDATES]
    if same and not force_new:
        raise EditError(
            409,
            "possible_duplicate",
            "This document already has a statement about this subject. If this is it, edit "
            "that record; if not, send force_new=true.",
            {"same_document": same},
        )
    entity_id = editor.ledger.entity(public_id, "government_claim", subject[3])
    editor.ledger.identity(
        "government_claim",
        entity_id,
        {
            "state_code": subject[3],
            "source_record_id": source.id,
            "subject_id": subject[0],
            "statement_key": key,
        },
    )
    return Record(entity_id, public_id, kind, subject[3])


def field_observation(
    editor: Editor, kind: r.Kind, values: dict[str, Any], state: str, force_new: bool
) -> Record:
    """What the team saw at a work site or a ward sabha (ID = work or ward, the day and a
    hash of the words, as the loader). It cites the request's source as its notes, and is
    always our observation: shown beside an official figure, never instead of one."""
    source = editor.creating_source
    if source is None:
        raise EditError(400, "bad_request", "an observation needs its notes or photos")
    visit = values["visit_kind_code"]
    subject = editor.find_any(
        values["work_id"] if visit == "work_site_check" else values["ward_id"]
    )
    words = values.get("observation.ml") or values.get("observation.en")
    key = f"{values['observed_on']}#{ids.key_hash(name_key(words))[:8]}"
    public_id = ids.observation(subject[1], key)
    _taken(editor, public_id, "observation")
    entity_id = editor.ledger.entity(public_id, "field_observation", subject[3])
    editor.ledger.identity(
        "field_observation",
        entity_id,
        {
            "state_code": subject[3],
            "visit_kind_code": visit,
            "ward_id": subject[0] if visit == "ward_sabha_visit" else None,
            "work_id": subject[0] if visit == "work_site_check" else None,
            "observation_key": key,
        },
    )
    editor.ledger.cursor.execute(
        "INSERT INTO field_observation_source (observation_id, source_record_id) VALUES (%s, %s)",
        (entity_id, source.id),
    )
    scope = subject[0] if visit == "ward_sabha_visit" else None
    return Record(entity_id, public_id, kind, subject[3], scope=scope)


def source_record(
    editor: Editor, kind: r.Kind, values: dict[str, Any], state: str, force_new: bool
) -> Record:
    """A web link kept as a source (ID from the link and its title, as every source given in
    a request). One already kept with the same link is a likely duplicate."""
    url, title = values["url"], values["title.en"]
    editor.ledger.cursor.execute(
        "SELECT public_id, title ->> 'en' FROM source_current WHERE original_url = %s "
        "ORDER BY public_id",
        (url,),
    )
    same = [{"id": pid, "title": t} for pid, t in editor.ledger.cursor.fetchall()]
    exact = [each for each in same if each["title"] == title]
    if exact:
        _taken(editor, exact[0]["id"], "source")
    if same and not force_new:
        raise EditError(
            409,
            "possible_duplicate",
            f"{len(same)} source(s) have this link already. If this is one of them, cite it by "
            "its ID; if not, send force_new=true.",
            {"same_link": same[:MAX_CANDIDATES]},
        )
    document_on = values.get("document_on")
    row = editor.ledger.source(
        SourceDef(
            key="staff",
            title=title,
            publisher=values["issuer_name.en"],
            url=url,
            record_type_code=values.get("record_type_code") or "web_page",
            document_on=date.fromisoformat(document_on) if document_on else None,
            official_reference=values.get("official_reference"),
            publishable=values.get("publishable", True) is not False,
        ),
        state,
    )
    editor.creating_source = row
    public_id = editor.ledger.fetch_required(
        "SELECT public_id FROM entity WHERE id = %s", (row.id,)
    )[0]
    return Record(row.id, public_id, kind, state)


# ---------------------------------------------------------------- council meetings


def _minute_key(raw: Any, what: str) -> str:
    """A number from the minutes as a key inside an ID ("12/2031" -> "12-2031")."""
    key = text.slugify(str(raw))[:40]
    if not key:
        raise _broken(what, "use letters or digits", "record")
    return key


def council_meeting(
    editor: Editor, kind: r.Kind, values: dict[str, Any], state: str, force_new: bool
) -> Record:
    """A meeting of a local council (ID = body + day, and its number when given). A second
    meeting the same day needs its number; one already on record that day without a number
    is likely the same meeting."""
    body = editor.find_any(values["local_body_id"])
    met_on = str(values["met_on"])
    number = values.get("sitting_number")
    key = f"{met_on}-{_minute_key(number, 'sitting_number')}" if number else met_on
    public_id = ids.council_meeting(body[1], key)
    _taken(editor, public_id, "meeting")
    editor.ledger.cursor.execute(
        "SELECT e.public_id FROM council_meeting m JOIN entity e ON e.id = m.id "
        "WHERE m.local_body_id = %s AND left(m.meeting_key, 10) = %s ORDER BY 1",
        (body[0], met_on),
    )
    same = [{"id": row[0]} for row in editor.ledger.cursor.fetchall()][:MAX_CANDIDATES]
    if same and not force_new:
        raise EditError(
            409,
            "possible_duplicate",
            "This council already has a meeting on this day. If this is it, edit that record; "
            "if not, give its number and send force_new=true.",
            {"same_day": same},
        )
    entity_id = editor.ledger.entity(public_id, "council_meeting", body[3])
    editor.ledger.identity(
        "council_meeting",
        entity_id,
        {"state_code": body[3], "local_body_id": body[0], "meeting_key": key},
    )
    return Record(entity_id, public_id, kind, body[3], scope=body[0])


def council_decision(
    editor: Editor, kind: r.Kind, values: dict[str, Any], state: str, force_new: bool
) -> Record:
    """One item of a meeting's minutes (ID = meeting + item number)."""
    meeting = editor.find_any(values["meeting_id"])
    body = editor.ledger.fetch_required(
        "SELECT local_body_id FROM council_meeting WHERE id = %s", (meeting[0],)
    )[0]
    key = _minute_key(values["item_number"], "item_number")
    public_id = ids.council_decision(meeting[1], key)
    _taken(editor, public_id, "decision")
    entity_id = editor.ledger.entity(public_id, "council_decision", meeting[3])
    editor.ledger.identity(
        "council_decision",
        entity_id,
        {"state_code": meeting[3], "meeting_id": meeting[0], "decision_key": key},
    )
    return Record(entity_id, public_id, kind, meeting[3], scope=UUID(str(body)))


CREATORS: dict[str, Creator] = {
    "constituency": constituency,
    "local_body": local_body,
    "ward": ward,
    "district": district,
    "post": post,
    "election": election,
    "contest": contest,
    "candidacy": candidacy,
    "legislature_term": legislature_term,
    "office_term": office_term,
    "party_position": party_position,
    "manifesto": manifesto,
    "promise": promise,
    "government_claim": government_claim,
    "field_observation": field_observation,
    "source_record": source_record,
    "council_meeting": council_meeting,
    "council_decision": council_decision,
    "organisation": organisation,
    "local_body_district": local_body_district,
    "place_overlap": place_overlap,
    "pin_code_ward": pin_code_ward,
    "person": person,
    "person_link": person_link,
    "party_role": party_role,
    "party": _party_like,
    "front": _party_like,
    "front_membership": front_membership,
    "promise_place": promise_place,
    "evidence_link": evidence_link,
    "work": work,
    "money_event": money_event,
    "work_place": work_place,
    "affidavit": affidavit,
    "affidavit_education": affidavit_line,
    "affidavit_asset": affidavit_line,
    "affidavit_liability": affidavit_line,
    "affidavit_case": affidavit_line,
    "fund_scheme": fund_scheme,
    "fund_position": fund_position,
    "loan": loan,
}
