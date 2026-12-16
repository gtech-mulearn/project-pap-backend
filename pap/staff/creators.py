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

from pap.ingest import ids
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


CREATORS: dict[str, Creator] = {"person": person, "person_link": person_link}
