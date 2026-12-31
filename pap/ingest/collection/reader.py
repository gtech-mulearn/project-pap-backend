"""Read and check a filled collection template without touching the database.

Problems are graded:
- reject: the file itself is unusable (not the template, no state); nothing loads;
- skip:   the row cannot be loaded (a required cell is missing or wrong, its source or a
          row it points at is missing, it repeats an earlier row, it holds personal data);
          the other rows still load;
- warn:   the row loads, but something in it is missing or does not add up;
- info:   for the record (empty tabs, rows not stored yet).
"""

from __future__ import annotations

import hashlib
from collections import defaultdict
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import Any

import openpyxl  # type: ignore[import-untyped]

from pap.ingest import birth_date, text
from pap.ingest.collection import values
from pap.ingest.collection.constants import (
    FIRST_DATA_ROW,
    GUIDE_TABS,
    LATER_COLUMNS,
    LOCAL_NAME,
    LOCAL_PAGE,
    LOCAL_SOURCE,
    NAME_LANGUAGE,
    NAME_STATE,
    NOT_STORED_TABS,
    OWN_SOURCE_NAMES,
    OWN_SOURCES,
    ROW_KEYS,
    STATE_CODES,
    TEMPLATE_ID,
    TEMPLATE_MAJOR,
    VERIFY_AT,
    VERIFY_BY,
    VERIFY_COLUMNS,
    VERIFY_TICK,
    WARD_POST_CODES,
)
from pap.ingest.collection.spec import Spec, Tab, load_spec
from pap.ingest.constants import MAX_WORKBOOK_BYTES
from pap.util.emails import is_email

LEVELS = ("reject", "skip", "warn", "info")

# Columns that say what a row is. Without them (or with a wrong value) the row is skipped;
# any other column the template marks required is loaded without it, with a warning.
IDENTITY_COLUMNS: dict[str, tuple[str, ...]] = {
    "Sources": ("url", "title", "issued_by"),
    "Seats": ("seat_type", "eci_number", "delimitation_year", "name_en"),
    "Local bodies": ("body_type", "lgd_code", "name_en"),
    "Wards": ("local_body", "delimitation_year", "ward_number"),
    "Seat and ward overlap": ("local_body", "assembly_seat", "overlap_kind"),
    "Ward sabha visits": ("local_body", "ward_number", "visited_on", "observation"),
    "Representatives": ("name_en", "post", "place", "start_on"),
    "House terms": ("body", "term_label", "start_on"),
    "Committee roles": ("office_holder_ref", "local_body", "committee", "role", "start_on"),
    "Profile links": ("office_holder_ref", "link_type", "url"),
    "Elections": ("election", "authority", "election_type", "poll_on"),
    "Seat results": ("election", "seat"),
    "Candidates": ("contest_ref", "ballot_name_en"),
    "Affidavits": ("election", "seat", "name_in_declaration"),
    "Education": ("declaration_ref", "qualification"),
    "Assets": ("declaration_ref", "line_key", "owner", "amount"),
    "Liabilities": ("declaration_ref", "line_key", "owner", "amount"),
    "Criminal cases": ("declaration_ref", "case_number"),
    "Case status checks": ("case_ref", "checked_on", "current_status"),
    # A work recommended but not sanctioned yet has no sanction year: it loads with a warning.
    "Works": ("title_en", "fund_scheme", "assembly_seat"),
    "Work money": ("project_ref", "event_type", "event_on"),
    "Site checks": ("project_ref", "checked_on", "observation"),
    # A tenure figure has no financial year: it is filed under the year of "as of".
    "Fund totals": ("recipient", "fund_scheme", "as_of"),
    "Loans": ("local_body", "lender", "as_of"),
    "State debt": ("fy", "measure", "amount", "as_of"),
    "Manifestos": ("issuer_type", "issuer", "election"),
    "Promises": ("manifesto_ref", "sequence_no", "text_original"),
    "Promise places": ("promise_ref", "place"),
    "Evidence links": ("promise_ref", "event_type", "event_on"),
    "Government claims": (
        "issued_by",
        "subject_type",
        "subject",
        "statement_original",
        "issued_on",
    ),
    "RTI requests": ("rti_letter", "topic", "place", "office", "state"),
    "RTI replies": ("request_ref", "received_on"),
    "Coverage": ("place", "dataset", "state"),
    "Parties": ("name_en", "short_name"),
    "Alliances": ("name_en", "short_name"),
    "Alliance members": ("front", "party", "from_on"),
    "Fund schemes": ("scheme_code", "name_en"),
    "Organisations": ("name_en", "kind"),
    "Photos": ("subject_type", "subject", "file_name", "image_role"),
}


# Identity cells that may be empty: _settle_empty says what then happens to the row.
SETTLED_WHEN_EMPTY = frozenset(
    {
        ("Works", "assembly_seat"),
        ("Criminal cases", "case_number"),
        ("Work money", "event_type"),
    }
)
COMPLETION_REPORT = "completion_report"


@dataclass(frozen=True)
class Issue:
    level: str
    tab: str | None
    row: int | None
    message: str
    column: str | None = None

    def __str__(self) -> str:
        where = self.tab or "file"
        if self.row is not None:
            where += f" row {self.row}"
        if self.column:
            where += f" ({self.column})"
        return f"[{self.level}] {where}: {self.message}"


@dataclass
class Row:
    tab: str
    number: int
    key: str
    values: dict[str, Any]
    skipped: bool = False

    def get(self, key: str) -> Any:
        return self.values.get(key)

    @property
    def locator(self) -> dict[str, Any]:
        """Where the value was read: tab, row and the page cited."""
        found: dict[str, Any] = {"tab": self.tab, "row": self.number, "row_key": self.key}
        if self.values.get("page") is not None:
            found["page"] = self.values["page"]
        return found

    @property
    def local_locator(self) -> dict[str, Any]:
        """The same for a local-language name read from its own source: that source's page."""
        found = {k: v for k, v in self.locator.items() if k != "page"}
        if self.values.get(LOCAL_PAGE) is not None:
            found["page"] = self.values[LOCAL_PAGE]
        return found


@dataclass
class Collection:
    path: Path
    sha256: str
    spec: Spec
    state_name: str | None = None
    state_code: str | None = None
    language: str | None = None  # BCP 47 tag of the local language
    version: str | None = None
    rows: dict[str, list[Row]] = field(default_factory=dict)
    issues: list[Issue] = field(default_factory=list)

    # ------------------------------------------------------------ issues

    def add(
        self, level: str, tab: str | None, row: int | None, message: str, column: str | None = None
    ) -> None:
        self.issues.append(Issue(level, tab, row, message, column))

    def skip(self, row: Row, message: str, column: str | None = None) -> None:
        if not row.skipped:
            row.skipped = True
        self.add("skip", row.tab, row.number, message, column)

    @property
    def rejected(self) -> bool:
        return any(i.level == "reject" for i in self.issues)

    def count(self, level: str) -> int:
        return sum(1 for i in self.issues if i.level == level)

    # ------------------------------------------------------------ rows

    def ok(self, tab: str) -> list[Row]:
        return [r for r in self.rows.get(tab, []) if not r.skipped]

    def by_key(self, tab: str, key: Any) -> Row | None:
        """The row with this row key in a tab, if it is loadable."""
        for row in self.rows.get(tab, []):
            if row.key == key:
                return None if row.skipped else row
        return None


# ---------------------------------------------------------------- entry point


def read_collection(path: Path, spec: Spec | None = None) -> Collection:
    spec = spec or load_spec()
    digest = hashlib.sha256(path.read_bytes()).hexdigest() if path.is_file() else ""
    found = Collection(path=path, sha256=digest, spec=spec)
    if path.suffix.lower() != ".xlsx":
        found.add("reject", None, None, "only .xlsx files are accepted (no macros)")
        return found
    if path.stat().st_size > MAX_WORKBOOK_BYTES:
        found.add("reject", None, None, f"larger than {MAX_WORKBOOK_BYTES} bytes")
        return found
    try:
        workbook = openpyxl.load_workbook(path, read_only=False, data_only=True)
    except Exception as exc:
        found.add("reject", None, None, f"cannot open the workbook: {exc}")
        return found
    try:
        _read_start(found, workbook)
        if found.rejected:
            return found
        for tab in spec.tabs.values():
            if tab.name not in workbook.sheetnames:
                found.add("warn", tab.name, None, "tab is missing from the file")
                continue
            _read_tab(found, tab, workbook[tab.name])
        extra = set(workbook.sheetnames) - set(spec.tabs) - set(GUIDE_TABS)
        for name in sorted(extra):
            found.add("warn", name, None, "tab is not part of the template; not read")
    finally:
        workbook.close()
    _check_links(found)
    _check_duplicates(found)
    _check_consistency(found)
    _check_verification(found)
    for name in found.rows:
        if name in NOT_STORED_TABS and found.ok(name):
            found.add(
                "info",
                name,
                None,
                f"{len(found.ok(name))} row(s) checked but not stored: {NOT_STORED_TABS[name]}",
            )
    for name in spec.tabs:
        if name in found.rows and not found.rows[name]:
            found.add("info", name, None, "no rows")
    return found


# ---------------------------------------------------------------- Start here


def _defined_cell(workbook: Any, name: str) -> Any:
    try:
        defined = workbook.defined_names[name]
    except KeyError:
        return None
    for sheet, ref in defined.destinations:
        return text.clean(workbook[sheet][ref.replace("$", "")].value)
    return None


def _read_start(found: Collection, workbook: Any) -> None:
    if "Start here" not in workbook.sheetnames:
        found.add(
            "reject", None, None, "no 'Start here' tab: this is not the PAP collection template"
        )
        return
    meta: dict[str, Any] = {}
    for row in workbook["Start here"].iter_rows(values_only=True):
        cells = [text.clean(c) for c in row]
        for i, cell in enumerate(cells[:-1]):
            if cell in ("template_id", "template_version"):
                meta[cell] = cells[i + 1]
    if meta.get("template_id") != TEMPLATE_ID:
        found.add(
            "reject", None, None, f"template_id is {meta.get('template_id')!r}, not {TEMPLATE_ID}"
        )
        return
    found.version = str(meta.get("template_version") or "")
    if found.version.split(".")[0] != TEMPLATE_MAJOR:
        found.add(
            "reject",
            None,
            None,
            f"template version {found.version} is not supported (this loader reads "
            f"{TEMPLATE_MAJOR}.x)",
        )
        return
    if found.version != found.spec.version:
        found.add(
            "info",
            None,
            None,
            f"template {found.version}; the loader's copy is {found.spec.version}",
        )
    state = _defined_cell(workbook, NAME_STATE)
    language = _defined_cell(workbook, NAME_LANGUAGE)
    found.state_name = state
    found.state_code = STATE_CODES.get(str(state)) if state else None
    found.language = found.spec.code("language", language)
    if found.state_code is None:
        found.add("reject", "Start here", None, f"choose your state from the list (got {state!r})")
    if found.language is None:
        found.add(
            "reject",
            "Start here",
            None,
            f"choose the local language from the list (got {language!r})",
        )


# ---------------------------------------------------------------- data tabs


def _read_tab(found: Collection, tab: Tab, ws: Any) -> None:
    rows = found.rows.setdefault(tab.name, [])
    header = [text.clean(c.value) for c in next(ws.iter_rows(min_row=ROW_KEYS, max_row=ROW_KEYS))]
    positions = {str(key): i for i, key in enumerate(header) if key}
    # The verification columns are optional: a file made before template 2.1 has none. So are
    # the columns added since.
    missing = [
        c
        for c in tab.columns
        if c.key not in positions
        and c.key not in VERIFY_COLUMNS
        and (tab.name, c.key) not in LATER_COLUMNS
    ]
    for column in missing:
        level = "skip" if _blocking(tab, column.key) else "warn"
        found.add(level, tab.name, None, "column is missing from row 2", column.key)
    if any(_blocking(tab, c.key) for c in missing):
        found.add("skip", tab.name, None, "a required column is missing: no row of this tab loads")
        return
    known = {c.key for c in tab.columns}
    for key in positions:
        if key not in known:
            found.add("warn", tab.name, None, "column is not in the template; ignored", key)

    seen_keys: dict[str, int] = {}
    for number, cells in enumerate(
        ws.iter_rows(min_row=FIRST_DATA_ROW, values_only=True), start=FIRST_DATA_ROW
    ):
        cells = [text.clean(c) for c in cells]
        raw = {
            c.key: cells[positions[c.key]]
            if positions.get(c.key, len(cells)) < len(cells)
            else None
            for c in tab.columns
        }
        # A pre-filled row key with nothing else is not a row. Every row of the sheet shows an
        # unticked "Verified?" (FALSE), so the verification columns do not count as data.
        if all(v is None for k, v in raw.items() if k != "row_ref" and k not in VERIFY_COLUMNS):
            continue
        row = Row(tab.name, number, str(raw.get("row_ref") or ""), {})
        rows.append(row)
        if not row.key:
            found.skip(row, "the row key is empty (do not clear the grey first column)")
        elif row.key in seen_keys:
            found.skip(row, f"row key {row.key} is also on row {seen_keys[row.key]}")
        else:
            seen_keys[row.key] = number
        for column in tab.columns:
            value = raw[column.key]
            if value is not None and not column.private:
                problem = text.personal_data_error(value)
                if problem:
                    found.skip(row, problem, column.key)
                    continue
            parsed, problem = values.parse(column, value, found.spec, found.language or "")
            blocking = _blocking(tab, column.key)
            if problem:
                if blocking:
                    found.skip(row, problem, column.key)
                else:
                    found.add("warn", tab.name, number, f"{problem}; value left out", column.key)
                parsed = None
            row.values[column.key] = parsed
            if parsed is None and value is None and column.required and column.key != "row_ref":
                if (tab.name, column.key) in SETTLED_WHEN_EMPTY:
                    continue  # _settle_empty decides once the whole row is read
                if blocking:
                    found.skip(row, "required cell is empty", column.key)
                else:
                    found.add(
                        "warn",
                        tab.name,
                        number,
                        "required by the template but empty; loaded without it",
                        column.key,
                    )
        if not row.skipped:
            _settle_empty(found, row)
            if row.get(LOCAL_NAME) and row.get(LOCAL_PAGE) and not row.get(LOCAL_SOURCE):
                found.add(
                    "warn",
                    tab.name,
                    number,
                    "a page is given but no source for the local-language name; the name is "
                    "credited to the row's own source",
                    LOCAL_SOURCE,
                )


def _settle_empty(found: Collection, row: Row) -> None:
    """Rows the team left partly empty on purpose load with what the document does say
    (SETTLED_WHEN_EMPTY). Nothing is guessed: the gap stays a gap and is reported."""
    if row.tab == "Works" and row.get("assembly_seat") is None:
        found.add(
            "warn",
            row.tab,
            row.number,
            "no Assembly seat on record; loaded without a place, so no seat counts it",
            "assembly_seat",
        )
    elif row.tab == "Criminal cases" and row.get("case_number") is None:
        found.add(
            "warn",
            row.tab,
            row.number,
            "no readable case number; loaded without it",
            "case_number",
        )
    elif row.tab == "Work money" and row.get("event_type") is None:
        # A portal's "Completed" entry is an official report of completion. It is not a
        # completion certificate, so it never makes the status Completed (rule 6).
        if row.get("stage_in_record") == "completed" and row.get("amount") is None:
            row.values["event_type"] = COMPLETION_REPORT
            found.add(
                "info",
                row.tab,
                row.number,
                "recorded as a completion report, not a completion certificate",
                "event_type",
            )
        else:
            found.skip(row, "required cell is empty", "event_type")


def _blocking(tab: Tab, key: str) -> bool:
    """A problem in this column stops the row: it says what the row is, or cites it."""
    if key in OWN_SOURCES:
        return False  # it cites one value only, which is then left out
    if key == "row_ref" or tab.column(key).kind == "Source row key":
        return True
    return key in IDENTITY_COLUMNS.get(tab.name, ())


def _check_verification(found: Collection) -> None:
    """A ticked row needs the checker's email; without one it loads unverified. The tick and
    the email are kept only together: an email on an unticked row is dropped (it says nothing).
    Whether the email belongs to a checker is decided against the database (importer)."""
    for tab in found.spec.tabs.values():
        if VERIFY_TICK not in {c.key for c in tab.columns}:
            continue
        for row in found.ok(tab.name):
            ticked = row.get(VERIFY_TICK) is True
            email = row.get(VERIFY_BY)
            if not ticked:
                row.values[VERIFY_BY] = None
                row.values[VERIFY_AT] = None
                continue
            if email is None:
                found.add(
                    "warn",
                    tab.name,
                    row.number,
                    "ticked as verified but 'Verified by' is empty; loaded unverified",
                    VERIFY_BY,
                )
                row.values[VERIFY_TICK] = False
            elif not is_email(str(email)):
                found.add(
                    "warn",
                    tab.name,
                    row.number,
                    "'Verified by' is not an email address; loaded unverified",
                    VERIFY_BY,
                )
                row.values[VERIFY_TICK] = False
                row.values[VERIFY_BY] = None


# ---------------------------------------------------------------- links between rows


def _check_links(found: Collection) -> None:
    """Every Source key and row key must point at a loadable row. A row whose target is
    skipped is skipped too, so this repeats until nothing changes."""
    changed = True
    while changed:
        changed = False
        for tab in found.spec.tabs.values():
            for row in found.ok(tab.name):
                for column in tab.columns:
                    value = row.get(column.key)
                    if value is None:
                        continue
                    if column.kind == "Source row key":
                        target_tab = "Sources"
                    elif column.kind == "Row key from another tab":
                        target_tab = column.list_name or ""
                    else:
                        continue
                    if found.by_key(target_tab, value) is None:
                        exists = any(r.key == value for r in found.rows.get(target_tab, []))
                        reason = "is skipped" if exists else "does not exist"
                        message = f"{value} on the {target_tab} tab {reason}"
                        if _blocking(found.spec.tabs[tab.name], column.key) or column.required:
                            found.skip(row, message, column.key)
                            changed = True
                            break
                        if column.key in OWN_SOURCES:
                            # Without its source the value would be credited to the wrong one.
                            cited = OWN_SOURCES[column.key]
                            if row.get(cited):
                                name = OWN_SOURCE_NAMES[column.key]
                                message = f"{message}; the {name} is left out"
                            row.values[cited] = None
                            found.add("warn", tab.name, row.number, message, column.key)
                            row.values[column.key] = None
                            continue
                        found.add(
                            "warn", tab.name, row.number, f"{message}; link left out", column.key
                        )
                        row.values[column.key] = None


# ---------------------------------------------------------------- duplicates in the file


def _norm(value: Any) -> Any:
    if isinstance(value, str):
        return text.normalise_key(text.person_name(value))
    if isinstance(value, list):
        return tuple(value)
    return value


NATURAL_KEYS: dict[str, Callable[[Row], tuple[Any, ...]]] = {
    "Sources": lambda r: (r.get("url"), _norm(r.get("title"))),
    "Seats": lambda r: (r.get("seat_type"), r.get("eci_number"), r.get("delimitation_year")),
    "Local bodies": lambda r: (r.get("body_type"), r.get("lgd_code")),
    "Wards": lambda r: (
        _norm(r.get("local_body")),
        r.get("delimitation_year"),
        r.get("ward_number"),
    ),
    "Seat and ward overlap": lambda r: (
        _norm(r.get("local_body")),
        r.get("ward_number"),
        _norm(r.get("assembly_seat")),
    ),
    "Ward sabha visits": lambda r: (
        _norm(r.get("local_body")),
        r.get("ward_number"),
        r.get("visited_on"),
        _norm(r.get("observation")),
    ),
    "Representatives": lambda r: (
        r.get("post"),
        _norm(r.get("place")),
        r.get("ward_number"),
        r.get("start_on"),
        _norm(r.get("portfolio")),
    ),
    "House terms": lambda r: (r.get("body"), _norm(r.get("local_body")), r.get("start_on")),
    "Committee roles": lambda r: (
        r.get("office_holder_ref"),
        r.get("committee"),
        r.get("role"),
        r.get("start_on"),
    ),
    "Profile links": lambda r: (r.get("office_holder_ref"), r.get("url")),
    "Elections": lambda r: (_norm(r.get("election")),),
    "Seat results": lambda r: (
        _norm(r.get("election")),
        _norm(r.get("seat")),
        r.get("ward_number"),
    ),
    "Candidates": lambda r: (r.get("contest_ref"), _norm(r.get("ballot_name_en"))),
    "Affidavits": lambda r: (
        _norm(r.get("election")),
        _norm(r.get("seat")),
        r.get("ward_number"),
        _norm(r.get("name_in_declaration")),
        r.get("filed_on"),
    ),
    "Education": lambda r: (r.get("declaration_ref"), _norm(r.get("qualification")), r.get("year")),
    "Assets": lambda r: (r.get("declaration_ref"), _norm(r.get("line_key")), r.get("owner")),
    "Liabilities": lambda r: (r.get("declaration_ref"), _norm(r.get("line_key")), r.get("owner")),
    # Without a readable number each row is its own case.
    "Criminal cases": lambda r: (r.get("declaration_ref"), _norm(r.get("case_number")) or r.key),
    "Case status checks": lambda r: (r.get("case_ref"), r.get("checked_on")),
    "Works": lambda r: (
        _norm(r.get("fund_scheme")),
        r.get("sanction_fy"),
        _norm(r.get("assembly_seat")),
        _norm(r.get("order_reference")),
        _norm(r.get("title_en")),  # one order may sanction several works
    ),
    # An order number names one step; without one, each row is its own step. Two amounts under
    # one order on one day are two payments (say, to the contractor and for tax).
    "Work money": lambda r: (
        r.get("project_ref"),
        r.get("event_type"),
        r.get("event_on"),
        _norm(r.get("order_reference")) or r.key,
        r.get("amount"),
    ),
    "Site checks": lambda r: (r.get("project_ref"), r.get("checked_on")),
    "Fund totals": lambda r: (
        _norm(r.get("recipient")),
        _norm(r.get("fund_scheme")),
        r.get("fy"),
        r.get("as_of"),
    ),
    "Loans": lambda r: (
        _norm(r.get("local_body")),
        _norm(r.get("agreement_reference"))
        or (_norm(r.get("lender")), _norm(r.get("purpose")), r.get("start_on")),
    ),
    "State debt": lambda r: (r.get("fy"), r.get("measure"), r.get("as_of")),
    "Manifestos": lambda r: (
        _norm(r.get("issuer")),
        _norm(r.get("election")),
        _norm(r.get("scope_place")),
        r.get("language"),
    ),
    "Promises": lambda r: (r.get("manifesto_ref"), r.get("sequence_no")),
    "Promise places": lambda r: (r.get("promise_ref"), _norm(r.get("place"))),
    "Evidence links": lambda r: (
        r.get("promise_ref"),
        r.get("event_type"),
        r.get("event_on"),
        r.get("source_ref"),
        _norm(r.get("project")),  # one order may name several works of a promise
    ),
    "Government claims": lambda r: (
        r.get("subject_type"),
        _norm(r.get("subject")),
        _norm(r.get("statement_original")),
        r.get("issued_on"),
    ),
    "RTI requests": lambda r: (
        _norm(r.get("place")),
        _norm(r.get("office")),
        r.get("topic"),
        r.get("filed_on"),
    ),
    "RTI replies": lambda r: (r.get("request_ref"), r.get("source_ref")),
    "Coverage": lambda r: (_norm(r.get("place")), r.get("dataset")),
    "Parties": lambda r: (_norm(r.get("short_name")),),
    "Alliances": lambda r: (_norm(r.get("short_name")),),
    "Alliance members": lambda r: (_norm(r.get("front")), _norm(r.get("party")), r.get("from_on")),
    "Fund schemes": lambda r: (_norm(r.get("scheme_code")),),
    "Organisations": lambda r: (_norm(r.get("name_en")),),
    "Photos": lambda r: (r.get("subject_type"), _norm(r.get("subject")), r.get("image_role")),
}


def is_another_case(row: Row, first: Row) -> bool:
    """True when two lines with one case number name different police stations or courts.

    Each station and court numbers its own cases, so FIR 98/2019 at two stations is two cases.
    A line that leaves the station or court out is taken as the same case: one case is often
    listed as pending and again as a conviction.
    """
    return any(
        row.get(field) and first.get(field) and _norm(row.get(field)) != _norm(first.get(field))
        for field in ("police_station", "court")
    )


def _check_duplicates(found: Collection) -> None:
    """The same thing twice in one file: the later row is skipped (one record per thing)."""
    for tab, key_of in NATURAL_KEYS.items():
        seen: dict[tuple[Any, ...], list[Row]] = {}
        for row in found.ok(tab):
            earlier = seen.setdefault(key_of(row), [])
            same = next(
                (r for r in earlier if tab != "Criminal cases" or not is_another_case(row, r)),
                None,
            )
            if same is not None:
                found.skip(row, f"same as row {same.number} ({same.key}); loaded once")
            else:
                earlier.append(row)


# ---------------------------------------------------------------- consistency


_DATE_PAIRS = (
    ("start_on", "end_on"),
    ("poll_on", "count_on"),
    ("period_from", "period_to"),
    ("from_on", "to_on"),
)


def _check_consistency(found: Collection) -> None:
    today = date.today()
    for tab in found.spec.tabs:
        for row in found.ok(tab):
            for early, late in _DATE_PAIRS:
                a, b = row.get(early), row.get(late)
                if isinstance(a, date) and isinstance(b, date) and b < a:
                    found.skip(row, f"{late} {b} is before {early} {a}")
            for key in ("document_on", "visited_on", "checked_on", "event_on", "as_of", "filed_on"):
                when = row.get(key)
                if isinstance(when, date) and when > today:
                    found.add("warn", tab, row.number, f"{key} {when} is in the future", key)
            age = row.get("age")
            if isinstance(age, int) and not 18 <= age <= 120:
                found.add("warn", tab, row.number, f"age {age} is not plausible; left out", "age")
                row.values["age"] = None
            born = row.get(birth_date.FIELD)
            if isinstance(born, date) and (wrong := birth_date.problem(born)):
                # The date itself is private: the message never repeats it.
                message = f"the date of birth {wrong}; left out"
                found.add("warn", tab, row.number, message, birth_date.FIELD)
                row.values[birth_date.FIELD] = None

    for row in found.ok("Representatives"):
        post = row.get("post")
        if post in WARD_POST_CODES and row.get("ward_number") is None:
            found.skip(row, "a ward member or councillor needs the ward number", "ward_number")
        if post == "minister" and not row.get("portfolio"):
            found.add("warn", row.tab, row.number, "a minister's portfolio is empty", "portfolio")

    votes_by_contest: dict[str, int] = defaultdict(int)
    for row in found.ok("Candidates"):
        evm, postal, stated = (
            row.get("votes_evm"),
            row.get("votes_postal"),
            row.get("stated_votes_total"),
        )
        if evm is not None and postal is not None:
            votes_by_contest[row.get("contest_ref")] += evm + postal
            if stated is not None and stated != evm + postal:
                found.add(
                    "warn",
                    row.tab,
                    row.number,
                    f"EVM {evm} + postal {postal} = {evm + postal}, but the stated total is "
                    f"{stated}",
                    "stated_votes_total",
                )
    for row in found.ok("Seat results"):
        stated = row.get("stated_total_polled")
        counted = votes_by_contest.get(row.key)
        if stated is None or counted is None:
            continue
        nota, rejected = row.get("nota_votes") or 0, row.get("rejected_votes") or 0
        if stated not in (counted + nota, counted + nota + rejected):
            found.add(
                "warn",
                row.tab,
                row.number,
                f"candidates' votes {counted} + NOTA {nota} (+ rejected {rejected}) do not "
                f"match the stated total polled {stated}",
                "stated_total_polled",
            )
        electors = row.get("electors")
        if electors is not None and stated > electors:
            found.add("warn", row.tab, row.number, "more votes polled than electors", "electors")
    for row in found.ok("Seat results"):
        if not any(c.get("contest_ref") == row.key for c in found.ok("Candidates")):
            found.add("info", row.tab, row.number, "no candidate rows point at this result")

    for row in found.ok("Fund totals"):
        amounts = [row.get(k) for k in ("allocated", "sanctioned", "released", "spent")]
        if all(a is None for a in amounts):
            found.skip(row, "fill at least one amount")
            continue
        released, spent = row.get("released"), row.get("spent")
        if released is not None and spent is not None and spent > released:
            found.add("warn", row.tab, row.number, "spent is more than released", "spent")
    for row in found.ok("Loans"):
        borrowed, outstanding = row.get("borrowed"), row.get("outstanding")
        if borrowed is not None and outstanding is not None and outstanding > borrowed:
            found.add(
                "warn", row.tab, row.number, "outstanding is more than borrowed", "outstanding"
            )
    for row in found.ok("Work money"):
        if row.get("amount") is None and row.get("event_type") not in (
            "stop_order",
            "completion_certificate",
            "utilisation_certificate",
            "cancellation",
            "work_order",
            COMPLETION_REPORT,
        ):
            found.add("warn", row.tab, row.number, "a money step without an amount", "amount")
    for row in found.ok("Promises"):
        if row.get("target_quantity") is not None and row.get("target_unit") is None:
            found.add(
                "warn", row.tab, row.number, "a target quantity needs its unit", "target_unit"
            )


__all__ = ["LEVELS", "Collection", "Issue", "Row", "read_collection"]
