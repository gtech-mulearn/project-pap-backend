"""What a sheet would change, record by record: the preview an admin approves.

`build` runs inside the upload's transaction, after the rows are written and before anything
is kept or undone. The ledger's journal says exactly what each row wrote, so the preview is
what the import does, not a second guess at it. Each row of the sheet is one of:

    new        its record is not on the platform yet
    updated    its record exists, and a value, link or check mark changes
    unchanged  everything in it is already saved
    rejected   it cannot be saved; `problems` says why

`missing` lists what the platform holds and the sheet does not name. It is only reported:
an import never deletes anything.
"""

from __future__ import annotations

import hashlib
import json
import re
from collections import Counter, defaultdict
from datetime import date, datetime
from typing import Any

from pap.ingest.collection.constants import NOT_STORED_TABS, VERIFY_COLUMNS
from pap.ingest.collection.importer import CollectionImporter
from pap.ingest.collection.reader import Row
from pap.ingest.collection.upload import Upload
from pap.ingest.ledger import IS_SHOWN
from pap.shared.constants import INDEPENDENT
from pap.staff import registry as r
from pap.staff.explain import explain
from pap.staff.labels import Labeler, heading, humanise, readable

NEW, UPDATED, UNCHANGED, REJECTED = "new", "updated", "unchanged", "rejected"
_UUID = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}")
Entry = tuple[str, str, Any]
# What each tab of the template lists, for `missing`: an emptied tab must still be told. Tabs
# of small lines under another record (assets, evidence links ...) are told only when used.
TAB_KINDS = {
    "Parties": "party",
    "Alliances": "front",
    "Fund schemes": "fund_scheme",
    "Seats": "constituency",
    "Local bodies": "local_body",
    "Wards": "ward",
    "Elections": "election",
    "House terms": "legislature_term",
    "Seat results": "contest",
    "Candidates": "candidacy",
    "Representatives": "person",
    "Affidavits": "affidavit",
    "Works": "work",
    "Work money": "money_event",
    "Fund totals": "fund_position",
    "Loans": "loan",
    "Manifestos": "manifesto",
    "Promises": "promise",
}


def _json(value: Any) -> Any:
    return json.loads(value) if isinstance(value, str) else value


def _claims(cursor: Any, ids: list[str]) -> dict[str, dict[str, Any]]:
    """Each new claim with the value its field showed before this load."""
    cursor.execute(
        "WITH n AS (SELECT * FROM claim WHERE id = ANY(%s::uuid[])), "  # noqa: S608 - constant SQL
        "m AS (SELECT state_code, entity_id, field_key, min(chain_seq) AS first FROM n "
        " GROUP BY 1, 2, 3) "
        f"SELECT c.id, c.entity_id, c.field_key, c.value, {IS_SHOWN}, p.id IS NOT NULL, p.value "
        "FROM n c JOIN m USING (state_code, entity_id, field_key) LEFT JOIN LATERAL ("
        " SELECT o.id, o.value FROM claim o WHERE o.state_code = c.state_code "
        " AND o.entity_id = c.entity_id AND o.field_key = c.field_key AND o.chain_seq < m.first "
        " ORDER BY o.valid_from DESC, o.chain_seq DESC LIMIT 1) p ON true",
        (ids,),
    )
    return {
        str(cid): {
            "entity": str(entity),
            "field": key,
            "after": _json(value),
            "shown": bool(shown),
            "had": bool(had),
            "before": _json(before),
        }
        for cid, entity, key, value, shown, had, before in cursor.fetchall()
    }


class _Names:
    """Readable names of records, fields and values, loaded in one batch."""

    def __init__(self, cursor: Any, records: set[str], claims: dict[str, dict[str, Any]]) -> None:
        self.labels = Labeler(cursor)
        records = records | {c["entity"] for c in claims.values()}
        self.of = self.labels.facts.entities(records)
        refs = set(records)
        for c in claims.values():
            field = self.field(c["entity"], c["field"])
            if field is not None and field.type == r.REF:
                refs |= {str(v) for v in (c["before"], c["after"]) if isinstance(v, str)}
        self.labels.prepare(refs)

    def kind(self, entity: str) -> r.Kind | None:
        found = self.of.get(entity)
        return r.kind_of(found[2]) if found else None

    def field(self, entity: str, key: str) -> r.Field | None:
        kind = self.kind(entity)
        return kind.field(key) if kind else None

    def record(self, entity: str) -> dict[str, Any]:
        found = self.of.get(entity)
        if found is None:
            return {"id": None, "kind": None, "kind_label": None, "label": None}
        kind = r.kind_of(found[2])
        return {
            "id": found[1],
            "kind": found[2],
            "kind_label": kind.label if kind else humanise(found[2]),
            "label": self.labels.label(entity),
        }

    def value(self, field: r.Field | None, value: Any) -> str | None:
        return readable(
            field, value, lambda v: "Independent" if v == INDEPENDENT else self.labels.label(v)
        )


def _change(label: str, before: Any, after: Any, **more: Any) -> dict[str, Any]:
    return {
        "record": None,
        "field": None,
        "label": label,
        "before": before,
        "before_label": None,
        "after": after,
        "after_label": None,
        "note": None,
        **more,
    }


class _Builder:
    def __init__(self, importer: CollectionImporter, result: Upload) -> None:
        self.importer = importer
        self.found = importer.found
        self.result = result
        self.cursor = importer.ledger.cursor
        self.journal: list[Entry] = importer.ledger.journal or []
        self.created = {rid for what, rid, _ in self.journal if what == "entity"}
        self.claims = _claims(
            self.cursor, [rid for what, rid, _ in self.journal if what == "claim"]
        )
        ticked = [rid for what, rid, _ in self.journal if what == "verified"]
        self.cursor.execute(
            "SELECT id, entity_id, field_key FROM claim WHERE id = ANY(%s::uuid[])", (ticked,)
        )
        self.ticked = {str(c): (str(e), str(k)) for c, e, k in self.cursor.fetchall()}
        main = {str(d.entity_id) for d in importer.done.values() if d.is_entity}
        linked = {
            rid
            for what, rid, _ in self.journal
            if what in ("entity", "official_id", "link_only", "possible_duplicate")
        }
        for what, _rid, others in self.journal:
            if what == "possible_duplicate":
                linked |= set(others)
        self.names = _Names(
            self.cursor, main | linked | {e for e, _ in self.ticked.values()}, self.claims
        )

    # ------------------------------------------------------------ one row

    def changes(self, entries: list[Entry], main: str | None) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        ticks: Counter[str] = Counter()
        for what, rid, detail in entries:
            if what == "claim" and rid in self.claims:
                c = self.claims[rid]
                field = self.names.field(c["entity"], c["field"])
                note = None
                if c["had"] and c["before"] == c["after"]:
                    note = "Same value, now cited to another source."
                elif not c["shown"]:
                    note = "Kept in the history; a later-dated value stays on show."
                out.append(
                    _change(
                        heading(field) if field else humanise(c["field"].replace(".", " ")),
                        c["before"],
                        c["after"],
                        field=c["field"],
                        before_label=self.names.value(field, c["before"]),
                        after_label=self.names.value(field, c["after"]),
                        note=note,
                        record=None if c["entity"] == main else self.names.record(c["entity"]),
                    )
                )
            elif what == "entity" and rid != main:
                out.append(_change("New record", None, None, record=self.names.record(rid)))
            elif what == "official_id":
                out.append(
                    _change(
                        f"Official ID ({humanise(detail[0])})",
                        None,
                        detail[1],
                        record=None if rid == main else self.names.record(rid),
                    )
                )
            elif what == "link_only":
                out.append(_change("Source becomes link-only", None, "Its values stop showing"))
            elif what in ("row_added", "row_changed"):
                out.append(
                    _change(str(detail), None, "Added" if what == "row_added" else "Changed")
                )
            elif what == "verified" and rid in self.ticked:
                ticks[self.ticked[rid][0]] += 1
        for _entity, count in ticks.items():
            out.append(_change("Marked verified in the sheet", None, f"{count} value(s)"))
        return out

    def outcome(self, entries: list[Entry], main: str | None) -> str:
        if any(w == "row_added" or (w == "entity" and rid == main) for w, rid, _ in entries):
            return NEW
        return UPDATED if entries else UNCHANGED

    def sheet_values(self, tab: str, row: Row) -> list[dict[str, Any]]:
        """The row as the sheet gives it (a source has no claims; a rejected row wrote none)."""
        out = []
        for column in self.found.spec.tabs[tab].columns:
            value = row.get(column.key)
            if value is None or column.private or column.key in ("row_ref", *VERIFY_COLUMNS):
                continue
            if isinstance(value, date | datetime):
                value = value.isoformat()
            out.append(_change(column.label, None, value, field=column.key))
        return out

    def label(self, tab: str, row: Row) -> str:
        for column in self.found.spec.tabs[tab].columns[1:]:
            value = row.get(column.key)
            if column.key == "title":  # "Smt." names nobody
                continue
            if isinstance(value, str) and column.kind.startswith("Text") and not column.private:
                return value if len(value) <= 90 else f"{value[:89]}…"
        return row.key

    # ------------------------------------------------------------ the whole sheet

    def build(self) -> dict[str, Any]:
        report = explain(self.result, self.found.path)
        problems: dict[tuple[str, int], list[dict[str, Any]]] = defaultdict(list)
        notices = []
        for item in report.pop("issues"):
            if item["tab"] and item["row"] is not None:
                problems[(item["tab"], item["row"])].append(item)
            else:
                notices.append(item)
        records = []
        for tab, rows in self.found.rows.items():
            for row in rows:
                records.append(self.record(tab, row, problems.get((tab, row.number), [])))
        missing = self.missing()
        counts = Counter(record["outcome"] for record in records)
        summary = {
            "fetched": len(records),
            "valid": len(records) - counts[REJECTED],
            **{k: counts[k] for k in (NEW, UPDATED, UNCHANGED, REJECTED)},
            "to_import": counts[NEW] + counts[UPDATED],
            "duplicates": sum(1 for record in records if record["duplicate"]),
            "missing": len(missing),
            "missing_fields": sum(1 for record in records if record["missing_field"]),
            "warnings": sum(1 for r_ in records if r_["problems"] and r_["outcome"] != REJECTED),
            "values_added": sum(1 for c in self.claims.values() if not c["had"]),
            "values_changed": sum(
                1 for c in self.claims.values() if c["had"] and c["before"] != c["after"]
            ),
        }
        by_tab = defaultdict(Counter)  # type: ignore[var-annotated]
        for record in records:
            by_tab[record["tab"]][record["outcome"]] += 1
        return {
            "report": {
                "template_version": report["template_version"],
                "state": report["state"],
                "sha256": report["sha256"],
                "tabs": [
                    {
                        "tab": tab,
                        "fetched": sum(n.values()),
                        **{k: n[k] for k in (NEW, UPDATED, UNCHANGED, REJECTED)},
                    }
                    for tab, n in by_tab.items()
                ],
                "notices": notices,
                "existing_duplicates": self.result.existing_duplicates,
            },
            "summary": summary,
            "records": records,
            "missing": missing,
            "digest": self.digest(records),
        }

    def record(self, tab: str, row: Row, problems: list[dict[str, Any]]) -> dict[str, Any]:
        entries = self.importer.result.wrote.get((tab, row.key), [])
        done = self.importer.done.get((tab, row.key))
        main = str(done.entity_id) if done is not None and done.is_entity else None
        not_stored = NOT_STORED_TABS.get(tab)
        if row.skipped or not_stored:
            outcome, entries = REJECTED, []
        else:
            outcome = self.outcome(entries, main)
        changes = self.changes(entries, main)
        if outcome == REJECTED or (outcome == NEW and not any(c["field"] for c in changes)):
            changes = self.sheet_values(tab, row) + changes
        kinds = {p["kind"] for p in problems}
        label = (self.names.labels.label(main) if main else None) or self.label(tab, row)
        if "personal_data" in kinds and outcome == REJECTED:
            label, changes = row.key, []  # a phone number or email is never shown or stored
        twins = [
            self.names.record(person)
            for what, _rid, others in entries
            if what == "possible_duplicate"
            for person in others
            if person in self.names.of
        ]
        shown = [
            {k: p[k] for k in ("severity", "kind", "heading", "cell", "column_label")}
            | {"problem": p["problem"], "fix": p["fix"]}
            for p in problems
            if p["severity"] != "note"
        ]
        if not_stored:
            shown.append(
                {
                    "severity": "left_out",
                    "kind": "not_stored",
                    "heading": "Checked, but not saved yet",
                    "cell": None,
                    "column_label": None,
                    "problem": f"{not_stored[0].upper()}{not_stored[1:]}.",
                    "fix": "Nothing to do.",
                }
            )
        return {
            "tab": tab,
            "row": row.number,
            "row_key": row.key,
            "label": label,
            "outcome": outcome,
            "record": self.names.record(main) if main and outcome != NEW else None,
            "changes": changes,
            "problems": shown,
            "duplicate": bool(twins) or bool(kinds & {"duplicate", "conflict"}),
            "duplicate_of": twins,
            "missing_field": "missing_value" in kinds,
        }

    def missing(self) -> list[dict[str, Any]]:
        """Live records of the kinds this sheet fills that no row of it named. Sources are left
        out: the console and other loads add their own, so most were never in this sheet."""
        importer = self.importer
        ids = {str(d.entity_id) for d in importer.done.values() if d.is_entity}
        kinds = {self.names.of[i][2] for i in ids if i in self.names.of} & set(r.KINDS)
        kinds |= set(TAB_KINDS.values())
        kinds.discard("source_record")
        seen = (
            ids
            | self.created
            | {str(e) for e in importer.result.touched}
            | {str(e) for e in importer.ledger.entity_cache.values()}
        )
        self.cursor.execute(
            "SELECT e.id FROM entity e WHERE e.state_code = %s "  # noqa: S608 - constant SQL
            "AND e.entity_type_code = ANY(%s) AND NOT EXISTS (SELECT 1 FROM claim c "
            "WHERE c.state_code = e.state_code AND c.entity_id = e.id "
            f"AND c.field_key = 'withdrawn' AND c.value = 'true'::jsonb AND {IS_SHOWN}) "
            "AND NOT EXISTS (SELECT 1 FROM person_redirect p WHERE p.retired_person_id = e.id)",
            (importer.state, sorted(kinds)),
        )
        left = {str(row[0]) for row in self.cursor.fetchall()} - seen
        names = _Names(self.cursor, left, {})
        found = [names.record(i) for i in left]
        return sorted(found, key=lambda f: (f["kind_label"], f["label"] or "", f["id"]))

    def digest(self, records: list[dict[str, Any]]) -> str:
        """The same for the same changes. New records get another ID on every run, so IDs made
        in this run are left out."""
        made = set(self.created)
        for entity in self.created:
            if entity in self.names.of:
                made |= set(_UUID.findall(self.names.of[entity][1]))
        plain = [
            (x["tab"], x["row_key"], x["outcome"], x["changes"])
            for x in records
            if x["outcome"] != UNCHANGED
        ]
        text = json.dumps(plain, sort_keys=True, ensure_ascii=False, default=str)
        text = _UUID.sub(lambda m: "new" if m[0] in made else m[0], text)
        return hashlib.sha256(text.encode()).hexdigest()


def build(importer: CollectionImporter, result: Upload) -> dict[str, Any]:
    return _Builder(importer, result).build()


__all__ = ["NEW", "REJECTED", "UNCHANGED", "UPDATED", "build"]
