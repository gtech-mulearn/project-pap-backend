"""Turn an upload's report into plain words for the person uploading the sheet.

The checker and the loader describe each problem in a short technical message (see
pap/ingest/collection/reader.py). The upload screen needs more: where the problem is
(tab, row, column name, cell such as F7), what sort of problem it is, what happens to the
row because of it, and how to fix it. `explain` builds that from an `Upload` without
changing it, so the command line report and the database are untouched.

Severity, from worst to mildest:
    blocking   the file cannot be uploaded at all (nothing is saved)
    left_out   this row (or tab) will not be saved; the other rows still are
    warning    the row is saved, but something in it is missing or does not add up
    note       for your information only
"""

from __future__ import annotations

import re
from collections import Counter
from pathlib import Path
from typing import Any

import openpyxl  # type: ignore[import-untyped]
from openpyxl.utils import get_column_letter  # type: ignore[import-untyped]

from pap.ingest.collection.constants import ROW_KEYS
from pap.ingest.collection.reader import Collection, Issue
from pap.ingest.collection.upload import Upload

SEVERITY = {"reject": "blocking", "skip": "left_out", "warn": "warning", "info": "note"}
SEVERITY_ORDER = ("blocking", "left_out", "warning", "note")

# kind -> (heading shown to the user, how to fix it)
KINDS: dict[str, tuple[str, str]] = {
    "file": (
        "The file is not the v2 template",
        "Download the PAP v2 collection template again, copy your data into it, and keep "
        "the 'Start here' tab as it is.",
    ),
    "missing_tab": (
        "A tab is missing",
        "Use the v2 template as it is: do not delete or rename its tabs. If you had nothing "
        "for this tab, you can ignore this.",
    ),
    "extra_tab": (
        "A tab that is not in the template",
        "This tab is not read. If its data matters, move it into the matching template tab.",
    ),
    "missing_column": (
        "A column is missing",
        "Use the v2 template as it is: do not delete or rename the column names in row 2.",
    ),
    "extra_column": (
        "A column that is not in the template",
        "This column is not read. If its data matters, move it into the matching template column.",
    ),
    "missing_value": (
        "Missing information",
        "Fill in this cell from the source document, then check the file again.",
    ),
    "wrong_value": (
        "A value is not in the expected form",
        "Correct the value as the message says (for example pick it from the drop-down "
        "list, write the full date, or write the amount in figures), then check again.",
    ),
    "personal_data": (
        "Personal contact details",
        "Remove the phone number or email address. Personal contact details are never "
        "stored or shown.",
    ),
    "duplicate": (
        "The same record twice",
        "Delete the repeated row, or correct it if it is really a different record.",
    ),
    "broken_link": (
        "Points at a row that is missing or left out",
        "Check that the row key it names exists on that tab and that the row there has no "
        "problem of its own.",
    ),
    "inconsistent": (
        "Values that do not add up",
        "Check these values against the source document and correct the one that is wrong.",
    ),
    "not_recognised": (
        "Not found on the platform",
        "Check the spelling against the drop-down list, or add it first on its own tab "
        "(for example Local bodies, Elections, Fund schemes or Parties).",
    ),
    "conflict": (
        "Disagrees with what is already recorded",
        "Check the row against the earlier record. If the earlier record is wrong, ask an "
        "editor to correct it.",
    ),
    "not_stored": (
        "Checked, but not saved yet",
        "Nothing to do: the platform checks these rows but does not store them yet.",
    ),
    "empty_tab": ("A tab with no rows", "Nothing to do if you had nothing to add here."),
    "already_loaded": (
        "This file was uploaded before",
        "Nothing to do: uploading the same file again adds nothing new.",
    ),
    "version": (
        "A different template version",
        "Nothing to do now. Use the latest v2 template next time.",
    ),
    "safety_check": (
        "A safety check failed",
        "Nothing was saved. Send this report to the platform team; the file may hold a "
        "record that clashes with one already saved.",
    ),
    "other": ("Something to check", "Read the message and correct the row if needed."),
}

# Message wording -> kind, first match wins. Only for issues that carry no kind of their
# own (the loader's messages); the patterns follow the messages in reader.py and importer.py.
_PATTERNS: tuple[tuple[str, str], ...] = (
    (r"this exact file was loaded", "already_loaded"),
    (r"the loader's copy is", "version"),
    (r"checked but not stored", "not_stored"),
    (r"^no rows$", "empty_tab"),
    (r"tab is missing from the file", "missing_tab"),
    (r"tab is not part of the template", "extra_tab"),
    (r"column is missing|required column is missing", "missing_column"),
    (r"column is not in the template", "extra_column"),
    (r"contains (an email address|a phone number)", "personal_data"),
    (r"choose (your state|the local language) from the list \(got none\)", "missing_value"),
    (r"choose (your state|the local language)", "wrong_value"),
    (r"'start here' tab|template_id|template version", "file"),
    (r"only \.xlsx|larger than \d+ bytes|cannot open the workbook", "file"),
    (r"is also on row|same as row|has the same name as", "duplicate"),
    (r"on the [\w ]+ tab (is skipped|does not exist|was not stored)", "broken_link"),
    (r"source \S+ was not stored", "broken_link"),
    (r"already held by|already recorded as|the row names|now link-only", "conflict"),
    (r"not known|is not a works row key|no single candidate named", "not_recognised"),
    (r"no result is recorded", "not_recognised"),
    (r"is before|in the future|not plausible|do not match|but the stated total", "inconsistent"),
    (r"more votes polled|is more than", "inconsistent"),
    (
        r"empty|needs the|needs its|fill at least|without an amount|was not supplied|"
        r"no candidate rows",
        "missing_value",
    ),
    (
        r"expected|is not in the [\w ]+ list|english letters|script letters|"
        r"not an email address|percentage is between|must be 1 or more|cannot be stored yet|"
        r"only a local body or ward",
        "wrong_value",
    ),
)


def kind_of(issue: Issue) -> str:
    """What sort of problem an issue is: its own kind, else read from its wording."""
    own = getattr(issue, "kind", None)
    if own in KINDS:
        return str(own)
    message = issue.message.lower()
    for pattern, kind in _PATTERNS:
        if re.search(pattern, message):
            return kind
    return "file" if issue.level == "reject" else "other"


def _effect(severity: str, row: int | None, tab: str | None) -> str:
    if severity == "blocking":
        return "The whole file is refused. Nothing will be saved until this is fixed."
    if severity == "left_out":
        if row is None and tab:
            return f"No row of the {tab} tab will be saved. The other tabs still load."
        return "This row will not be saved. The other rows still are."
    if severity == "warning":
        return "The row is still saved; this value is left out or needs a second look."
    return "For your information. Nothing is left out."


def _sentence(message: str) -> str:
    message = message.strip()
    if not message:
        return message
    message = message[0].upper() + message[1:]
    return message if message.endswith((".", "?", "!")) else f"{message}."


def _header_positions(path: Path | None, tabs: set[str]) -> dict[str, dict[str, int]]:
    """tab -> column key -> 0-based position, read from row 2 of each named tab."""
    if path is None or not tabs or not path.is_file():
        return {}
    found: dict[str, dict[str, int]] = {}
    try:
        workbook = openpyxl.load_workbook(path, read_only=True, data_only=True)
    except Exception:
        return {}
    try:
        for name in tabs & set(workbook.sheetnames):
            for cells in workbook[name].iter_rows(
                min_row=ROW_KEYS, max_row=ROW_KEYS, values_only=True
            ):
                found[name] = {
                    str(v).strip(): i for i, v in enumerate(cells) if v not in (None, "")
                }
    finally:
        workbook.close()
    return found


class _Places:
    """Looks up a row's key, a column's name and its cell reference."""

    def __init__(self, found: Collection, path: Path | None) -> None:
        self.found = found
        tabs = {i.tab for i in found.issues if i.tab and i.column}
        self.positions = getattr(found, "positions", None) or _header_positions(path, tabs)
        self.row_keys = {
            (tab, row.number): row.key for tab, rows in found.rows.items() for row in rows
        }

    def column_label(self, tab: str | None, key: str | None) -> str | None:
        if not key:
            return None
        if key == "state":
            return "State"
        if key == "language":
            return "Local language"
        spec_tab = self.found.spec.tabs.get(tab or "")
        if spec_tab is not None:
            for column in spec_tab.columns:
                if column.key == key:
                    return column.label
        return key

    def cell(self, tab: str | None, row: int | None, key: str | None) -> str | None:
        position = self.positions.get(tab or "", {}).get(key or "")
        if position is None:
            return None
        letter = get_column_letter(position + 1)
        return f"{letter}{row}" if row is not None else f"column {letter}"


def _where(tab: str | None, row: int | None, label: str | None, cell: str | None) -> str:
    parts = [f"{tab} tab" if tab else "The file"]
    if row is not None:
        parts.append(f"row {row}")
    if label:
        parts.append(f"column '{label}'")
    text = ", ".join(parts)
    return f"{text} (cell {cell})" if cell and row is not None else text


def _item(issue: Issue, places: _Places) -> dict[str, Any]:
    severity = SEVERITY.get(issue.level, "note")
    kind = kind_of(issue)
    heading, fix = KINDS[kind]
    label = places.column_label(issue.tab, issue.column)
    cell = places.cell(issue.tab, issue.row, issue.column)
    return {
        "severity": severity,
        "kind": kind,
        "heading": heading,
        "tab": issue.tab,
        "row": issue.row,
        "row_key": places.row_keys.get((issue.tab or "", issue.row or 0)),
        "column": issue.column,
        "column_label": label,
        "cell": cell,
        "where": _where(issue.tab, issue.row, label, cell),
        "problem": _sentence(issue.message),
        "effect": _effect(severity, issue.row, issue.tab),
        "fix": fix,
    }


def _safety_items(result: Upload) -> list[dict[str, Any]]:
    """The after-upload checks (duplicates, hash chain, second pass) as blocking items."""
    heading, fix = KINDS["safety_check"]
    problems = [
        f"Saving this file would make a duplicate record: {d}." for d in result.new_duplicates
    ]
    problems += [f"The record history check failed: {c}." for c in result.chain_problems]
    if result.second_pass_added:
        grown = ", ".join(f"{k} +{v}" for k, v in sorted(result.second_pass_added.items()))
        problems.append(
            f"Uploading the same file a second time would add more records ({grown}); "
            "an upload must be safe to repeat."
        )
    return [
        {
            "severity": "blocking",
            "kind": "safety_check",
            "heading": heading,
            "tab": None,
            "row": None,
            "row_key": None,
            "column": None,
            "column_label": None,
            "cell": None,
            "where": "The whole upload",
            "problem": problem,
            "effect": "The whole upload was undone. Nothing was saved.",
            "fix": fix,
        }
        for problem in problems
    ]


def _tabs(result: Upload, items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    found = result.found
    names = [t for t in found.spec.tabs if found.rows.get(t)]
    names += sorted({i["tab"] for i in items if i["tab"] and i["tab"] not in names})
    by_tab: dict[str, Counter[str]] = {}
    for item in items:
        if item["tab"]:
            by_tab.setdefault(item["tab"], Counter())[item["severity"]] += 1
    summary = []
    for name in names:
        rows = found.rows.get(name, [])
        left_out = sum(1 for r in rows if r.skipped)
        counts = by_tab.get(name, Counter())
        summary.append(
            {
                "tab": name,
                "rows_read": len(rows),
                "rows_to_save": result.loaded.get(name, 0),
                "rows_left_out": left_out,
                "warnings": counts["warning"],
                "notes": counts["note"],
                "problems": counts["blocking"] + counts["left_out"],
            }
        )
    return summary


def _plural(count: int, word: str) -> str:
    return f"{count} {word}" if count == 1 else f"{count} {word}s"


def _headline(outcome: str, totals: dict[str, int]) -> str:
    saved = _plural(totals["rows_to_save"], "row")
    left = _plural(totals["rows_left_out"], "row")
    warns = _plural(totals["warnings"], "warning")
    if outcome == "rejected":
        return "This file cannot be uploaded. Fix the problems below and check it again."
    if outcome == "checks_failed":
        return "This file cannot be uploaded: a safety check failed. Nothing was saved."
    if outcome == "loaded":
        return f"Uploaded. {saved} saved, {left} left out, {warns}."
    if not totals["changes"]:
        return (
            "Nothing new to save: everything in this file is already saved or left out. "
            f"{warns.capitalize()} below."
        )
    return (
        f"Ready to upload: {saved} will be saved, {left} will be left out, and there are "
        f"{warns}. Read them, then confirm the upload."
    )


def explain(result: Upload, path: Path | None = None) -> dict[str, Any]:
    """The upload report in plain words, for the upload screen.

    `path` is the uploaded file, used to find each column's letter for cell references.
    """
    found = result.found
    places = _Places(found, path)
    items = _safety_items(result) + [_item(i, places) for i in found.issues]
    items.sort(key=lambda i: (SEVERITY_ORDER.index(i["severity"]), i["tab"] or "", i["row"] or 0))
    severities = Counter(i["severity"] for i in items)
    tabs = _tabs(result, items)
    totals = {
        "rows_read": sum(t["rows_read"] for t in tabs),
        "rows_to_save": sum(result.loaded.values()),
        "rows_left_out": sum(t["rows_left_out"] for t in tabs),
        "blocking": severities["blocking"],
        "left_out": severities["left_out"],
        "warnings": severities["warning"],
        "notes": severities["note"],
        # new records (people, places, works ...) and new stored rows (facts, links ...)
        "records_added": sum(v for k, v in result.added.items() if not k.startswith("rows in ")),
        "changes": sum(result.added.values()),
    }
    kinds = Counter(i["kind"] for i in items if i["severity"] != "note")
    return {
        "outcome": result.outcome,
        "headline": _headline(result.outcome, totals),
        "file": found.path.name,
        "sha256": found.sha256,
        "template_version": found.version,
        "state": found.state_code,
        "totals": totals,
        "problem_types": [
            {"kind": k, "heading": KINDS[k][0], "count": n} for k, n in kinds.most_common()
        ],
        "tabs": tabs,
        "issues": items,
        "will_add": result.added,
    }


__all__ = ["KINDS", "SEVERITY", "explain", "kind_of"]
