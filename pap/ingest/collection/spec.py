"""The frozen collection template: tabs, columns, kinds and the fixed pick lists.

`build_spec` turns a blank template's Column guide and Lists tabs into the JSON stored in
reference/collection_v2.json; `load_spec` reads that JSON. The loader only ever uses the
stored copy, so a file cannot widen a list or drop a required column by editing its guide.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from functools import cache
from pathlib import Path
from typing import Any

import openpyxl  # type: ignore[import-untyped]

from pap.ingest import text
from pap.ingest.collection.constants import (
    DATA_LISTS,
    FIRST_DATA_ROW,
    GUIDE_TABS,
    SPEC_PATH,
    TEMPLATE_ID,
)


@dataclass(frozen=True)
class Column:
    key: str
    label: str
    required: bool
    kind: str
    list_name: str | None  # pick list, or the tab a row key points at

    @property
    def private(self) -> bool:
        return self.kind in ("Text (private)", "Date (private)")


@dataclass(frozen=True)
class Tab:
    name: str
    key_prefix: str
    columns: tuple[Column, ...]

    def column(self, key: str) -> Column:
        return next(c for c in self.columns if c.key == key)


@dataclass(frozen=True)
class Spec:
    template_id: str
    version: str
    tabs: dict[str, Tab]
    # list name -> normalised label or code -> stored code
    lists: dict[str, dict[str, str]] = field(default_factory=dict)

    def code(self, list_name: str, value: Any) -> str | None:
        """Stored code of a pick-list cell (its label, its code, or an accepted spelling)."""
        if value is None:
            return None
        return self.lists.get(list_name, {}).get(text.normalise_key(str(value)))


def _norm_label(value: Any) -> str:
    return text.normalise_key(str(value))


def build_spec(path: Path) -> dict[str, Any]:
    """The spec as JSON-ready data, from a blank (or filled) template."""
    workbook = openpyxl.load_workbook(path, read_only=True, data_only=True)
    try:
        start = [
            tuple(r) for r in workbook["Start here"].iter_rows(values_only=True) if r and any(r)
        ]
        meta = {
            r[1]: r[2] for r in start if len(r) > 2 and r[1] in ("template_id", "template_version")
        }
        if meta.get("template_id") != TEMPLATE_ID:
            raise ValueError(f"{path.name}: not a {TEMPLATE_ID} template")
        tabs: dict[str, dict[str, Any]] = {}
        for row in workbook["Column guide"].iter_rows(min_row=2, values_only=True):
            row = tuple(row)[:7]
            if not row or not row[0]:
                continue
            tab, label, required, kind, list_name, _help, key = row
            tabs.setdefault(tab, {"name": tab, "columns": []})["columns"].append(
                {
                    "key": key,
                    "label": label,
                    "required": required == "Yes",
                    "kind": kind,
                    "list_name": list_name,
                }
            )
        for name, tab in tabs.items():
            first = next(
                workbook[name].iter_rows(
                    min_row=FIRST_DATA_ROW, max_row=FIRST_DATA_ROW, values_only=True
                )
            )
            tab["key_prefix"] = str(first[0]).rsplit("-", 1)[0] if first and first[0] else ""
            # The guide does not list the row key column; every tab starts with it.
            tab["columns"].insert(
                0,
                {
                    "key": "row_ref",
                    "label": "Row key",
                    "required": True,
                    "kind": "Row key",
                    "list_name": None,
                },
            )
        lists: dict[str, dict[str, str]] = {}
        for row in workbook["Lists"].iter_rows(min_row=2, values_only=True):
            row = tuple(row)[:5]
            if not row or not row[0] or row[0] in DATA_LISTS:
                continue
            list_name, label, code, _state, aliases = row
            stored = str(code if code is not None else label)
            if list_name == "coverage_dataset":
                stored = text.code(stored)
            entries = lists.setdefault(list_name, {})
            for spelling in (label, code, *(str(aliases or "").split(";"))):
                if spelling not in (None, ""):
                    entries[_norm_label(spelling)] = stored
        missing = sorted(set(tabs) - {ws.title for ws in workbook.worksheets} - set(GUIDE_TABS))
        if missing:
            raise ValueError(f"tabs named in the Column guide are missing: {missing}")
    finally:
        workbook.close()
    return {
        "template_id": meta["template_id"],
        "version": str(meta["template_version"]),
        "tabs": list(tabs.values()),
        "lists": lists,
    }


@cache
def load_spec(path: Path = SPEC_PATH) -> Spec:
    data = json.loads(path.read_text(encoding="utf-8"))
    tabs = {
        t["name"]: Tab(t["name"], t["key_prefix"], tuple(Column(**c) for c in t["columns"]))
        for t in data["tabs"]
    }
    return Spec(data["template_id"], data["version"], tabs, data["lists"])
