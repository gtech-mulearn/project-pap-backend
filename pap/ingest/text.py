"""Cell checks and normalisation shared by every workbook sheet.

Each check returns an error message (str) or None, so the reader can collect every problem
in the file before deciding to reject it.
"""

from __future__ import annotations

import re
import unicodedata
from datetime import date, datetime
from decimal import Decimal
from typing import Any

# Malayalam block U+0D00..U+0D7F, plus the joiners used inside Malayalam words.
_MALAYALAM = re.compile(r"[ഀ-ൿ]")
_LATIN = re.compile(r"[A-Za-z]")
# Indian mobile numbers (optionally +91 / 0 prefixed) and email addresses: never stored.
_PHONE = re.compile(r"(?<![\d/])(?:\+?91[\s-]?|0)?[6-9]\d{4}[\s-]?\d{5}(?![\d/])")
_EMAIL = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
# PAN (ABCDE1234F) and Aadhaar written in its printed groups (1234 5678 9012): never stored.
_PAN = re.compile(r"(?<![A-Za-z0-9])[A-Z]{5}[0-9]{4}[A-Z](?![A-Za-z0-9])")
_AADHAAR = re.compile(r"(?<![\d])([2-9]\d{3}) (\d{4}) (\d{4})(?![\d])")
# Longer titles first; "Adv, Name" (comma) occurs in ECI candidate lists.
_HONORIFIC = re.compile(
    r"^(?:shri|smt|sri|kum|dr|advocate|adv|professor|prof)(?:[.,]\s*|\s+)", re.IGNORECASE
)


def clean(value: Any) -> Any:
    """Strip text and turn empty strings into None. Other types pass through."""
    if isinstance(value, str):
        value = unicodedata.normalize("NFC", value).strip()
        return value or None
    return value


def personal_data_error(value: Any) -> str | None:
    if not isinstance(value, str) or value.startswith(("http://", "https://")):
        return None
    if _EMAIL.search(value):
        return "contains an email address; personal contact details are never stored"
    if _PHONE.search(value):
        return "contains a phone number; personal contact details are never stored"
    if _PAN.search(value):
        return "contains a PAN number; identity numbers are never stored"
    if any(not _all_years(m.groups()) for m in _AADHAAR.finditer(value)):
        return "contains an Aadhaar number; identity numbers are never stored"
    return None


def _all_years(groups: tuple[str, ...]) -> bool:
    """Three years in a row ("2024 2025 2026") are not an Aadhaar number."""
    return all(1900 <= int(g) <= 2100 for g in groups)


def malayalam_error(value: str | None) -> str | None:
    if value is None:
        return None
    if _LATIN.search(value):
        return f"Malayalam column contains Latin letters: {value!r}"
    if not _MALAYALAM.search(value):
        return f"Malayalam column has no Malayalam text: {value!r}"
    return None


def whole_number(value: Any, *, minimum: int = 0) -> tuple[int | None, str | None]:
    """Whole numbers only: 3500000, never '35 lakh' or 35.5."""
    if value is None:
        return None, None
    if isinstance(value, bool):
        return None, f"expected a whole number, got {value!r}"
    if isinstance(value, int):
        number = value
    elif isinstance(value, float):
        if not value.is_integer():
            return None, f"expected a whole number, got {value!r}"
        number = int(value)
    elif isinstance(value, str) and re.fullmatch(r"\d+", value.replace(",", "")):
        number = int(value.replace(",", ""))
    else:
        return None, f"expected a whole number in figures (e.g. 3500000), got {value!r}"
    if number < minimum:
        return None, f"must be at least {minimum}, got {number}"
    return number, None


def paise(value: Any) -> tuple[int | None, str | None]:
    """A rupee amount in figures (164674770.11 or '1,64,674.50') as whole paise.

    Never '16.47 crore' or '35 lakh'; at most two decimals; never negative.
    """
    if value is None:
        return None, None
    if isinstance(value, bool):
        return None, f"expected a rupee amount in figures, got {value!r}"
    problem = f"expected a rupee amount in figures (e.g. 164674770.11), got {value!r}"
    if isinstance(value, str):
        raw = value.strip().replace(",", "")
        if not re.fullmatch(r"\d+(?:\.\d{1,2})?", raw):
            return None, problem
        return int(Decimal(raw) * 100), None
    if isinstance(value, int | float | Decimal):
        # A number cell may carry binary noise from a formula (1234.5600000000001) or be
        # printed with an exponent (1e+16): judge the value, not its printed form.
        amount = Decimal(str(value)) if isinstance(value, float) else Decimal(value)
        if not amount.is_finite() or amount < 0:
            return None, problem
        cents = amount.quantize(Decimal("0.01"))
        if abs(amount - cents) > Decimal("0.000001"):
            return None, f"at most two decimals (paise), got {value!r}"
        return int(cents * 100), None
    return None, problem


def as_date(value: Any) -> tuple[date | None, str | None]:
    if value is None:
        return None, None
    if isinstance(value, datetime):
        return value.date(), None
    if isinstance(value, date):
        return value, None
    if isinstance(value, str):
        for fmt in ("%Y-%m-%d", "%d-%m-%Y", "%d/%m/%Y"):
            try:
                return datetime.strptime(value, fmt).date(), None
            except ValueError:
                continue
    return None, f"expected a date (DD-MM-YYYY), got {value!r}"


def tidy_name(value: str) -> str:
    """A name with even spacing: "Mary ( Siji )" -> "Mary (Siji)", "N . Ravi" -> "N. Ravi".

    Only spaces change, never a letter."""
    value = re.sub(r"\s+", " ", value)
    value = re.sub(r"\(\s+", "(", value)
    return re.sub(r"\s+([).,])", r"\1", value).strip()


def person_name(value: str) -> str:
    """Name as written, without a leading courtesy title (Shri, Smt., Adv., Dr., Prof.)."""
    value = tidy_name(value)
    previous = None
    while previous != value:
        previous = value
        value = _HONORIFIC.sub("", value).strip()
    return value


def government_role(portfolio: str | None) -> str | None:
    """'chief_minister' or 'minister' when the roster's role text names a government office."""
    key = normalise_key(portfolio or "")
    if key.startswith("chief minister"):
        return "chief_minister"
    if key.startswith(("minister ", "minister of ", "minister for ")) or key == "minister":
        return "minister"
    return None


def normalise_key(value: str) -> str:
    """Lowercase ASCII-ish key for matching names and labels (not for display)."""
    folded = unicodedata.normalize("NFKD", value).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]+", " ", folded.lower()).strip()


def slugify(value: str) -> str:
    return normalise_key(value).replace(" ", "-") or "item"


def slug_of(name: str | None, public_id: str) -> str:
    """The name part of a page address. A name with no English letters gives the record's own
    ID, so two such records never share one address."""
    return (normalise_key(name or "") or normalise_key(public_id)).replace(" ", "-")


def code(value: str) -> str:
    """Vocabulary code: 'CPI(M)' -> 'cpi_m', 'Ward Member' -> 'ward_member'."""
    result = normalise_key(value).replace(" ", "_")
    if not result or not result[0].isalpha():
        result = "x_" + result
    return result


def page_locator(citation: str | None) -> dict[str, Any]:
    """Pages cited in a reference such as 'Form 20 AC 77 p. 10' or 'pp. 1 and 11-12'."""
    if not citation:
        return {}
    match = re.search(r"pp?\.\s*([\d\s,and-]+)", citation)
    if not match:
        return {"citation": citation}
    return {"pages": match.group(1).strip(" ,"), "citation": citation}
