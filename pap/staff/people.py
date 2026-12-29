"""Staff person pages (admin dashboard notes A1, A4, A5, A7, A8, A9, A17; D6).

    GET /staff/v1/people          every person, published or not, withdrawn and merged
                                  included, with completeness and verification bars
    GET /staff/v1/people/{id}     one person with every stored detail and section

Completeness counts the 7 items of decision D6: name in English, name in Malayalam, title,
gender, at least one live profile link, at least one live office term or candidacy, and a
portrait. Verification counts the shown value of each field of the person and of their live
profile links, office terms, candidacies and party positions. Both are worked out when
asked, never stored (rule 5). Withdrawn records are left out of both.
"""

from __future__ import annotations

from typing import Any
from uuid import UUID

from pap.staff import labels as lb
from pap.staff import registry as r
from pap.staff.edits import EditError, Editor, bad
from pap.staff.lists import Item, Lists, flag, record_sections

ITEMS = (
    ("name.en", "Name (English)"),
    ("name.ml", "Name (Malayalam)"),
    ("honorific", "Title"),
    ("gender_code", "Gender"),
    ("profile_link", "At least one profile link"),
    ("office_or_election", "At least one office term or election stood in"),
    ("portrait", "A portrait photo"),
)
# The person's own records counted in the verification bar.
FAMILY = ("person_link", "office_term", "candidacy", "party_position")

_WITHDRAWN = (
    "SELECT DISTINCT ON (entity_id) entity_id, value FROM claim WHERE field_key = 'withdrawn' "
    "ORDER BY entity_id, valid_from DESC, chain_seq DESC"
)
_LIVE = (
    f"NOT EXISTS (SELECT 1 FROM ({_WITHDRAWN}) w "  # noqa: S608 - fixed SQL
    "WHERE w.entity_id = x.id AND w.value = 'true'::jsonb)"
)
# Live records per person (or image subject), by table and the column naming the person.
_PER_PERSON = {
    "links": ("person_link", "person_id", ""),
    "terms": ("office_term", "person_id", ""),
    "candidacies": ("candidacy", "person_id", ""),
    "portraits": ("entity_image", "subject_id", "image_role_code = 'portrait' AND "),
}


def _counts(cursor: Any, table: str, column: str, where: str) -> dict[UUID, int]:
    cursor.execute(
        f"SELECT {column}, count(*) FROM {table} x WHERE {where}{_LIVE} GROUP BY 1"  # noqa: S608 - fixed names
    )
    return {UUID(str(a)): int(b) for a, b in cursor.fetchall()}


def _family_sql() -> str:
    parts = ["SELECT id AS person_id, id AS eid FROM person"] + [
        f"SELECT person_id, id AS eid FROM {table}"  # noqa: S608 - fixed table names
        for table in FAMILY
    ]
    return " UNION ALL ".join(parts)


def facts(editor: Editor, person_ids: list[UUID] | None = None) -> dict[UUID, dict[str, Any]]:
    """Per person: live link, term, candidacy and portrait counts, published, verification."""
    cursor = editor.ledger.cursor
    counted = {name: _counts(cursor, *spec) for name, spec in _PER_PERSON.items()}
    links, terms, stood, portraits = (
        counted["links"], counted["terms"], counted["candidacies"], counted["portraits"],
    )  # fmt: skip
    cursor.execute("SELECT entity_id, photo_file IS NOT NULL FROM person_current")
    published = {UUID(str(a)): bool(b) for a, b in cursor.fetchall()}
    cursor.execute(
        # Each part is worked out once and joined. Asking claim_event again for every value took
        # about 3 seconds on 1,000 people (issue #104).
        f"WITH fam AS MATERIALIZED ({_family_sql()}), "  # noqa: S608 - fixed SQL
        "latest AS MATERIALIZED (SELECT DISTINCT ON (c.entity_id, c.field_key) "
        "c.entity_id, c.field_key, c.id, c.value FROM claim c "
        "WHERE c.entity_id IN (SELECT eid FROM fam) "
        "ORDER BY c.entity_id, c.field_key, c.valid_from DESC, c.chain_seq DESC), "
        "checked AS MATERIALIZED (SELECT DISTINCT claim_id FROM claim_event "
        "WHERE event_type_code = 'verified') "
        "SELECT f.person_id, count(k.claim_id), count(*) - count(k.claim_id) "
        "FROM latest t JOIN fam f ON f.eid = t.entity_id "
        "LEFT JOIN checked k ON k.claim_id = t.id WHERE t.field_key <> 'withdrawn' "
        "AND NOT EXISTS (SELECT 1 FROM latest w WHERE w.entity_id = t.entity_id "
        "AND w.field_key = 'withdrawn' AND w.value = 'true'::jsonb) GROUP BY f.person_id"
    )
    verification = {UUID(str(a)): (int(b), int(c)) for a, b, c in cursor.fetchall()}
    out: dict[UUID, dict[str, Any]] = {}
    wanted = person_ids if person_ids is not None else list(published) + list(verification)
    for pid in set(wanted):
        done, waiting = verification.get(pid, (0, 0))
        out[pid] = {
            "links": links.get(pid, 0),
            "terms": terms.get(pid, 0),
            "candidacies": stood.get(pid, 0),
            "portrait": portraits.get(pid, 0) > 0 or published.get(pid, False),
            "published": pid in published,
            "verified": done,
            "not_verified": waiting,
        }
    return out


def completeness(item: Item, f: dict[str, Any]) -> dict[str, Any]:
    have = {
        "name.en": item.values.get("name.en") not in (None, ""),
        "name.ml": item.values.get("name.ml") not in (None, ""),
        "honorific": item.values.get("honorific") not in (None, ""),
        "gender_code": item.values.get("gender_code") not in (None, ""),
        "profile_link": f.get("links", 0) > 0,
        "office_or_election": f.get("terms", 0) + f.get("candidacies", 0) > 0,
        "portrait": bool(f.get("portrait")),
    }
    missing = [{"item": key, "label": label} for key, label in ITEMS if not have[key]]
    filled = len(ITEMS) - len(missing)
    return {"filled": filled, "counted": len(ITEMS), "missing": missing, "sort": filled}


def _decorate(people_facts: dict[UUID, dict[str, Any]]) -> Any:
    def extras(lists: Lists, items: list[Item]) -> None:
        for item in items:
            f = people_facts.get(item.entity_id, {})
            item.extra["published"] = bool(f.get("published"))
            item.extra["completeness"] = completeness(item, f)
            item.extra["family_verification"] = {
                "verified": f.get("verified", 0),
                "not_verified": f.get("not_verified", 0),
                "sort": f.get("not_verified", 0),
            }
            item.extra["counts"] = {
                "profile_links": f.get("links", 0),
                "office_terms": f.get("terms", 0),
                "candidacies": f.get("candidacies", 0),
            }
            item.extra["malayalam_name_missing"] = item.values.get("name.ml") in (None, "")

    return extras


def people(editor: Editor, params: Any) -> dict[str, Any]:
    """The Person page table (A1): every person, with the filters of A4, A8 and A9."""
    kind = r.KINDS["person"]
    lists = Lists(editor)
    people_facts = facts(editor)
    published = flag(params.get("published"), "published")
    complete = flag(params.get("complete"), "complete")
    family_unverified = flag(params.get("needs_checking"), "needs_checking")
    missing = params.get("missing")
    if missing not in (None, "", "name_ml"):
        raise bad("`missing` is name_ml")

    def keep(item: Item) -> bool:
        f = people_facts.get(item.entity_id, {})
        if published is not None and bool(f.get("published")) != published:
            return False
        if missing == "name_ml" and item.values.get("name.ml") not in (None, ""):
            return False
        if complete is not None:
            full = completeness(item, f)["filled"] == len(ITEMS)
            if full != complete:
                return False
        return family_unverified is None or (f.get("not_verified", 0) > 0) == family_unverified

    def counts(items: list[Item]) -> dict[str, int]:
        """The total of each tab of the page, under the other filters in use."""
        of = [(i, people_facts.get(i.entity_id, {})) for i in items]
        return {
            "all": len(of),
            "incomplete": sum(completeness(i, f)["filled"] < len(ITEMS) for i, f in of),
            "name_ml_missing": sum(i.values.get("name.ml") in (None, "") for i, _ in of),
            "unpublished": sum(not f.get("published") for _, f in of),
            "needs_checking": sum(f.get("not_verified", 0) > 0 for _, f in of),
        }

    return lists.table(kind, params, extras=_decorate(people_facts), keep=keep, counts=counts)


def person(editor: Editor, ref: str, params: Any) -> dict[str, Any]:
    """One person with every stored detail (A1, A5, A7, A9, A17)."""
    record = editor.find(ref)
    if record.kind.code != "person":
        raise EditError(404, "not_found", "This record is not a person.")
    out = record_sections(editor, record.public_id, params)
    lists = Lists(editor)
    f = facts(editor, [record.entity_id]).get(record.entity_id, {})
    item = Item(
        record.entity_id,
        record.public_id,
        record.kind,
        record.state,
        {k: v["value"] for k, v in out["record"]["values"].items()},
        {},
    )
    out["published"] = bool(f.get("published"))
    out["completeness"] = completeness(item, f)
    out["verification"] = {
        "verified": f.get("verified", 0),
        "not_verified": f.get("not_verified", 0),
        "waiting": waiting(out),
    }
    out["affidavits"] = _affidavits(lists, out)
    out["external_ids"] = _external_ids(editor, record.entity_id)
    out["merges"] = _merges(editor, record.entity_id)
    if record.redirected_from:
        out["redirected_from"] = record.redirected_from
    return out


def waiting(found: dict[str, Any]) -> list[dict[str, Any]]:
    """Every value of the person and their live records still showing `?` (A9)."""
    rows = [found["record"]] + [
        row
        for section in found["sections"]
        if section["kind"] in FAMILY
        for row in section["rows"]
        if not row["withdrawn"]
    ]
    out = []
    for row in rows:
        kind = r.KINDS[row["kind"]]
        for key, value in row["values"].items():
            if value.get("verified") is False:
                f = kind.field(key)
                out.append(
                    {
                        "record": row["id"],
                        "record_label": row["label"],
                        "kind": row["kind"],
                        "field": key,
                        "field_label": f.label if f else key,
                        "claim_id": value["claim_id"],
                        "value": value["value"],
                        "value_label": value.get("label"),
                    }
                )
    return out


def _affidavits(lists: Lists, found: dict[str, Any]) -> list[dict[str, Any]]:
    """The affidavits filed with the person's candidacies (they hang on the candidacy)."""
    kind = r.KINDS["affidavit"]
    out: list[dict[str, Any]] = []
    for section in found["sections"]:
        if section["kind"] != "candidacy":
            continue
        for row in section["rows"]:
            items = lists.items(kind, ("candidacy_id", row["id"]))
            lists.label_items(items)
            out.extend(lists.row(i) for i in items)
    return out


def _external_ids(editor: Editor, entity_id: UUID) -> list[dict[str, Any]]:
    cursor = editor.ledger.cursor
    cursor.execute(
        "SELECT x.id, x.system_code, x.scope_key, x.external_key, x.retired_reason IS NOT NULL "
        "FROM external_id x WHERE x.entity_id = %s ORDER BY x.system_code, x.external_key",
        (entity_id,),
    )
    return [
        {
            "id": str(i),
            "system": system,
            "system_label": lb.humanise(system),
            "scope": scope,
            "key": key,
            "retired": bool(retired),
        }
        for i, system, scope, key, retired in cursor.fetchall()
    ]


def _merges(editor: Editor, entity_id: UUID) -> dict[str, Any]:
    """Who this person was merged into, and who was merged into them."""
    cursor = editor.ledger.cursor
    labels = lb.Labeler(cursor)
    cursor.execute(
        "SELECT e.public_id FROM person_redirect p JOIN entity e ON e.id = p.target_person_id "
        "WHERE p.retired_person_id = %s",
        (entity_id,),
    )
    into = cursor.fetchone()
    cursor.execute(
        "SELECT e.public_id FROM person_redirect p JOIN entity e ON e.id = p.retired_person_id "
        "WHERE p.target_person_id = %s ORDER BY e.public_id",
        (entity_id,),
    )
    merged_from = [row[0] for row in cursor.fetchall()]
    labels.prepare([*merged_from, *(into or ())])
    return {
        "merged_into": {"id": into[0], "label": labels.label(into[0])} if into else None,
        "merged_from": [{"id": pid, "label": labels.label(pid)} for pid in merged_from],
    }
