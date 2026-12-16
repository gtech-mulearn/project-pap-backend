"""Check one value sent to the edit API against its field (pap/staff/registry.py).

Every check here is also what the loaders enforce, so a value typed in the console and a
value loaded from the sheet are held to the same rules:

- text: no phone numbers or emails (text.personal_data_error); a Malayalam field is in
  Malayalam script with no Latin letters, an English field has no Indic letters;
- dates are ISO (YYYY-MM-DD); money is whole paise in figures, never "35 lakh" or negative;
- codes come from the template's pick list or the codes already stored for the field.

`check(field, value, known)` returns (stored value, problem); a problem means refuse.
References (REF) are returned as sent: the edit service resolves them against the database.
"""

from __future__ import annotations

import math
import re
from datetime import date
from typing import Any

from pap.ingest import text
from pap.ingest.collection.constants import SCRIPT_RANGES
from pap.ingest.collection.spec import load_spec
from pap.staff import registry as r

MAX_TEXT = 4000  # promise texts are long; names are short but share the limit
MAX_PLAIN = 500
MAX_URL = 2000
_URL = re.compile(r"https?://[^\s<>\"]+")
_SPACES = re.compile(r"\s+")
_ISO_DATE = re.compile(r"\d{4}-\d{2}-\d{2}")

Checked = tuple[Any, str | None]


def _indic(value: str) -> bool:
    return any(low <= ch <= high for low, high in SCRIPT_RANGES.values() for ch in value)


def tidy(value: str) -> str:
    """Trim and collapse runs of spaces (a pasted value often carries both)."""
    return _SPACES.sub(" ", value).strip()


def allowed_codes(field: r.Field, known: set[str] | frozenset[str] = frozenset()) -> set[str]:
    """Codes accepted for a CODE field: its fixed codes, its template list, and the codes
    already stored for it (older loaders wrote some before the template existed)."""
    codes = set(field.codes) | set(known)
    if field.list_name:
        codes |= set(load_spec().lists.get(field.list_name, {}).values())
    return codes


def check(field: r.Field, value: Any, known: set[str] | frozenset[str] = frozenset()) -> Checked:
    if field.normalise is not None and value is not None:
        value = field.normalise(value)
    kind = field.type
    if kind in (r.TEXT, r.PLAIN):
        return _text(field, value)
    if kind == r.DATE:
        if not isinstance(value, str) or not _ISO_DATE.fullmatch(value):
            return None, f"expected a date as YYYY-MM-DD, got {value!r}"
        try:
            return date.fromisoformat(value).isoformat(), None
        except ValueError:
            return None, f"{value!r} is not a real date"
    if kind in (r.YEAR, r.WHOLE, r.PAISE):
        if isinstance(value, bool) or not isinstance(value, int):
            hint = " (whole paise in figures, e.g. 3500000000 for 3.5 crore rupees)"
            return None, f"expected a whole number{hint if kind == r.PAISE else ''}, got {value!r}"
        if value < 0:
            return None, f"cannot be negative, got {value!r}"
        if kind == r.YEAR and not 1900 <= value <= 2100:
            return None, f"expected a year, got {value!r}"
        return value, None
    if kind == r.NUMBER:
        if isinstance(value, bool) or not isinstance(value, int | float):
            return None, f"expected a number in figures, got {value!r}"
        if not math.isfinite(value) or value < 0:
            return None, f"expected a number of 0 or more, got {value!r}"
        return value, None
    if kind == r.BOOL:
        if not isinstance(value, bool):
            return None, f"expected true or false, got {value!r}"
        return value, None
    if kind == r.URL:
        if not isinstance(value, str) or len(value) > MAX_URL or not _URL.fullmatch(value.strip()):
            return None, f"expected a full web link starting with https://, got {value!r}"
        return value.strip(), None
    if kind == r.CODE:
        return _code(field, value, known)
    if kind == r.REF:
        if not isinstance(value, str) or not value.strip():
            return None, f"expected the ID of a {' or '.join(field.targets)}, got {value!r}"
        return value.strip(), None
    return None, f"unknown field type {kind!r}"


def _text(field: r.Field, value: Any) -> Checked:
    if not isinstance(value, str):
        return None, f"expected text, got {value!r}"
    value = tidy(value)
    if not value:
        return None, "is empty; to remove a value, clear the field instead"
    if len(value) > (MAX_TEXT if field.type == r.TEXT else MAX_PLAIN):
        return None, "is too long"
    if problem := text.personal_data_error(value):
        return None, problem
    language = field.language
    if language == "ml":
        if problem := text.malayalam_error(value):
            return None, problem
    elif language == "en" and _indic(value):
        return None, "has Malayalam (or other Indian script) letters; write it in English letters"
    return value, None


def _code(field: r.Field, value: Any, known: set[str] | frozenset[str]) -> Checked:
    if not isinstance(value, str) or not value.strip():
        return None, f"expected a code, got {value!r}"
    allowed = allowed_codes(field, known)
    if value in allowed:
        return value, None
    if field.list_name:  # a label from the sheet ("Third gender") is accepted too
        code = load_spec().code(field.list_name, value)
        if code is not None and code in allowed:
            return code, None
    shown = ", ".join(sorted(allowed)[:40])
    return None, f"{value!r} is not an accepted code; use one of: {shown}"
