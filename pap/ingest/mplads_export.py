"""Is a works report downloaded from the MPLADS portal (eSAKSHI) complete?

The portal can cut a long report: the download of 12 December 2026 held 2,000 rows, while its
"Grand Total" line counted many more (frontend issue #102). A complete report has row numbers
1, 2, 3 ... without a gap, and amounts that add up to its own "Grand Total".
"""

from __future__ import annotations

import io
import re
import warnings
import zipfile
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any

import openpyxl  # type: ignore[import-untyped]

MAX_BYTES = 25 * 1024 * 1024
STYLES = "xl/styles.xml"
# The portal writes a style sheet that openpyxl refuses. The check needs no styles.
PLAIN_STYLES = (
    '<?xml version="1.0" encoding="UTF-8"?>'
    '<styleSheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"/>'
)


class NotAReport(Exception):
    """The file is not a works report of the portal."""


@dataclass(frozen=True)
class Totals:
    rows: int
    added: Decimal
    stated: Decimal
    numbered: bool
    unreadable: int  # amounts that are not numbers; an empty one means nothing was paid yet

    @property
    def complete(self) -> bool:
        return self.rows > 0 and self.numbered and not self.unreadable and self.added == self.stated


def _rows(path: Path) -> list[tuple[Any, ...]]:
    plain = io.BytesIO()
    try:
        with zipfile.ZipFile(path) as source, zipfile.ZipFile(plain, "w") as target:
            if sum(part.file_size for part in source.infolist()) > MAX_BYTES:
                raise NotAReport("the file is too large")
            for part in source.infolist():
                content = PLAIN_STYLES if part.filename == STYLES else source.read(part)
                target.writestr(part.filename, content)
        with warnings.catch_warnings():
            warnings.simplefilter("ignore", UserWarning)  # "no stylesheet": on purpose
            sheet = openpyxl.load_workbook(plain, read_only=True, data_only=True).worksheets[0]
        sheet.reset_dimensions()
        return list(sheet.iter_rows(values_only=True))
    except (zipfile.BadZipFile, KeyError, IndexError, ValueError, TypeError) as error:
        raise NotAReport("not an .xlsx file that can be read") from error


def _number(value: Any) -> Decimal | None:
    try:
        number = Decimal(str(value).replace(",", "").strip())
    except InvalidOperation:
        return None
    return number if number.is_finite() else None


def check(path: Path) -> Totals:
    rows = [row for row in _rows(path) if any(cell not in (None, "") for cell in row)]
    if not rows or str(rows[-1][0]).strip().lower() != "grand total":
        raise NotAReport('the last line is not "Grand Total"')
    # The total can stand one column to the right of the amounts it adds up.
    stated = next((n for n in map(_number, reversed(rows[-1])) if n is not None), None)
    header = next((r for r in rows if sum(isinstance(c, str) and c != "" for c in r) > 3), ())
    amounts_at = [i for i, name in enumerate(header) if re.search("amount", str(name), re.I)]
    if stated is None or not amounts_at:
        raise NotAReport("no amount column or no total")
    column = amounts_at[-1]
    works = [row for row in rows[:-1] if _number(row[0]) is not None]
    written = [row[column] for row in works if column < len(row) and row[column] not in (None, "")]
    amounts = [_number(cell) for cell in written]
    return Totals(
        rows=len(works),
        added=sum((a for a in amounts if a is not None), Decimal(0)),
        stated=stated,
        numbered=[_number(row[0]) for row in works] == list(range(1, len(works) + 1)),
        unreadable=amounts.count(None),
    )
