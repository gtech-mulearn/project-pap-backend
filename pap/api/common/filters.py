"""Shared query filters for the people-related endpoints: place, year, tenure, election type.

    ?place=<place id>            the place and everything inside or overlapping it;
                                 several places as a comma list (or a repeated param)
                                 match any of them (at most MAX_PLACES)
    ?year=2022                   everyone who held office at any point in 2022
    ?tenure=2025-2030            everyone whose term overlaps 2025 to 2030
    ?election_type=assembly      assembly | lok_sabha | local_body

`year` and `tenure` cannot be sent together. Without either, lists keep showing current
holders only (nothing changes for existing callers).

The period of a term comes from its `term_key`: a council key is already a range
("2025-2030"); an assembly or Lok Sabha key is the election year, and the term runs five
years from it (2021 -> 2021 to 2026). The importer does not record end dates, so dates
are not used. The parsing is plain functions so it can be tested without a database.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass

from django.db.models import QuerySet

from pap.db.models import ElectionCurrent, LegislatureTerm, OfficeTermCurrent
from pap.util.response import bad_request

TERM_YEARS = 5
MAX_PLACES = 20
YEAR_RE = re.compile(r"^\d{4}$")
TENURE_RE = re.compile(r"^(\d{4})-(\d{4})$")

# election_type -> LegislatureTerm.body_code (office terms)
BODY_BY_TYPE = {
    "assembly": "state_assembly",
    "lok_sabha": "lok_sabha",
    "local_body": "local_council",
}
# election_type -> prefix of ElectionCurrent.election_type_code, which keeps the ECI kind
# (ac-general -> ac_general, pc-general -> pc_general; a bye-election would be ac_bye...).
# No local body elections are loaded yet; "sec_" is the State Election Commission's.
ELECTION_CODE_PREFIX = {
    "assembly": "ac_",
    "lok_sabha": "pc_",
    "local_body": "sec_",
}
ELECTION_TYPES = tuple(BODY_BY_TYPE)


@dataclass(frozen=True)
class PeopleFilters:
    """What the reader asked for. `places` are place IDs (any of them matches; empty means
    no place filter). `period` is (first year, last year) or None."""

    places: tuple[str, ...] = ()
    period: tuple[int, int] | None = None
    election_type: str | None = None

    @property
    def wants_history(self) -> bool:
        """A period was asked for, so past terms must be listed too."""
        return self.period is not None


def parse_places(params: Mapping[str, str]) -> tuple[str, ...]:
    """Place IDs from `place`: a comma list, a repeated param, or both. Place IDs never
    contain a comma. Duplicates are dropped, order is kept; more than MAX_PLACES is a 400."""
    getlist = getattr(params, "getlist", None)
    raw = getlist("place") if getlist is not None else [params.get("place") or ""]
    places: list[str] = []
    for value in raw:
        for item in value.split(","):
            item = item.strip()
            if item and item not in places:
                places.append(item)
    if len(places) > MAX_PLACES:
        raise bad_request(f"place takes at most {MAX_PLACES} place IDs")
    return tuple(places)


def parse_filters(params: Mapping[str, str]) -> PeopleFilters:
    """Read and check the shared filters; a bad value raises a 400."""
    year, tenure = params.get("year"), params.get("tenure")
    if year and tenure:
        raise bad_request("send either year or tenure, not both")
    period: tuple[int, int] | None = None
    if year:
        if not YEAR_RE.match(year):
            raise bad_request("year must be four digits, for example 2022")
        period = (int(year), int(year))
    elif tenure:
        match = TENURE_RE.match(tenure)
        if not match or int(match[1]) > int(match[2]):
            raise bad_request("tenure must look like 2025-2030 (first year, then last year)")
        period = (int(match[1]), int(match[2]))
    election_type = params.get("election_type")
    if election_type and election_type not in ELECTION_TYPES:
        raise bad_request(f"election_type must be one of: {', '.join(ELECTION_TYPES)}")
    return PeopleFilters(parse_places(params), period, election_type or None)


def term_period(term_key: str) -> tuple[int, int] | None:
    """First and last year of a term from its key, or None when the key is not a year."""
    match = TENURE_RE.match(term_key)
    if match:
        return int(match[1]), int(match[2])
    if YEAR_RE.match(term_key):
        return int(term_key), int(term_key) + TERM_YEARS
    return None


def keys_overlapping(term_keys: Iterable[str], period: tuple[int, int]) -> list[str]:
    """The term keys whose years overlap the asked period."""
    first, last = period
    out: list[str] = []
    for key in term_keys:
        years = term_period(key)
        if years and years[0] <= last and years[1] >= first:
            out.append(key)
    return out


def filter_terms(
    rows: QuerySet[OfficeTermCurrent], f: PeopleFilters
) -> QuerySet[OfficeTermCurrent]:
    """Narrow office terms by period and election type (place is handled by each caller,
    because each endpoint scopes places in its own way)."""
    if f.period is not None:
        keys = keys_overlapping(
            LegislatureTerm.objects.values_list("term_key", flat=True).distinct(), f.period
        )
        rows = rows.filter(legislature_term__legislature_term__term_key__in=keys)
    if f.election_type:
        rows = rows.filter(
            legislature_term__legislature_term__body_code=BODY_BY_TYPE[f.election_type]
        )
    return rows


def filter_elections(
    rows: QuerySet[ElectionCurrent], f: PeopleFilters
) -> QuerySet[ElectionCurrent]:
    """Narrow elections by election type and by year (an election counts when it was held in,
    or its term overlaps, the asked period; only the election year is known, so it is that)."""
    if f.election_type:
        rows = rows.filter(election_type_code__startswith=ELECTION_CODE_PREFIX[f.election_type])
    if f.period is not None:
        rows = rows.filter(election_year__gte=f.period[0], election_year__lte=f.period[1])
    return rows
