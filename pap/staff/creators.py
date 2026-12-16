"""Make the identity of a new record (POST /staff/v1/kinds/{kind}/records).

A creator mints the record's ID the way the loaders do (pap/ingest/ids.py) and writes its
identity row; the edit service then writes one claim per value, with the request's source
and reason. Only the importer decides identity elsewhere; here an editor does, so every
creator refuses a likely duplicate instead of minting a second record for one real thing
(rule 3).
"""

from __future__ import annotations

from collections.abc import Callable
from typing import TYPE_CHECKING, Any
from uuid import UUID

from pap.ingest import ids, text
from pap.ingest.collection.resolve import name_key
from pap.staff.edits import EditError, Record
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
    work = editor.find_any(values["work_id"]) if values.get("work_id") else None
    base = f"{values['event_type_code']}@{values['event_on']}#{source.hash12}"
    key = base
    for attempt in range(2, 100):
        public_id = ids.evidence(promise[1], key)
        found = editor.ledger.fetchone("SELECT id FROM entity WHERE public_id = %s", (public_id,))
        if found is None:
            break
        if UUID(str(found[0])) not in editor.withdrawn_among([UUID(str(found[0]))]):
            raise EditError(409, "exists", "This evidence is already recorded.", {"id": public_id})
        key = f"{base}~{attempt}"
    else:
        raise EditError(409, "exists", "Too many withdrawn links for this document.")
    entity_id = editor.ledger.entity(public_id, "evidence_link", promise[3])
    editor.ledger.identity(
        "evidence_link",
        entity_id,
        {
            "state_code": promise[3],
            "promise_id": promise[0],
            "work_id": work[0] if work else None,
            "evidence_source_id": source.id,
            "evidence_key": key,
        },
    )
    return Record(entity_id, public_id, kind, promise[3])


CREATORS: dict[str, Creator] = {
    "person": person,
    "person_link": person_link,
    "party": _party_like,
    "front": _party_like,
    "front_membership": front_membership,
    "promise_place": promise_place,
    "evidence_link": evidence_link,
}
