"""Match a name or an official code to a PAP record, for the OpenRefine address.

A query is read in this order:
1. a PAP ID (`pap-person:...`, `ocd-division/...`): that record; a merged person's old ID
   gives the person who was kept;
2. an official code: `ac:77` or `pc:12` (Election Commission), `252224` (LGD);
3. a name, in any spelling the site's search knows.

`match` says the answer is certain, so a tool may accept it without a person looking. That is
only an ID, a code that one place has, or a name that exactly one record has. A person found by
name is never certain: two people can share a name (CLAUDE.md, person matching).
"""

from __future__ import annotations

import json
import re
from typing import Any
from uuid import UUID

from pap.api.common.merged import kept_id
from pap.api.places.codes import MAX_CODE, has_lgd_code
from pap.api.records.helpers import labels
from pap.api.search.constants import MIN_LENGTH
from pap.api.search.helpers import matches_of_kind
from pap.db.models import Entity, PlaceCurrent
from pap.shared.constants import LANGUAGES, PLACE_DISTRICT, PLACE_STATE, PLACE_TYPES
from pap.util import names
from pap.util.response import bad_request

KINDS = {
    "person": "Person",
    "place": "Place",
    "party": "Party",
    "election": "Election",
    "promise": "Promise",
    "work": "Public work",
}
PLACE_KINDS = {
    kind: kind.replace("_", " ").capitalize()
    for kind in (PLACE_STATE, PLACE_DISTRICT, *PLACE_TYPES)
}
TYPES = {**KINDS, **PLACE_KINDS}

MAX_QUERIES = 20
MAX_TEXT = 200
DEFAULT_MATCHES = 5
MAX_MATCHES = 25
CERTAIN = 100.0

SEAT = re.compile(r"(ac|pc)[\s:-]*(\d{1,3})", re.IGNORECASE)
NUMBER = re.compile(rf"\d{{1,{MAX_CODE}}}")
PAP_ID = re.compile(r"(pap-[a-z]+:|ocd-division/|ocds-).+")


def manifest(base: str) -> dict[str, Any]:
    """What OpenRefine reads first (Reconciliation Service API 0.2)."""
    return {
        "versions": ["0.1", "0.2"],
        "name": "Political Accountability Platform",
        "identifierSpace": f"{base}records",
        "schemaSpace": f"{base}schema",
        "defaultTypes": [_type("place"), _type("person")],
        "batchSize": 10,
    }


def _type(code: str) -> dict[str, str]:
    return {"id": code, "name": TYPES[code]}


def read_queries(raw: str) -> dict[str, dict[str, Any]]:
    """The `queries` form field: {"q0": {"query": "...", "type": "...", "limit": 5}, ...}."""
    try:
        queries = json.loads(raw)
    except ValueError as exc:
        raise bad_request("queries must be JSON") from exc
    if not isinstance(queries, dict) or not all(isinstance(q, dict) for q in queries.values()):
        raise bad_request('queries must look like {"q0": {"query": "Kalamassery"}}')
    if len(queries) > MAX_QUERIES:
        raise bad_request(f"send at most {MAX_QUERIES} queries at a time")
    return queries


def answer(query: dict[str, Any]) -> dict[str, Any]:
    """The possible matches of one query, the best first."""
    text = query.get("query")
    if not isinstance(text, str) or len(text) > MAX_TEXT or "\x00" in text:
        raise bad_request(f"query must be text of at most {MAX_TEXT} characters")
    kinds = _kinds(query.get("type"))
    limit = query.get("limit", DEFAULT_MATCHES)
    if isinstance(limit, bool) or not isinstance(limit, int) or limit < 1:
        raise bad_request("limit must be a whole number, 1 or more")
    text = text.strip()
    found = _by_id(text, kinds) if PAP_ID.fullmatch(text) else _by_code(text, kinds)
    if found is None:
        found = _by_name(text, kinds, min(limit, MAX_MATCHES))
    return {"result": found[: min(limit, MAX_MATCHES)]}


def _kinds(asked: Any) -> list[str]:
    """The types to look in: one, several, or (none given) places and people."""
    kinds = [asked] if isinstance(asked, str) else asked or ["place", "person"]
    if not isinstance(kinds, list):
        kinds = [None]
    kinds = [k.get("id") if isinstance(k, dict) else k for k in kinds]
    if not all(isinstance(k, str) and k in TYPES for k in kinds):
        raise bad_request(f"type must be one of: {', '.join(TYPES)}")
    return kinds


def _result(public_id: str, name: Any, types: list[str], score: float, match: bool) -> Any:
    shown = name if isinstance(name, dict) else {}
    return {
        "id": public_id,
        "name": next((shown[tag] for tag in LANGUAGES if shown.get(tag)), public_id),
        "type": [_type(t) for t in types],
        "score": round(score, 1),
        "match": match,
    }


def _place(row: PlaceCurrent, score: float, match: bool) -> Any:
    return _result(row.public_id, row.name, _place_types(row.place_type_code), score, match)


def _place_types(subtype: str | None) -> list[str]:
    return [subtype, "place"] if subtype in PLACE_KINDS else ["place"]


def _by_id(public_id: str, kinds: list[str]) -> list[Any]:
    entity = Entity.objects.filter(public_id=public_id).first()
    if entity is None:
        return []
    entity_id: UUID = kept_id(entity.id) or entity.id
    place = PlaceCurrent.objects.filter(entity_id=entity_id).first()
    if place is not None:
        return [_place(place, CERTAIN, True)] if _wanted(place.place_type_code, kinds) else []
    kind, name = labels([entity_id]).get(entity_id, ("", None))
    if kind not in KINDS or kind not in kinds:
        return []
    kept = Entity.objects.get(id=entity_id).public_id
    return [_result(kept, name, [kind], CERTAIN, True)]


def _wanted(place_type: str | None, kinds: list[str]) -> bool:
    return "place" in kinds or place_type in kinds


def _by_code(text: str, kinds: list[str]) -> list[Any] | None:
    """The places with this official code; None when the text is not a code."""
    seat = SEAT.fullmatch(text)
    if seat:
        rows = PlaceCurrent.objects.filter(seat_type_code=seat[1].lower(), eci_number=int(seat[2]))
    elif text.isascii() and NUMBER.fullmatch(text):
        rows = PlaceCurrent.objects.filter(has_lgd_code(text))
    else:
        return None
    places = [r for r in rows.order_by("public_id") if _wanted(r.place_type_code, kinds)]
    return [_place(row, CERTAIN, len(places) == 1) for row in places]


def _by_name(text: str, kinds: list[str], limit: int) -> list[Any]:
    if len(text) < MIN_LENGTH:
        return []
    folded = names.fold_malayalam(text)
    found: dict[str, tuple[Any, str, dict[str, Any]]] = {}
    for asked in kinds:
        kind, subtype = ("place", asked) if asked in PLACE_KINDS else (asked, None)
        # At least a few, so a second record with the same name is never missed.
        for row in matches_of_kind(folded, kind, max(limit, 10), subtype)[0]:
            found.setdefault(row["id"], (row["score"], kind, row))
    rows = sorted(found.values(), key=lambda r: (-float(r[0] or 0), r[2]["id"]))
    exact = [r[2]["id"] for r in rows if _same_name(folded, r[2]["name"])]
    out = []
    for score, kind, row in rows:
        same = row["id"] in exact
        types = _place_types(row["subtype"]) if kind == "place" else [kind]
        certain = same and len(exact) == 1 and kind != "person"
        points = CERTAIN if same else min(float(score or 0), 0.99) * 100
        out.append(_result(row["id"], row["name"], types, points, certain))
    return sorted(out, key=lambda r: -r["score"])


def _same_name(text: str, name: Any) -> bool:
    values = name.values() if isinstance(name, dict) else ()
    return any(
        isinstance(v, str) and names.fold_malayalam(v).casefold() == text.casefold() for v in values
    )
