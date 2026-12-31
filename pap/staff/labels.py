"""Readable names for staff screens: list values and records, never bare codes or IDs.

Staff choose from what they can read (admin dashboard notes, D26): every response that
names another record carries its label next to its ID, and every list value its label.

- `code_label(field, code)` and `list_options(name)`: a list value's label, from the
  collection template's pick lists (the same lists the checks use).
- `Labeler`: the label of any record (a person's name, "MP · Ernakulam (PC 12)", "Ward 12
  Edappally, Kochi Corporation"), read from the record's shown values and, for records
  named by what they link, from the labels of those records. Loaded in batches.
"""

from __future__ import annotations

import json
import re
from collections.abc import Callable, Iterable
from functools import cache
from typing import Any
from uuid import UUID

from pap.staff import registry as r

# Codes shown in capitals (seat types, bodies, abbreviations).
_UPPER = {
    "mp", "mla", "ac", "pc", "gp", "bp", "dp", "mty", "mcorp", "eci", "sec", "nota", "evm",
    "lgd", "fy", "rti", "sc", "st", "obc", "pdf", "url", "ls", "kiifb", "mplads", "ads", "sdf",
}  # fmt: skip
_UUID = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}")
_IDENT = re.compile(r"[a-z_][a-z0-9_]*")
MAX_DEPTH = 3


def humanise(code: str) -> str:
    """`term_end` -> "Term end", `mp` -> "MP"."""
    words = str(code).replace("_", " ").split()
    if not words:
        return str(code)
    out = [w.upper() if w in _UPPER else w for w in words]
    if out[0] == words[0]:
        out[0] = out[0][:1].upper() + out[0][1:]
    return " ".join(out)


@cache
def _lists() -> dict[str, dict[str, str]]:
    """Each pick list as code -> label (the first spelling the template gives a code)."""
    from pap.ingest.collection.spec import load_spec

    out: dict[str, dict[str, str]] = {}
    for name, spellings in load_spec().lists.items():
        labels: dict[str, str] = {}
        for spelling, code in spellings.items():
            if code in labels:
                continue
            if any(ch.isupper() for ch in str(code)) or " " in str(code):
                labels[code] = str(code)  # the code is already a name (states)
            elif spelling.replace(" ", "_") == code or spelling == code:
                labels[code] = humanise(code)
            else:
                labels[code] = humanise(spelling.replace(" ", "_"))
        out[name] = labels
    return out


def list_name_of(field: r.Field) -> str | None:
    """The pick list behind a CODE field (its own, or the one its key names)."""
    if field.list_name:
        return field.list_name
    if field.key.endswith("_code") and field.key[:-5] in _lists():
        return field.key[:-5]
    if field.key == "body_code":
        return "legislature_body"
    return field.key if field.key in _lists() else None


def code_label(field: r.Field, code: Any) -> str | None:
    if code in (None, ""):
        return None
    name = list_name_of(field)
    if name and str(code) in _lists().get(name, {}):
        return _lists()[name][str(code)]
    return humanise(str(code))


def rupees(paise: int) -> str:
    """12000000050 -> "₹12,00,00,000.50" (lakh and crore grouping)."""
    whole, rest = divmod(paise, 100)
    digits = str(whole)
    head, tail = digits[:-3], digits[-3:]
    groups = [head[max(0, i - 2) : i] for i in range(len(head), 0, -2)][::-1]
    return f"₹{','.join([*groups, tail])}" + (f".{rest:02d}" if rest else "")


def heading(field: r.Field) -> str:
    """The field's name beside a readable value: "Amount (paise)" is shown in rupees."""
    return re.sub(r"\s*\((in )?paise\)", "", field.label)


def readable(field: r.Field | None, value: Any, name_of: Callable[[Any], str | None]) -> str | None:
    """How a value reads in a before-and-after line, when that differs from the value itself.
    `name_of` names a linked record."""
    if field is None or value is None:
        return None
    if field.type == r.REF:
        return name_of(value)
    if field.type == r.CODE:
        return code_label(field, value)
    if field.type == r.BOOL:
        return "Yes" if value else "No"
    if field.type == r.PAISE and isinstance(value, int) and value >= 0:
        return rupees(value)
    return None


def list_options(name: str) -> list[dict[str, str]]:
    return [{"code": c, "label": label} for c, label in _lists().get(name, {}).items()]


def field_options(field: r.Field) -> list[dict[str, str]]:
    """Every choice of a CODE field with its label, in the template's order."""
    name = list_name_of(field)
    options = list_options(name) if name else []
    seen = {o["code"] for o in options}
    for code in sorted(field.allowed() - seen):
        options.append({"code": code, "label": code_label(field, code) or code})
    return options


def all_lists() -> dict[str, list[dict[str, str]]]:
    return {name: list_options(name) for name in _lists()}


# ---------------------------------------------------------------- records


def _json(value: Any) -> Any:
    return json.loads(value) if isinstance(value, str) else value


def _short(text: Any, limit: int = 90) -> str:
    flat = " ".join(str(text).split())
    return flat if len(flat) <= limit else flat[: limit - 1].rstrip() + "…"


class Facts:
    """Shown values of records, read in batches: identity columns, then claims over them."""

    def __init__(self, cursor: Any) -> None:
        self.cursor = cursor
        self._columns: dict[str, set[str]] = {}

    def columns(self, table: str) -> set[str]:
        if table not in self._columns:
            self.cursor.execute(
                "SELECT column_name FROM information_schema.columns "
                "WHERE table_schema = current_schema() AND table_name = %s",
                (table,),
            )
            self._columns[table] = {row[0] for row in self.cursor.fetchall()}
        return self._columns[table]

    def entities(self, refs: Iterable[str]) -> dict[str, tuple[UUID, str, str, str]]:
        """ref (public ID or entity UUID) -> (entity id, public id, type, state)."""
        refs = [str(x) for x in refs if x]
        uuids = [x for x in refs if _UUID.fullmatch(x)]
        names = [x for x in refs if not _UUID.fullmatch(x)]
        out: dict[str, tuple[UUID, str, str, str]] = {}
        if not refs:
            return out
        self.cursor.execute(
            "SELECT id, public_id, entity_type_code, state_code FROM entity "
            "WHERE id = ANY(%s::uuid[]) OR public_id = ANY(%s)",
            (uuids, names),
        )
        for eid, pid, kind, state in self.cursor.fetchall():
            row = (UUID(str(eid)), pid, kind, state)
            out[str(eid)] = row
            out[pid] = row
        return out

    def identity(self, kind: r.Kind, ids: list[UUID]) -> dict[UUID, dict[str, Any]]:
        """The kind's identity-table columns that are also its field keys (refs as UUIDs)."""
        if not _IDENT.fullmatch(kind.code) or not ids:
            return {}
        wanted = [f.key for f in kind.fields if f.key in self.columns(kind.code)]
        if not wanted:
            return {}
        cols = ", ".join(wanted)
        self.cursor.execute(
            f"SELECT id, {cols} FROM {kind.code} WHERE id = ANY(%s::uuid[])",  # noqa: S608 - names from the registry and the catalogue
            ([str(i) for i in ids],),
        )
        out: dict[UUID, dict[str, Any]] = {}
        for row in self.cursor.fetchall():
            out[UUID(str(row[0]))] = {
                key: (str(v) if isinstance(v, UUID) else v)
                for key, v in zip(wanted, row[1:], strict=True)
                if v is not None
            }
        return out

    def claims(self, ids: list[UUID]) -> dict[UUID, dict[str, dict[str, Any]]]:
        """The shown claim of every field of each record, with its verified mark."""
        if not ids:
            return {}
        self.cursor.execute(
            "SELECT DISTINCT ON (c.entity_id, c.field_key) c.entity_id, c.field_key, c.value, "
            "c.id, c.valid_from, s.hash12, c.source_kind_code, c.publishable, "
            "EXISTS (SELECT 1 FROM claim_event v WHERE v.claim_id = c.id "
            "AND v.event_type_code = 'verified') "
            "FROM claim c LEFT JOIN source_current s ON s.entity_id = c.source_record_id "
            "WHERE c.entity_id = ANY(%s::uuid[]) "
            "ORDER BY c.entity_id, c.field_key, c.valid_from DESC, c.chain_seq DESC",
            ([str(i) for i in ids],),
        )
        out: dict[UUID, dict[str, dict[str, Any]]] = {}
        for (
            eid,
            key,
            value,
            cid,
            vf,
            hash12,
            skind,
            publishable,
            verified,
        ) in self.cursor.fetchall():
            out.setdefault(UUID(str(eid)), {})[key] = {
                "value": _json(value),
                "claim_id": str(cid),
                "valid_from": vf.isoformat(),
                "source": hash12,
                "source_kind": skind,
                "publishable": bool(publishable),
                "verified": bool(verified),
            }
        return out

    def label_claims(self, ids: list[UUID]) -> dict[UUID, dict[str, dict[str, Any]]]:
        """The shown claims a label is made from, without their sources and verified marks.

        A table names every record its rows link to. Reading all their claims for that took
        most of the time of the office term list (issue #104)."""
        if not ids:
            return {}
        self.cursor.execute(
            "SELECT DISTINCT ON (entity_id, field_key) entity_id, field_key, value FROM claim "
            "WHERE entity_id = ANY(%s::uuid[]) AND field_key = ANY(%s) "
            "ORDER BY entity_id, field_key, valid_from DESC, chain_seq DESC",
            ([str(i) for i in ids], sorted(LABEL_FIELDS)),
        )
        out: dict[UUID, dict[str, dict[str, Any]]] = {}
        for eid, key, value in self.cursor.fetchall():
            out.setdefault(UUID(str(eid)), {})[key] = {"value": _json(value)}
        return out

    def projected(self, kind: r.Kind, ids: list[UUID]) -> dict[UUID, dict[str, Any]]:
        """Field values kept only in the kind's public row (an office term's House term)."""
        table = kind.projection
        if not table or not _IDENT.fullmatch(table) or not ids:
            return {}
        cols = self.columns(table)
        pairs = [(f.key, ALIASES.get((kind.code, f.key), f.key)) for f in kind.fields]
        wanted = [(key, col) for key, col in pairs if col in cols and "." not in key]
        if not wanted or "entity_id" not in cols:
            return {}
        names = ", ".join(col for _key, col in wanted)
        self.cursor.execute(
            f"SELECT entity_id, {names} FROM {table} WHERE entity_id = ANY(%s::uuid[])",  # noqa: S608 - names from the registry and the catalogue
            ([str(i) for i in ids],),
        )
        out: dict[UUID, dict[str, Any]] = {}
        for row in self.cursor.fetchall():
            out[UUID(str(row[0]))] = {
                key: (str(v) if isinstance(v, UUID) else v)
                for (key, _col), v in zip(wanted, row[1:], strict=True)
                if v is not None
            }
        return out

    def values(
        self, kind: r.Kind, ids: list[UUID], *, for_labels: bool = False
    ) -> tuple[dict[UUID, dict[str, Any]], dict[UUID, dict[str, dict[str, Any]]]]:
        """(values per record: identity columns, then the public row for what neither holds,
        overlaid with shown claims; refs as public IDs; the claims themselves).

        `for_labels` reads only the claims a label is made from (LABEL_FIELDS)."""
        rows = self.identity(kind, ids)
        for eid, extra in self.projected(kind, ids).items():
            row = rows.setdefault(eid, {})
            for key, v in extra.items():
                row.setdefault(key, v)
        claims = self.label_claims(ids) if for_labels else self.claims(ids)
        ref_uuids = {
            v
            for row in rows.values()
            for key, v in row.items()
            if (f := kind.field(key)) is not None and f.type == r.REF
        }
        public = {k: v[1] for k, v in self.entities(ref_uuids).items()}
        out: dict[UUID, dict[str, Any]] = {}
        for eid in ids:
            merged = {}
            for key, v in rows.get(eid, {}).items():
                f = kind.field(key)
                merged[key] = public.get(v, v) if f is not None and f.type == r.REF else v
            for key, c in claims.get(eid, {}).items():
                if c["value"] is not None or key not in merged:
                    merged[key] = c["value"]
            out[eid] = merged
        return out, claims


# A field kept under another column name in the kind's public row.
ALIASES = {("source_record", "url"): "original_url"}

# Label rules: (values, label of a linked record, label of a code) -> text or None.
Rule = Callable[[dict[str, Any], Callable[[Any], str | None], Callable[[str], str | None]], Any]


def _first(*parts: Any) -> str | None:
    for part in parts:
        if part not in (None, ""):
            return str(part)
    return None


def _join(sep: str, *parts: Any) -> str | None:
    found = [str(p) for p in parts if p not in (None, "")]
    return sep.join(found) if found else None


def _seat(v: dict[str, Any], ref: Any, code: Any) -> str | None:
    number = v.get("eci_number")
    kind = str(v.get("seat_type_code") or "").upper()
    tag = f" ({kind} {number})" if number is not None and kind else ""
    return _first(v.get("name.en")) and f"{v['name.en']}{tag}"


def _ward(v: dict[str, Any], ref: Any, code: Any) -> str | None:
    name = v.get("name.en")
    head = f"Ward {v['ward_number']}" if v.get("ward_number") is not None else "Ward"
    return _join(", ", _join(" ", head, name), ref(v.get("local_body_id")))


def _named(v: dict[str, Any], ref: Any, code: Any) -> str | None:
    short, name = v.get("short_name.en"), v.get("name.en")
    if short and name and short != name:
        return f"{name} ({short})"
    return _first(name, short)


RULES: dict[str, Rule] = {
    "person": lambda v, ref, code: _first(v.get("name.en"), v.get("name.ml")),
    "person_link": lambda v, ref, code: _join(": ", code("link_kind_code"), v.get("url")),
    "office_term": lambda v, ref, code: _join(
        " · ", ref(v.get("person_id")), ref(v.get("post_id"))
    ),
    "election": lambda v, ref, code: _first(v.get("name.en"), v.get("name.ml")),
    "contest": lambda v, ref, code: _join(" · ", ref(v.get("election_id")), ref(v.get("seat_id"))),
    "candidacy": lambda v, ref, code: _join(
        " · ", _first(ref(v.get("person_id")), v.get("name_on_ballot")), ref(v.get("contest_id"))
    ),
    "legislature_term": lambda v, ref, code: _first(
        v.get("name.en"),
        _join(" ", ref(v.get("body_place_id")) or code("body_code"), v.get("term_key")),
    ),
    "party": _named,
    "front": _named,
    "front_membership": lambda v, ref, code: _join(
        " in ", ref(v.get("party_id")), ref(v.get("front_id"))
    ),
    "party_position": lambda v, ref, code: _join(
        " · ",
        ref(v.get("person_id")),
        _first(ref(v.get("party_role_id")), _join(", ", v.get("role.en"), ref(v.get("party_id")))),
    ),
    "party_role": lambda v, ref, code: _join(
        " · ", ref(v.get("party_id")), _first(v.get("name.en"), v.get("name.ml"))
    ),
    "constituency": _seat,
    "local_body": lambda v, ref, code: _first(v.get("name.en"), v.get("name.ml")),
    "ward": _ward,
    "district": lambda v, ref, code: _first(v.get("name.en"), v.get("name.ml")),
    "state": lambda v, ref, code: _first(v.get("name.en"), v.get("name.ml")),
    "post": lambda v, ref, code: _join(
        " · ",
        humanise(str(v["post_key"]).replace("-", "_")) if v.get("post_key") else code("role_code"),
        ref(v.get("place_id")),
    ),
    "manifesto": lambda v, ref, code: _first(
        v.get("title.en"),
        _join(" · ", ref(v.get("issuer_id")), ref(v.get("election_id"))),
    ),
    "promise": lambda v, ref, code: _join(
        ". ",
        v.get("sequence_no"),
        _short(_first(v.get("promise_text.en"), v.get("promise_text.ml")) or ""),
    ),
    "promise_place": lambda v, ref, code: ref(v.get("place_id")),
    "evidence_link": lambda v, ref, code: _join(" · ", code("event_type_code"), v.get("event_on")),
    "government_claim": lambda v, ref, code: _join(
        " · ", _short(v.get("statement.en") or "", 60) or None, v.get("issued_on")
    ),
    "work": lambda v, ref, code: _first(v.get("title.en"), v.get("title.ml")),
    "money_event": lambda v, ref, code: _join(
        " · ", code("event_type_code"), v.get("event_on"), v.get("order_reference")
    ),
    "work_place": lambda v, ref, code: ref(v.get("place_id")),
    "field_observation": lambda v, ref, code: _join(
        " · ",
        code("visit_kind_code"),
        ref(v.get("work_id")) or ref(v.get("ward_id")),
        v.get("observed_on"),
    ),
    "affidavit": lambda v, ref, code: _join(" · ", "Affidavit", ref(v.get("candidacy_id"))),
    "affidavit_education": lambda v, ref, code: _join(
        ", ", v.get("qualification.en"), v.get("institution.en"), v.get("year")
    ),
    "affidavit_asset": lambda v, ref, code: _join(
        " · ",
        code("asset_type_code") or code("asset_kind_code"),
        code("owner_code"),
        _short(v.get("description.en") or "", 50) or None,
    ),
    "affidavit_liability": lambda v, ref, code: _join(
        " · ",
        code("liability_type_code"),
        code("owner_code"),
        _short(v.get("description.en") or "", 50) or None,
    ),
    "affidavit_case": lambda v, ref, code: _join(" ", "Case", v.get("case_number")),
    "fund_scheme": _named,
    "fund_position": lambda v, ref, code: _join(
        " · ",
        ref(v.get("scheme_id")),
        ref(v.get("recipient_id")),
        f"FY {v['financial_year_start']}" if v.get("financial_year_start") else None,
    ),
    "loan": lambda v, ref, code: _join(
        " · ", v.get("lender_name.en"), ref(v.get("borrower_local_body_id"))
    ),
    "source_record": lambda v, ref, code: _join(
        " · ", _first(v.get("title.en"), v.get("url")), v.get("issuer_name.en")
    ),
    "entity_image": lambda v, ref, code: _first(v.get("alt.en"), "Image"),
    "boundary": lambda v, ref, code: _join(" ", "Boundary", v.get("version_on")),
    "council_meeting": lambda v, ref, code: _join(
        " · ",
        ref(v.get("local_body_id")),
        v.get("met_on"),
        f"sitting {v['sitting_number']}" if v.get("sitting_number") else None,
    ),
    "council_decision": lambda v, ref, code: _join(
        " · ",
        f"Item {v['item_number']}" if v.get("item_number") else None,
        _short(v.get("subject.en") or "", 60) or None,
    ),
    "organisation": _named,
    "local_body_district": lambda v, ref, code: _join(
        " in ", ref(v.get("local_body_id")), ref(v.get("district_id"))
    ),
    "place_overlap": lambda v, ref, code: _join(
        " in ", ref(v.get("place_id")), ref(v.get("assembly_seat_id"))
    ),
    "pin_code_ward": lambda v, ref, code: _join(" · ", v.get("pin_code"), ref(v.get("ward_id"))),
}


class Labeler:
    """Labels of records by public ID or entity UUID, loaded in batches and cached."""

    def __init__(self, cursor: Any, facts: Facts | None = None) -> None:
        self.facts = facts or Facts(cursor)
        self.cursor = cursor
        self._labels: dict[str, str] = {}
        self._values: dict[str, tuple[str, dict[str, Any]]] = {}  # public id -> (kind, values)
        self._alias: dict[str, str] = {}  # uuid -> public id

    def remember(
        self, kind: r.Kind, public_id: str, entity_id: UUID, values: dict[str, Any]
    ) -> None:
        """Values already read (a list page), so their labels need no second read."""
        self._values[public_id] = (kind.code, values)
        self._alias[str(entity_id)] = public_id

    def _load(self, refs: set[str], depth: int) -> None:
        missing = {x for x in refs if x not in self._values and x not in self._alias}
        if not missing or depth > MAX_DEPTH:
            return
        found = self.facts.entities(missing)
        by_kind: dict[str, list[tuple[UUID, str]]] = {}
        for ref in missing:
            row = found.get(ref)
            if row is None:
                continue
            eid, pid, type_code, _state = row
            self._alias[str(eid)] = pid
            by_kind.setdefault(type_code, []).append((eid, pid))
        linked: set[str] = set()
        for kind_code, items in by_kind.items():
            kind = r.kind_of(kind_code)
            if kind is None:
                for _eid, pid in items:
                    self._values.setdefault(pid, (kind_code, {}))
                continue
            values, _claims = self.facts.values(kind, list({e for e, _ in items}), for_labels=True)
            for eid, pid in items:
                v = values.get(eid, {})
                self._values[pid] = (kind_code, v)
                for f in kind.fields:
                    if f.type == r.REF and v.get(f.key) not in (None, "") and f.key in RULE_REFS:
                        linked.add(str(v[f.key]))
        if linked:
            self._load(linked, depth + 1)

    def prepare(self, refs: Iterable[Any]) -> None:
        self._load({str(x) for x in refs if x not in (None, "")}, 0)

    def label(self, ref: Any, depth: int = 0) -> str | None:
        if ref in (None, ""):
            return None
        ref = str(ref)
        pid = self._alias.get(ref, ref)
        if pid in self._labels:
            return self._labels[pid]
        if pid not in self._values:
            self.prepare([pid])
            pid = self._alias.get(ref, ref)
        found = self._values.get(pid)
        if found is None:
            return None
        kind_code, values = found
        kind = r.kind_of(kind_code)
        text = None
        if depth <= MAX_DEPTH:
            text = self._render(kind_code, kind, values, depth)
        if not text:
            text = _place_name(self.cursor, pid) if kind is None else None
        text = text or (kind.label if kind else humanise(kind_code))
        self._labels[pid] = text
        return text

    def _render(
        self, kind_code: str, kind: r.Kind | None, values: dict[str, Any], depth: int
    ) -> str | None:
        rule = RULES.get(kind_code)
        if rule is None or kind is None:
            return None

        def code(key: str) -> str | None:
            f = kind.field(key)
            return code_label(f, values.get(key)) if f is not None else None

        try:
            text = rule(values, lambda x: self.label(x, depth + 1), code)
        except (KeyError, TypeError, ValueError):
            return None
        return str(text) if text not in (None, "") else None


# Fields that label rules read through another record.
RULE_REFS = {
    "person_id", "post_id", "place_id", "election_id", "seat_id", "contest_id", "body_place_id",
    "party_id", "front_id", "local_body_id", "issuer_id", "work_id", "ward_id", "candidacy_id",
    "scheme_id", "recipient_id", "borrower_local_body_id", "district_id", "assembly_seat_id",
    "party_role_id",
}  # fmt: skip

# Every field RULES reads. A rule that reads another field must add it here, or the label
# loses that part (tests/test_lists.py compares the two).
LABEL_FIELDS = RULE_REFS | {
    "name.en", "name.ml", "short_name.en", "title.en", "title.ml", "alt.en", "url", "eci_number",
    "seat_type_code", "ward_number", "link_kind_code", "name_on_ballot", "body_code", "term_key",
    "role.en", "role_code", "post_key", "sequence_no", "promise_text.en", "promise_text.ml",
    "event_type_code", "event_on", "statement.en", "issued_on", "order_reference",
    "visit_kind_code", "observed_on", "qualification.en", "institution.en", "year",
    "asset_type_code", "asset_kind_code", "owner_code", "description.en", "liability_type_code",
    "case_number", "financial_year_start", "lender_name.en", "issuer_name.en", "version_on",
    "met_on", "sitting_number", "item_number", "subject.en", "pin_code",
}  # fmt: skip


STATE_NAMES = {
    "an": "Andaman and Nicobar Islands", "ap": "Andhra Pradesh", "ar": "Arunachal Pradesh",
    "as": "Assam", "br": "Bihar", "ch": "Chandigarh", "ct": "Chhattisgarh", "cg": "Chhattisgarh",
    "dh": "Dadra and Nagar Haveli and Daman and Diu", "dl": "Delhi", "ga": "Goa",
    "gj": "Gujarat", "hp": "Himachal Pradesh", "hr": "Haryana", "jh": "Jharkhand",
    "jk": "Jammu and Kashmir", "ka": "Karnataka", "kl": "Keralam", "la": "Ladakh",
    "ld": "Lakshadweep", "mh": "Maharashtra", "ml": "Meghalaya", "mn": "Manipur",
    "mp": "Madhya Pradesh", "mz": "Mizoram", "nl": "Nagaland", "or": "Odisha", "od": "Odisha",
    "pb": "Punjab", "py": "Puducherry", "rj": "Rajasthan", "sk": "Sikkim", "tg": "Telangana",
    "ts": "Telangana", "tn": "Tamil Nadu", "tr": "Tripura", "up": "Uttar Pradesh",
    "ut": "Uttarakhand", "uk": "Uttarakhand", "wb": "West Bengal", "in": "India",
}  # fmt: skip


def _place_name(cursor: Any, public_id: str) -> str | None:
    """A record outside the editable kinds (a state): its name on the public place pages."""
    cursor.execute(
        "SELECT name ->> 'en' FROM place_current WHERE public_id = %s LIMIT 1", (public_id,)
    )
    row = cursor.fetchone()
    if row and row[0]:
        return str(row[0])
    if public_id.rsplit("/", 1)[-1].startswith("state:"):
        code = public_id.rsplit(":", 1)[-1]
        return STATE_NAMES.get(code, code.upper())
    return None
