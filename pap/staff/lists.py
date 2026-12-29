"""Tables and drop-downs for every record kind (admin dashboard notes A10, A19, A26).

    GET /staff/v1/kinds/{kind}/records     every record of a kind as table rows (paged)
    GET /staff/v1/options/{kind}           drop-down options: readable labels, live only
    GET /staff/v1/lists                    every pick list with its labels
    GET /staff/v1/records/{id}/sections    a record's own sections (a person's links,
                                           terms, candidacies; an election's contests ...)

Every row carries the record's label, the shown value of each field with the label of the
record or list value it names, whether that value is verified (the `?`), and whether the
record is withdrawn. Nothing here is stored: counts, current holders and the like are read
when asked (rule 5). Lists are read whole for a kind and then filtered, sorted and paged in
Python, which suits the pilot's record counts; a kind with many thousand records would move
the filters into SQL first.
"""

from __future__ import annotations

import math
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date
from typing import Any
from uuid import UUID

from pap.ingest.projector import WITHDRAWN
from pap.staff import labels as lb
from pap.staff import registry as r
from pap.staff.edits import EditError, Editor, bad

MAX_PAGE_SIZE = 200
DEFAULT_PAGE_SIZE = 50
TRUE = {"true", "1", "yes"}
FALSE = {"false", "0", "no"}
# Fields that end a record's time: empty means it is current.
END_FIELDS = ("end_on", "to_on", "effective_to")


@dataclass
class Item:
    entity_id: UUID
    public_id: str
    kind: r.Kind
    state: str
    values: dict[str, Any]
    claims: dict[str, dict[str, Any]]
    withdrawn: bool = False
    merged_into: str | None = None
    label: str = ""
    extra: dict[str, Any] = field(default_factory=dict)

    @property
    def unverified(self) -> int:
        return sum(1 for k, c in self.claims.items() if k != WITHDRAWN and not c["verified"])

    @property
    def verified(self) -> int:
        return sum(1 for k, c in self.claims.items() if k != WITHDRAWN and c["verified"])

    @property
    def current(self) -> bool:
        return not any(self.values.get(key) for key in END_FIELDS if self.kind.field(key))


def flag(raw: Any, name: str) -> bool | None:
    if raw in (None, "", "all"):
        return None
    text = str(raw).strip().lower()
    if text in TRUE:
        return True
    if text in FALSE:
        return False
    raise bad(f"`{name}` is true, false or all")


def paging(params: Any) -> tuple[int, int]:
    try:
        page = int(params.get("page") or 1)
        size = int(params.get("page_size") or DEFAULT_PAGE_SIZE)
    except (TypeError, ValueError) as exc:
        raise bad("`page` and `page_size` are whole numbers") from exc
    if page < 1 or not 1 <= size <= MAX_PAGE_SIZE:
        raise bad(f"`page` starts at 1 and `page_size` is 1 to {MAX_PAGE_SIZE}")
    return page, size


class Lists:
    """Reads records of a kind as table rows, within one Editor's transaction."""

    def __init__(self, editor: Editor) -> None:
        self.editor = editor
        self.cursor = editor.ledger.cursor
        self.facts = lb.Facts(self.cursor)
        self.labels = lb.Labeler(self.cursor, self.facts)

    # ------------------------------------------------------------ reading items

    def ids_of(
        self, kind: r.Kind, where: tuple[str, str] | None = None
    ) -> list[tuple[UUID, str, str]]:
        """(entity id, public id, state) of every record of a kind, or of those whose
        identity column `where[0]` holds the record `where[1]`."""
        if where is not None and where[0] in self.facts.columns(kind.code):
            target = self.facts.entities([where[1]]).get(where[1])
            if target is None:
                return []
            self.cursor.execute(
                f"SELECT e.id, e.public_id, e.state_code FROM {kind.code} t "  # noqa: S608 - registry names
                f"JOIN entity e ON e.id = t.id WHERE t.{where[0]} = %s",
                (target[0],),
            )
        elif where is not None:
            # Kept as a claim: records that ever named it (checked again on the shown value).
            target = self.facts.entities([where[1]]).get(where[1])
            names = [where[1]] + ([target[1]] if target else [])
            self.cursor.execute(
                "SELECT DISTINCT e.id, e.public_id, e.state_code FROM claim c "
                "JOIN entity e ON e.id = c.entity_id WHERE e.entity_type_code = %s "
                "AND c.field_key = %s AND c.value #>> '{}' = ANY(%s)",
                (kind.code, where[0], names),
            )
        else:
            self.cursor.execute(
                "SELECT id, public_id, state_code FROM entity WHERE entity_type_code = %s",
                (kind.code,),
            )
        return [(UUID(str(a)), b, c) for a, b, c in self.cursor.fetchall()]

    def items(self, kind: r.Kind, where: tuple[str, str] | None = None) -> list[Item]:
        found = self.ids_of(kind, where)
        ids = [eid for eid, _pid, _state in found]
        values, claims = self.facts.values(kind, ids)
        merged = self._merged(ids) if kind.code == "person" else {}
        out = []
        for eid, pid, state in found:
            item = Item(eid, pid, kind, state, values.get(eid, {}), claims.get(eid, {}))
            item.withdrawn = item.claims.get(WITHDRAWN, {}).get("value") is True
            item.merged_into = merged.get(eid)
            out.append(item)
        if where is not None:
            target = self.facts.entities([where[1]]).get(where[1])
            wanted = {where[1], *(target[1:2] if target else ())}
            out = [i for i in out if str(i.values.get(where[0])) in wanted]
        return out

    def _merged(self, ids: list[UUID]) -> dict[UUID, str]:
        if not ids:
            return {}
        self.cursor.execute(
            "SELECT p.retired_person_id, e.public_id FROM person_redirect p "
            "JOIN entity e ON e.id = p.target_person_id "
            "WHERE p.retired_person_id = ANY(%s::uuid[])",
            ([str(i) for i in ids],),
        )
        return {UUID(str(a)): b for a, b in self.cursor.fetchall()}

    def label_items(self, items: list[Item]) -> None:
        for item in items:
            self.labels.remember(item.kind, item.public_id, item.entity_id, item.values)
        refs = {
            str(item.values[f.key])
            for item in items
            for f in item.kind.fields
            if f.type == r.REF and item.values.get(f.key) not in (None, "")
        }
        self.labels.prepare(refs)
        for item in items:
            item.label = self.labels.label(item.public_id) or item.kind.label

    # ------------------------------------------------------------ rows

    def value(self, f: r.Field, item: Item) -> dict[str, Any]:
        raw = item.values.get(f.key)
        claim = item.claims.get(f.key)
        out: dict[str, Any] = {"value": raw}
        if f.type == r.REF and raw not in (None, ""):
            out["label"] = lb.humanise(str(raw)) if raw in f.literals else self.labels.label(raw)
        elif f.type == r.CODE and raw not in (None, ""):
            out["label"] = lb.code_label(f, raw)
        if claim is not None:
            out.update(
                claim_id=claim["claim_id"],
                verified=claim["verified"],
                source=claim["source"],
                source_kind=claim["source_kind"],
                valid_from=claim["valid_from"],
            )
        else:
            out["verified"] = None  # part of the record's ID, not a claim
        return out

    def row(self, item: Item) -> dict[str, Any]:
        return {
            "id": item.public_id,
            "entity_id": str(item.entity_id),
            "kind": item.kind.code,
            "label": item.label,
            "state": item.state,
            "withdrawn": item.withdrawn,
            "merged_into": item.merged_into,
            "current": item.current,
            "values": {f.key: self.value(f, item) for f in item.kind.fields},
            "verification": {"verified": item.verified, "not_verified": item.unverified},
            **item.extra,
        }

    # ------------------------------------------------------------ the table

    def table(
        self,
        kind: r.Kind,
        params: Any,
        *,
        extras: Callable[[Lists, list[Item]], None] | None = None,
        where: tuple[str, str] | None = None,
        default_sort: str = "label",
        keep: Callable[[Item], bool] | None = None,
        counts: Callable[[list[Item]], dict[str, int]] | None = None,
    ) -> dict[str, Any]:
        """A page of rows. `counts` holds the total of every tab, so a client needs no call
        for each; people() gives its own tabs."""
        items = self.items(kind, where)
        self.label_items(items)
        if extras is not None:
            extras(self, items)  # before the filter, so a search also finds worked-out values
        items = self.narrow(kind, items, params)
        tabs = None if counts else tab_counts(items)
        items = self.tab(items, params)
        if counts is not None:
            tabs = counts(items)
        if keep is not None:
            items = [i for i in items if keep(i)]
        items = self.sort(kind, items, params.get("sort") or default_sort)
        page, size = paging(params)
        total = len(items)
        shown = items[(page - 1) * size : page * size]
        return {
            "kind": kind.code,
            "label": kind.label,
            "total": total,
            "page": page,
            "page_size": size,
            "pages": max(1, math.ceil(total / size)),
            "counts": tabs,
            "columns": columns(kind),
            "rows": [self.row(i) for i in shown],
        }

    def filter(self, kind: r.Kind, items: list[Item], params: Any) -> list[Item]:
        return self.tab(self.narrow(kind, items, params), params)

    def tab(self, items: list[Item], params: Any) -> list[Item]:
        """The filters a table offers as tabs, counted by tab_counts()."""
        withdrawn = flag(params.get("withdrawn"), "withdrawn")
        if withdrawn is not None:
            items = [i for i in items if i.withdrawn == withdrawn]
        unverified = flag(params.get("unverified"), "unverified")
        if unverified is not None:
            items = [i for i in items if (i.unverified > 0) == unverified]
        return items

    def narrow(self, kind: r.Kind, items: list[Item], params: Any) -> list[Item]:
        """Every other filter: the search, the state, the fields."""
        merged = flag(params.get("merged"), "merged")
        if merged is not None:
            items = [i for i in items if (i.merged_into is not None) == merged]
        current = flag(params.get("current"), "current")
        if current is not None:
            items = [i for i in items if i.current == current]
        if kind.code == "work" and (place := params.get("place")):
            if place != "none":
                raise bad("`place` takes only `none` here: the works without a place")
            links = [i for i in self.items(r.KINDS["work_place"]) if not i.withdrawn]
            placed = {str(i.values.get("work_id")) for i in links}
            items = [
                i
                for i in items
                if i.public_id not in placed and i.values.get("place_not_stated") is not True
            ]
        if state := params.get("state"):
            items = [i for i in items if i.state == state]
        for f in kind.fields:
            wanted = params.get(f.key)
            if wanted in (None, ""):
                continue
            if f.type == r.REF:
                target = self.facts.entities([wanted]).get(wanted)
                names = {wanted, *(target[1:2] if target else ())}
                items = [i for i in items if str(i.values.get(f.key)) in names]
            elif f.type == r.BOOL:
                want = flag(wanted, f.key)
                items = [i for i in items if bool(i.values.get(f.key)) == want]
            else:
                items = [i for i in items if str(i.values.get(f.key)) == str(wanted)]
        if q := (params.get("q") or "").strip().lower():
            items = [i for i in items if q in self._haystack(i)]
        return items

    def _haystack(self, item: Item) -> str:
        parts = [item.label, item.public_id]
        for f in item.kind.fields:
            v = item.values.get(f.key)
            if v in (None, ""):
                continue
            if f.type == r.REF:
                parts.append(self.labels.label(v) or "")
            elif f.type == r.CODE:
                parts.append(lb.code_label(f, v) or "")
            else:
                parts.append(str(v))
        for v in item.extra.values():
            if isinstance(v, str):
                parts.append(v)
            elif isinstance(v, dict) and isinstance(v.get("label"), str):
                parts.append(v["label"])
        return " ".join(parts).lower()

    def sort(self, kind: r.Kind, items: list[Item], spec: str) -> list[Item]:
        reverse = spec.startswith("-")
        key = spec.lstrip("-")
        known = {"label", "id", "unverified", "verified"}
        if not items:
            return items
        if key not in known and kind.field(key) is None and not any(key in i.extra for i in items):
            raise bad(f"cannot sort by {key!r}")

        def sort_key(i: Item) -> tuple[int, Any]:
            if key == "label":
                v: Any = i.label.lower()
            elif key == "id":
                v = i.public_id
            elif key == "unverified":
                v = i.unverified
            elif key == "verified":
                v = i.verified
            elif key in i.extra:
                v = i.extra[key]
                v = v.get("sort", 0) if isinstance(v, dict) else v
            else:
                f = kind.field(key)
                v = i.values.get(key)
                if f is not None and f.type == r.REF:
                    v = (self.labels.label(v) or "").lower() if v else None
            missing = v in (None, "")
            return (
                1 if missing else 0,
                "" if missing else (v.lower() if isinstance(v, str) else v),
            )

        present = [i for i in items if sort_key(i)[0] == 0]
        absent = [i for i in items if sort_key(i)[0] == 1]
        present.sort(key=sort_key, reverse=reverse)
        absent.sort(key=lambda i: i.label.lower())
        return present + absent

    # ------------------------------------------------------------ drop-downs

    def options(self, kind: r.Kind, params: Any) -> dict[str, Any]:
        """Live records of a kind as drop-down choices (withdrawn and merged left out)."""
        items = [i for i in self.items(kind) if not i.withdrawn and i.merged_into is None]
        self.label_items(items)
        items = self.filter(kind, items, params)
        items = fit(self, kind, items, params)
        newest_first = kind.code in {"election", "contest", "legislature_term", "manifesto"}
        if newest_first:
            items.sort(key=lambda i: (not i.current, _newest(i)), reverse=False)
        else:
            items.sort(key=lambda i: (not i.current, i.label.lower()))
        page, size = paging(params)
        total = len(items)
        shown = items[(page - 1) * size : page * size]
        return {
            "kind": kind.code,
            "total": total,
            "page": page,
            "page_size": size,
            "options": [
                {
                    "id": i.public_id,
                    "label": i.label,
                    "detail": detail(self, i),
                    "current": i.current,
                    "state": i.state,
                }
                for i in shown
            ],
        }


def tab_counts(items: list[Item]) -> dict[str, int]:
    """Records of a table by tab. A withdrawn record is not waiting for a checker."""
    live = [i for i in items if not i.withdrawn]
    waiting = sum(i.unverified > 0 for i in live)
    return {
        "all": len(items),
        "live": len(live),
        "withdrawn": len(items) - len(live),
        "unverified": waiting,
        "verified": len(live) - waiting,
    }


def _newest(item: Item) -> Any:
    for key in ("poll_on", "start_on", "issued_on", "from_on"):
        if item.values.get(key):
            return _negate(str(item.values[key]))
    return "~"


def _negate(text: str) -> str:
    """A key that sorts newest first ("2026-05-01" before "2021-05-01")."""
    return "".join(chr(0x10FFFF - ord(ch)) for ch in text)


def detail(lists: Lists, item: Item) -> str | None:
    """A second line that tells similar options apart (dates, place, party)."""
    v = item.values
    k = item.kind.code
    parts: list[Any] = []
    if k == "person":
        parts = [
            v.get("honorific"),
            v.get("name.ml"),
        ]  # type: ignore[arg-type]
    elif k == "election":
        parts = [v.get("poll_on")]
    elif k in {"office_term", "party_position", "legislature_term"}:
        parts = [_span(v.get("start_on"), v.get("end_on"))]
    elif k == "front_membership":
        parts = [_span(v.get("from_on"), v.get("to_on"))]
    elif k == "source_record":
        parts = [v.get("document_on"), v.get("official_reference"), v.get("url")]
    elif k in {"local_body", "district"}:
        parts = [v.get("lgd_code") and f"LGD {v['lgd_code']}"]
    found = [str(p) for p in parts if p not in (None, "")]
    return " · ".join(found) or None


def _span(start: Any, end: Any) -> str | None:
    if not start and not end:
        return None
    return f"{start or '?'} to {end or 'now'}"


def fit(lists: Lists, kind: r.Kind, items: list[Item], params: Any) -> list[Item]:
    """Options that fit the form's context (A33): seats for an election's type, House terms
    for a post's House, contests of an election."""
    if (election := params.get("for_election")) and kind.code in {"constituency", "ward"}:
        found = lists.facts.entities([election]).get(election)
        if found is None:
            raise bad("`for_election` is not a known election")
        ekind = r.KINDS["election"]
        values, _ = lists.facts.values(ekind, [found[0]])
        etype = str(values.get(found[0], {}).get("election_type_code") or "")
        if etype.startswith(("lb", "local")) != (kind.code == "ward"):
            return []
        seat = {"assembly": "ac", "ac": "ac", "lok_sabha": "pc", "pc": "pc"}
        want = next((s for key, s in seat.items() if key in etype), None)
        if kind.code == "ward":
            return items
        return [i for i in items if want is None or i.values.get("seat_type_code") == want]
    if (post := params.get("for_post")) and kind.code == "legislature_term":
        found = lists.facts.entities([post]).get(post)
        pkind = r.kind_of("post")
        if found is None or pkind is None:
            raise bad("`for_post` is not a known post")
        values, _ = lists.facts.values(pkind, [found[0]])
        role = str(values.get(found[0], {}).get("role_code") or "")
        house = {"mp": "lok_sabha", "mla": "assembly", "minister": "assembly",
                 "chief_minister": "assembly"}.get(role)  # fmt: skip
        if house is None:
            return [i for i in items if i.values.get("body_code") not in {"lok_sabha", "assembly"}]
        return [i for i in items if house in str(i.values.get("body_code") or "")]
    return items


def columns(kind: r.Kind) -> list[str]:
    """The fields a table shows by default: what names the record, then what is required."""
    wanted = [f.key for f in kind.fields if f.required or f.identity]
    for f in kind.fields:
        if f.key.endswith(".ml") and f.key[:-3] + ".en" in wanted and f.key not in wanted:
            wanted.insert(wanted.index(f.key[:-3] + ".en") + 1, f.key)
    for f in kind.fields:
        if len(wanted) >= 6:
            break
        if f.key not in wanted and f.type in {r.CODE, r.DATE, r.REF}:
            wanted.append(f.key)
    return wanted[:8]


# ---------------------------------------------------------------- sections


@dataclass(frozen=True)
class Section:
    kind: str
    via: str  # the field (identity column or claim) that names the parent
    label: str


def sections_for(kind: r.Kind) -> list[Section]:
    """Every kind whose records hang on this kind through a field that names it."""
    out = []
    for child in r.KINDS.values():
        for f in child.fields:
            if f.type == r.REF and kind.code in f.targets and child.code != kind.code:
                out.append(Section(child.code, f.key, f"{child.label} ({f.label})"))
    return out


def record_sections(editor: Editor, ref: str, params: Any) -> dict[str, Any]:
    """A record with every section of records that hang on it (A5, A7, A17, A18, A20,
    A22 to A25), each as table rows, plus its images."""
    record = editor.find(ref)
    lists = Lists(editor)
    wanted = {s for s in (params.get("only") or "").split(",") if s}
    item = _one(lists, record.kind, record.entity_id)
    out: dict[str, Any] = {"record": lists.row(item), "sections": []}
    for section in sections_for(record.kind):
        if wanted and section.kind not in wanted:
            continue
        child = r.KINDS[section.kind]
        items = lists.items(child, (section.via, record.public_id))
        lists.label_items(items)
        items.sort(key=lambda i: (i.withdrawn, not i.current, i.label.lower()))
        out["sections"].append(
            {
                "kind": child.code,
                "label": child.label,
                "via": section.via,
                "count": sum(1 for i in items if not i.withdrawn),
                "columns": columns(child),
                "rows": [lists.row(i) for i in items],
            }
        )
    out["images"] = images_of(editor, record.entity_id)
    if record.redirected_from:
        out["redirected_from"] = record.redirected_from
    return out


def _one(lists: Lists, kind: r.Kind, entity_id: UUID) -> Item:
    lists.cursor.execute("SELECT public_id, state_code FROM entity WHERE id = %s", (entity_id,))
    row = lists.cursor.fetchone()
    if row is None:
        raise EditError(404, "not_found", "No such record.")
    values, claims = lists.facts.values(kind, [entity_id])
    item = Item(
        entity_id, row[0], kind, row[1], values.get(entity_id, {}), claims.get(entity_id, {})
    )
    item.withdrawn = item.claims.get(WITHDRAWN, {}).get("value") is True
    if kind.code == "person":
        item.merged_into = lists._merged([entity_id]).get(entity_id)
    lists.label_items([item])
    return item


def images_of(editor: Editor, subject: UUID) -> list[dict[str, Any]]:
    """A record's images with description, credit, licence, source and state (A25, N47)."""
    cursor = editor.ledger.cursor
    cursor.execute(
        "SELECT e.id, e.public_id, i.image_role_code, i.image_key, s.hash12 "
        "FROM entity_image i JOIN entity e ON e.id = i.id "
        "LEFT JOIN source_current s ON s.entity_id = i.source_record_id "
        "WHERE i.subject_id = %s ORDER BY i.created_at DESC",
        (subject,),
    )
    rows = cursor.fetchall()
    kind = r.KINDS["entity_image"]
    facts = lb.Facts(cursor)
    ids = [UUID(str(row[0])) for row in rows]
    values, claims = facts.values(kind, ids)
    out = []
    for eid, pid, role, key, hash12 in rows:
        eid = UUID(str(eid))
        c = claims.get(eid, {})
        out.append(
            {
                "id": pid,
                "role": role,
                "role_label": lb.humanise(role) if role else None,
                "file": key,
                "source": hash12,
                "alt": {k[4:]: v for k, v in values.get(eid, {}).items() if k.startswith("alt.")},
                "credit": values.get(eid, {}).get("credit"),
                "licence": values.get(eid, {}).get("licence_code"),
                "withdrawn": c.get(WITHDRAWN, {}).get("value") is True,
                "verification": {
                    "verified": sum(1 for k, x in c.items() if k != WITHDRAWN and x["verified"]),
                    "not_verified": sum(
                        1 for k, x in c.items() if k != WITHDRAWN and not x["verified"]
                    ),
                },
            }
        )
    return out


def today() -> date:
    from django.utils import timezone

    return timezone.localdate()
