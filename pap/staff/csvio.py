"""CSV export and import for every section of the console (note N43, A29).

Export: the section's table as a CSV file with readable columns (Excel opens it with
Malayalam intact: UTF-8 with a byte order mark). A link to another record is two columns:
its readable name and its ID.

Import: the same columns back. Each row with an ID changes that record (only the values that
differ); a row without one adds a record. A link is taken from its ID column, or from a
name that matches exactly one live record; a name that matches none or several is a problem,
never a guess. An empty cell changes nothing. Every value shows "?" until a checker verifies
it. A row whose ID starts with "#" is a note of the import template and is not read
(pap/staff/templates.py). The file may also be .xlsx: its first tab, or the one named Data.
The whole file is checked first: with ?check=1, or when any row has a problem, nothing is
saved and the answer lists what would be added, changed and refused, by row and column.
Importing the same file twice adds nothing.
"""

from __future__ import annotations

import csv
import io
import json
import re
import zipfile
from datetime import date, datetime
from typing import Any

import openpyxl  # type: ignore[import-untyped]

from pap.staff import labels as lb
from pap.staff import registry as r
from pap.staff.edits import EditError, Editor, bad
from pap.staff.lists import Lists

MAX_IMPORT_BYTES = 2 * 1024 * 1024
MAX_IMPORT_ROWS = 2000
SPARE_ROWS = 50  # the template's own rows
MAX_UNPACKED_BYTES = 50 * 1024 * 1024
BOM = "\ufeff"
ID, LABEL, STATE, WITHDRAWN, NOT_VERIFIED = (
    "ID",
    "Name shown",
    "State",
    "Withdrawn",
    "Values not verified",
)
NOTE = "#"  # starts the ID cell of a template's own rows (rules, example)
DATA_TAB = "Data"
_DMY = re.compile(r"(\d{1,2})[-/.](\d{1,2})[-/.](\d{4})")
_WHOLE = re.compile(r"\d[\d,]*")


def _ref_id_header(f: r.Field) -> str:
    return f"{f.label} (ID)"


def headers(kind: r.Kind) -> list[str]:
    out = [ID, LABEL, STATE, WITHDRAWN, NOT_VERIFIED]
    for f in kind.fields:
        out.append(f.label)
        if f.type == r.REF:
            out.append(_ref_id_header(f))
    return out


# ---------------------------------------------------------------- export


def export(editor: Editor, kind: r.Kind, params: Any) -> tuple[str, str]:
    """(file name, CSV text) of every record the table would list with these filters."""
    from pap.staff.extras import EXTRAS

    lists = Lists(editor)
    query = {k: params.get(k) for k in params if k not in ("page", "page_size")}
    rows: list[dict[str, Any]] = []
    page = 1
    while True:
        table = lists.table(
            kind, {**query, "page": str(page), "page_size": "200"}, extras=EXTRAS.get(kind.code)
        )
        rows += table["rows"]
        if page >= table["pages"]:
            break
        page += 1
    out = io.StringIO()
    out.write(BOM)
    writer = csv.writer(out)
    writer.writerow(headers(kind))
    for row in rows:
        line = [
            row["id"],
            row["label"],
            row["state"],
            "yes" if row["withdrawn"] else "no",
            row["verification"]["not_verified"],
        ]
        for f in kind.fields:
            cell = row["values"].get(f.key, {})
            raw = cell.get("value")
            if f.type == r.REF:
                line += [cell.get("label") or "" if raw not in (None, "") else "", raw or ""]
            elif f.type == r.CODE:
                line.append(cell.get("label") or raw or "")
            elif f.type == r.BOOL:
                line.append("" if raw is None else ("yes" if raw else "no"))
            elif isinstance(raw, dict | list):
                line.append(json.dumps(raw, ensure_ascii=False))
            else:
                line.append("" if raw is None else raw)
        writer.writerow(line)
    return f"pap-{kind.code}-{date.today().isoformat()}.csv", out.getvalue()


# ---------------------------------------------------------------- import


class _Problem(Exception):
    def __init__(self, column: str, message: str) -> None:
        super().__init__(message)
        self.column = column
        self.message = message


def _parse(f: r.Field, text: str) -> Any:
    """A cell's text as the value the field takes; `_Problem` when it cannot be read."""
    text = text.strip()
    kind = f.type
    if kind in (r.TEXT, r.PLAIN, r.URL):
        return text
    if kind == r.DATE:
        found = _DMY.fullmatch(text)
        if found:
            day, month, year = (int(x) for x in found.groups())
            try:
                return date(year, month, day).isoformat()
            except ValueError as exc:
                raise _Problem(f.label, f"{text!r} is not a real date") from exc
        return text  # YYYY-MM-DD, checked by the editor
    if kind in (r.YEAR, r.WHOLE, r.PAISE):
        if not _WHOLE.fullmatch(text):
            hint = " in paise, in figures" if kind == r.PAISE else ""
            raise _Problem(f.label, f"expected a whole number{hint}, got {text!r}")
        return int(text.replace(",", ""))
    if kind == r.NUMBER:
        try:
            return float(text.replace(",", ""))
        except ValueError as exc:
            raise _Problem(f.label, f"expected a number, got {text!r}") from exc
    if kind == r.BOOL:
        low = text.lower()
        if low in ("yes", "true", "1", "y"):
            return True
        if low in ("no", "false", "0", "n"):
            return False
        raise _Problem(f.label, f"expected yes or no, got {text!r}")
    if kind == r.CODE:
        name = lb.list_name_of(f)
        for option in lb.list_options(name) if name else []:
            if text.lower() in (option["label"].lower(), option["code"].lower()):
                return option["code"]
        return text  # the editor names the accepted codes
    return text


class Importer:
    def __init__(self, editor: Editor, kind: r.Kind) -> None:
        self.editor = editor
        self.kind = kind
        self.lists = Lists(editor)
        self._names: dict[str, dict[str, list[str]]] = {}

    def _by_name(self, target: str) -> dict[str, list[str]]:
        """Live records of a kind by their readable name (lower case) -> public IDs."""
        if target not in self._names:
            items = [
                i
                for i in self.lists.items(r.KINDS[target])
                if not i.withdrawn and i.merged_into is None
            ]
            self.lists.label_items(items)
            found: dict[str, list[str]] = {}
            for item in items:
                found.setdefault(item.label.strip().lower(), []).append(item.public_id)
            self._names[target] = found
        return self._names[target]

    def _ref(self, f: r.Field, name: str, given_id: str) -> str:
        if given_id:
            return given_id
        if name.lower() in {x.lower() for x in f.literals}:
            return next(x for x in f.literals if x.lower() == name.lower())
        matches = [pid for t in f.targets for pid in self._by_name(t).get(name.lower(), [])]
        if len(matches) == 1:
            return matches[0]
        if not matches:
            raise _Problem(f.label, f"no record is named {name!r}; give its ID instead")
        raise _Problem(
            f.label, f"{len(matches)} records are named {name!r}; give the ID of the right one"
        )

    def values_of(self, row: dict[str, str]) -> dict[str, Any]:
        values: dict[str, Any] = {}
        for f in self.kind.fields:
            text = (row.get(f.label) or row.get(f.key) or "").strip()
            if f.type == r.REF:
                given = (row.get(_ref_id_header(f)) or "").strip()
                if text or given:
                    values[f.key] = self._ref(f, text, given)
            elif text:
                values[f.key] = _parse(f, text)
        return values

    def run(self, data: bytes, reason: str, source: Any) -> dict[str, Any]:
        rows = _read(data)
        known = set(headers(self.kind)) | {f.key for f in self.kind.fields}
        unknown = sorted(h for h in rows[0] if h and h not in known) if rows else []
        added: list[dict[str, Any]] = []
        changed: list[dict[str, Any]] = []
        unchanged: list[dict[str, Any]] = []
        problems: list[dict[str, Any]] = []
        notes = 0
        duplicates: list[dict[str, Any]] = []
        first_row: dict[str, int] = {}
        cursor = self.editor.ledger.cursor
        for number, row in enumerate(rows, start=2):  # row 1 is the header
            row_id = (row.get(ID) or "").strip()
            if row_id.startswith(NOTE):
                notes += 1
                continue
            key = row_id or json.dumps(sorted((k, v) for k, v in row.items() if v.strip()))
            if key in first_row:
                duplicates.append({"row": number, "same_as_row": first_row[key]})
            first_row.setdefault(key, number)
            cursor.execute("SAVEPOINT pap_csv_row")
            try:
                result = self._row(row, reason, source)
            except _Problem as problem:
                cursor.execute("ROLLBACK TO SAVEPOINT pap_csv_row")
                problems.append(
                    {"row": number, "column": problem.column, "message": problem.message}
                )
                continue
            except EditError as error:
                cursor.execute("ROLLBACK TO SAVEPOINT pap_csv_row")
                fields = (error.details or {}).get("fields") if error.details else None
                if isinstance(fields, dict) and fields:
                    for key, message in fields.items():
                        f = self.kind.field(key)
                        problems.append(
                            {"row": number, "column": f.label if f else key, "message": message}
                        )
                elif isinstance(missing := (error.details or {}).get("missing"), list) and missing:
                    for key in missing:
                        f = self.kind.field(key)
                        problems.append(
                            {"row": number, "column": f.label if f else key, "message": "required"}
                        )
                else:
                    problems.append({"row": number, "column": None, "message": error.message})
                continue
            cursor.execute("RELEASE SAVEPOINT pap_csv_row")
            {"added": added, "changed": changed, "unchanged": unchanged}[result["outcome"]].append(
                {"row": number, **{k: v for k, v in result.items() if k != "outcome"}}
            )
        if notes == len(rows):
            raise bad("the file has no rows")
        self._readable(added, changed)
        return {
            "kind": self.kind.code,
            "rows": len(rows) - notes,
            "added": added,
            "changed": changed,
            "unchanged": unchanged,
            "problems": problems,
            "duplicates": duplicates,
            "unknown_columns": unknown,
        }

    def _readable(self, *groups: list[dict[str, Any]]) -> None:
        """Name the record, the fields and the values of each change, for the preview."""
        labels = self.lists.labels
        items = [item for group in groups for item in group]
        changes = [change for item in items for change in item["changes"]]
        refs = {
            value
            for change in changes
            if (f := self.kind.field(change["field"])) and f.type == r.REF
            for value in (change["before"], change["after"])
        }
        labels.prepare({item["id"] for item in items} | {x for x in refs if x})
        for item in items:
            item["label"] = labels.label(item["id"])
        for change in changes:
            f = self.kind.field(change["field"])
            change["label"] = lb.heading(f) if f else change["field"]
            for side in ("before", "after"):
                change[f"{side}_label"] = lb.readable(f, change[side], labels.label)

    def _row(self, row: dict[str, str], reason: str, source: Any) -> dict[str, Any]:
        values = self.values_of(row)
        public_id = (row.get(ID) or "").strip()
        if public_id:
            record = self.editor.find(public_id)
            if record.kind.code != self.kind.code:
                raise _Problem(ID, f"{public_id} is a {record.kind.label}, not a {self.kind.label}")
            fixed = {
                f.key for f in self.kind.fields if f.identity or f.create_only
            }  # part of the record's ID: never changed by an import
            shown = self.editor.claims(record)
            values = {
                k: v
                for k, v in values.items()
                if k not in fixed and (k not in shown or shown[k].value != v)
            }  # a cell equal to the value shown changes nothing, whatever source the file cites
            if not values:
                return {"outcome": "unchanged", "id": record.public_id}
            self.editor.lock(record)
            body: dict[str, Any] = {"values": values, "reason": reason}
            if source:
                body["source"] = source
            result = self.editor.patch(record, body)
            changes = [
                {
                    "field": c["field"],
                    "before": c["before"]["value"] if c["before"] else None,
                    "after": c["after"]["value"],
                }
                for c in result.get("changed", [])
            ]
            if not changes:
                return {"outcome": "unchanged", "id": record.public_id}
            return {
                "outcome": "changed",
                "id": record.public_id,
                "fields": [c["field"] for c in changes],
                "changes": changes,
            }
        if not values:
            raise _Problem(ID, "the row is empty")
        try:
            result = self.editor.create(
                self.kind, {"values": values, "reason": reason, "source": source}
            )
        except EditError as error:
            existing = (error.details or {}).get("id") if error.details else None
            if error.code == "exists" and existing:
                return {"outcome": "unchanged", "id": existing}  # imported before
            raise
        return {
            "outcome": "added",
            "id": result.get("id"),
            "changes": [
                {"field": key, "before": None, "after": v["value"]}
                for key, v in (result.get("values") or {}).items()
            ],
        }


def _cell_text(value: Any) -> str:
    """An Excel cell as the text a CSV file would hold."""
    if value is None:
        return ""
    if isinstance(value, bool):
        return "yes" if value else "no"
    if isinstance(value, datetime):
        return value.date().isoformat()
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return str(value)


def _read_xlsx(data: bytes) -> list[dict[str, str]]:
    package = io.BytesIO(data)
    try:
        with zipfile.ZipFile(package) as parts:
            if any(n.lower().endswith("vbaproject.bin") for n in parts.namelist()):
                raise bad("workbooks with macros are not accepted")
            if sum(p.file_size for p in parts.infolist()) > MAX_UNPACKED_BYTES:
                raise EditError(413, "too_large", "The workbook is too large; split it.")
        workbook = openpyxl.load_workbook(package, read_only=True, data_only=True)
    except EditError:
        raise
    except Exception as exc:
        raise bad("the file is not an .xlsx workbook that can be opened") from exc
    try:
        names = workbook.sheetnames
        tab = workbook[DATA_TAB if DATA_TAB in names else names[0]]
        lines = tab.iter_rows(values_only=True)
        header = [_cell_text(v).strip() for v in next(lines, ())]
        if not any(header):
            raise bad("the file has no header row")
        rows: list[dict[str, str]] = []
        for line in lines:
            # An empty line keeps its place, so a problem names the row Excel shows.
            rows.append({h: _cell_text(v) for h, v in zip(header, line, strict=False) if h})
            if len(rows) > MAX_IMPORT_ROWS + SPARE_ROWS:
                break
        while rows and not any(rows[-1].values()):
            rows.pop()  # formatted but empty rows at the end
        return [r_ if any(r_.values()) else {ID: NOTE} for r_ in rows]
    finally:
        workbook.close()


def _read(data: bytes) -> list[dict[str, str]]:
    if len(data) > MAX_IMPORT_BYTES:
        raise EditError(413, "too_large", "An import file is at most 2 MB; split it.")
    if data[:2] == b"PK":
        return _checked(_read_xlsx(data))
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise bad("the file is not UTF-8 text; save it as CSV UTF-8") from exc
    reader = csv.DictReader(io.StringIO(text))
    if not reader.fieldnames:
        raise bad("the file has no header row")
    return _checked([{(k or "").strip(): _joined(v) for k, v in row.items()} for row in reader])


def _joined(value: Any) -> str:
    """A cell; the cells past the last heading come as a list."""
    return "".join(value) if isinstance(value, list) else (value or "")


def _checked(rows: list[dict[str, str]]) -> list[dict[str, str]]:
    if sum(1 for row in rows if not row.get(ID, "").startswith(NOTE)) > MAX_IMPORT_ROWS:
        raise bad(f"at most {MAX_IMPORT_ROWS} rows at a time")
    if not rows:
        raise bad("the file has no rows")
    return rows


def import_csv(editor: Editor, kind: r.Kind, data: bytes, form: Any) -> dict[str, Any]:
    reason = str(form.get("reason") or "").strip()
    if not reason:
        raise bad("give a `reason`, stored with every change")
    source: Any = form.get("source")
    if isinstance(source, str) and source.strip():
        try:
            source = json.loads(source)
        except ValueError as exc:
            raise bad("`source` is JSON, as on every write") from exc
    elif not source:
        source = None
    result = Importer(editor, kind).run(data, reason, source)
    if result["problems"]:
        # One bad row stops the whole file: nothing is saved, every problem is listed.
        raise EditError(
            422,
            "import_problems",
            f"{len(result['problems'])} problem(s) in the file; nothing was saved.",
            result,
        )
    return result
