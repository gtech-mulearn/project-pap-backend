"""Parse one cell by the kind its column has in the template's Column guide.

Every parser returns (value, problem). A problem means the cell is unusable; the reader
then treats it as empty, so a required column makes the row skip and an optional one is
dropped with a warning.
"""

from __future__ import annotations

import re
from datetime import datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
from typing import Any

from pap.ingest import text
from pap.ingest.collection.constants import DATA_LISTS, SCRIPT_RANGES, SHEET_UTC_OFFSET_MINUTES
from pap.ingest.collection.spec import Column, Spec

Parsed = tuple[Any, str | None]
_LATIN = re.compile(r"[A-Za-z]")
_URL = re.compile(r"https?://[^\s]+")
_TRUE_WORDS = frozenset({"true", "yes", "y", "1"})
_FALSE_WORDS = frozenset({"false", "no", "n", "0"})
_SHEET_ZONE = timezone(timedelta(minutes=SHEET_UTC_OFFSET_MINUTES))


def tick(value: Any) -> Parsed:
    """A tick box: TRUE/FALSE as the sheet exports it, or yes/no typed by hand."""
    if isinstance(value, bool):
        return value, None
    word = str(value).strip().lower()
    if word in _TRUE_WORDS:
        return True, None
    if word in _FALSE_WORDS:
        return False, None
    return None, f"expected a tick (TRUE or FALSE), got {value!r}"


def date_time(value: Any) -> Parsed:
    """A moment, e.g. 2026-12-16T10:30:00+05:30; with no offset it is India time."""
    if isinstance(value, datetime):
        moment = value
    else:
        try:
            moment = datetime.fromisoformat(str(value).strip().replace(" ", "T", 1))
        except ValueError:
            return None, f"expected a date and time like 2026-12-16T10:30:00+05:30, got {value!r}"
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=_SHEET_ZONE)
    return moment, None


def local_script_problem(value: str, language: str) -> str | None:
    """A local-language cell must be in the language's own script, with no Latin letters."""
    if _LATIN.search(value):
        return f"has English letters; write it in the {language} script only"
    low, high = SCRIPT_RANGES.get(language, ("", ""))
    if low and not any(low <= ch <= high for ch in value):
        return f"has no {language} script letters"
    return None


def english_problem(value: str) -> str | None:
    """An English cell (`name_en`, `title_en` ...) needs English letters. A name typed there in
    its own script would be stored as English and give its page no address of its own."""
    local = any(low <= ch <= high for low, high in SCRIPT_RANGES.values() for ch in value)
    if local and not _LATIN.search(value):
        return f"{value!r} has no English letters; write it in English letters here"
    return None


def _number(value: Any) -> Decimal | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return Decimal(repr(value)) if isinstance(value, float) else Decimal(value)
    if isinstance(value, str):
        try:
            return Decimal(value.replace(",", ""))
        except InvalidOperation:
            return None
    return None


def parse(column: Column, value: Any, spec: Spec, language: str) -> Parsed:
    if value is None:
        return None, None
    kind = column.kind
    if kind in ("Row key", "Source row key", "Row key from another tab"):
        return str(value).strip(), None
    if kind in ("Text", "Text (private)"):
        problem = english_problem(str(value)) if column.key.endswith("_en") else None
        return str(value), problem
    if kind == "Text in the local language":
        return str(value), local_script_problem(str(value), language)
    if kind == "Web link":
        link = str(value).strip()
        if not _URL.fullmatch(link):
            return None, f"expected a full web link starting with https://, got {value!r}"
        return link, None
    if kind in ("Date", "Date (private)"):
        return text.as_date(value)
    if kind == "Date and time":
        return date_time(value)
    if kind == "Tick box":
        return tick(value)
    if kind == "Year":
        year, problem = text.whole_number(value, minimum=1900)
        if problem is None and year is not None and year > 2100:
            return None, f"expected a year, got {value!r}"
        return year, problem
    if kind == "Whole number":
        return text.whole_number(value)
    if kind == "Rupees":
        return text.paise(value)
    if kind in ("Number", "Percent (0-100)"):
        number = _number(value)
        if number is None or number < 0:
            return None, f"expected a number in figures, got {value!r}"
        if kind.startswith("Percent") and number > 100:
            return None, f"a percentage is between 0 and 100, got {value!r}"
        return (int(number) if number == number.to_integral_value() else float(number)), None
    if kind == "Numbers, comma separated":
        numbers: list[int] = []
        for part in re.split(r"[,;]", str(value)):
            whole, problem = text.whole_number(part.strip() or None, minimum=1)
            if problem:
                return None, f"expected numbers separated by commas, got {value!r}"
            if whole is not None:
                numbers.append(whole)
        return sorted(set(numbers)), None
    if kind.startswith("Pick from list"):
        if column.list_name in DATA_LISTS:
            return str(value).strip(), None  # resolved against the database later
        code = spec.code(column.list_name or "", value)
        if code is None:
            return None, f"{value!r} is not in the {column.list_name} list"
        if column.list_name == "yes_no":
            return code == "yes", None
        if column.list_name == "fy":
            return int(code), None
        return code, None
    return None, f"unknown column kind {kind!r}"
