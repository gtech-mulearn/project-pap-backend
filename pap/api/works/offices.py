"""Readable names of the offices that carry out works.

The MPLADS export writes a district authority as "ERNAKULAM(DISTRICT COLLECTOR ERNAKULAM_IDA)".
That is the export's way of writing "District Collector, Ernakulam", so the API shows the
readable name and keeps the source's wording beside it (`..._in_source`). Only this pattern,
with an office listed in OFFICES, is rewritten: any other name is shown as recorded, because
tidying it would be guessing. Nothing is stored, and a department's ID never depends on this.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from typing import Any

from pap.db.models import PlaceCurrent
from pap.shared.constants import PLACE_DISTRICT

# "<district>(<office> <district>_IDA)"; IDA is the scheme's implementing district authority.
EXPORT_NAME = re.compile(
    r"^\s*(?P<district>[^()]+?)\s*\(\s*(?P<office>[^()]+?)\s+(?P=district)\s*_\s*IDA\s*\)\s*$",
    re.IGNORECASE,
)
OFFICES = {"district collector": {"en": "District Collector", "ml": "ജില്ലാ കളക്ടർ"}}


def _parts(name: Any) -> tuple[str, dict[str, str]] | None:
    """The district as written and the office's names, when the name has the export's pattern."""
    text = name.get("en") if isinstance(name, dict) else None
    match = EXPORT_NAME.match(text) if isinstance(text, str) else None
    if match is None:
        return None
    office = OFFICES.get(" ".join(match["office"].split()).casefold())
    return (" ".join(match["district"].split()), office) if office else None


def district_names(names: Iterable[Any]) -> dict[str, dict[str, str]]:
    """The districts' names by lower-case English name; read only when a name needs them."""
    if not any(_parts(name) for name in names):
        return {}
    rows = PlaceCurrent.objects.filter(place_type_code=PLACE_DISTRICT).order_by("public_id")
    found: dict[str, dict[str, str]] = {}
    for name in rows.values_list("name", flat=True):
        if isinstance(name, dict) and name.get("en"):
            found.setdefault(name["en"].casefold(), name)
    return found


def readable(name: Any, districts: dict[str, dict[str, str]]) -> Any:
    """The name to show. A recorded Malayalam name always wins over a worked-out one, and none
    is worked out for a district whose Malayalam name is not on record."""
    parts = _parts(name)
    if parts is None:
        return name
    written, office = parts
    district = districts.get(written.casefold(), {})
    shown = {**name, "en": f"{office['en']}, {district.get('en') or written.title()}"}
    if not name.get("ml") and district.get("ml"):
        shown["ml"] = f"{office['ml']}, {district['ml']}"
    return shown
