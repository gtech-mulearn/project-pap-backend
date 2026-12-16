"""What staff may edit: every record kind, its editable fields and their value types.

The console's forms come from this list (GET /staff/v1/kinds) and every write is checked
against it (pap/staff/checks.py). A field that is not listed can never be written through the
edit API: statuses and totals (computed, rules 5 and 6), public IDs and the keys inside
them (ward number, LGD code, seat number: IDs never change), hashes, and the `withdrawn`
flag (only DELETE and restore write it).

Value checks share the collection template's pick lists (pap/ingest/reference/
collection_v2.json), so the sheet and the console accept the same codes.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

# Value types.
TEXT = "text"  # one language of a text map; the language is the key's suffix (name.en)
PLAIN = "plain"  # text with no language (a case number, an order reference)
DATE = "date"  # ISO date, YYYY-MM-DD
YEAR = "year"
WHOLE = "whole"  # whole number, 0 or more
PAISE = "paise"  # money as whole paise (never "35 lakh", never negative)
NUMBER = "number"  # a figure, 0 or more
BOOL = "bool"
URL = "url"  # http(s) link
CODE = "code"  # one code from a pick list
REF = "ref"  # the public ID of another record

TYPES = (TEXT, PLAIN, DATE, YEAR, WHOLE, PAISE, NUMBER, BOOL, URL, CODE, REF)


@dataclass(frozen=True)
class Field:
    key: str
    type: str
    label: str
    required: bool = False
    # CODE: the template pick list, and/or fixed codes when the template has none.
    list_name: str | None = None
    codes: tuple[str, ...] = ()
    # REF: the record kinds (entity types) the value may name.
    targets: tuple[str, ...] = ()
    # Tidy a value before it is checked and stored (for example a person's name).
    normalise: Callable[[Any], Any] | None = None

    @property
    def language(self) -> str | None:
        """The BCP 47 tag of a TEXT field (`name.ml` -> `ml`)."""
        if self.type != TEXT:
            return None
        return self.key.partition(".")[2] or None

    def describe(self) -> dict[str, Any]:
        out: dict[str, Any] = {
            "key": self.key,
            "type": self.type,
            "label": self.label,
            "required": self.required,
        }
        if self.language:
            out["language"] = self.language
        if self.type == CODE:
            out["list"] = self.list_name
        if self.type == REF:
            out["targets"] = list(self.targets)
        return out


# A rule over a record's values after an edit: returns problems as (field, message).
Rule = Callable[[dict[str, Any]], list[tuple[str, str]]]


@dataclass(frozen=True)
class Dependent:
    """Records that stay attached to this kind through an identity column (not a claim).

    `query` takes the record's entity ID and returns the IDs of the attached records."""

    kind: str
    query: str
    label: str


@dataclass(frozen=True)
class Kind:
    code: str  # the entity type
    label: str
    fields: tuple[Field, ...]
    projection: str | None = None  # the *_current table rebuilt after an edit
    dependents: tuple[Dependent, ...] = ()
    # The records this one hangs under (it cannot be restored while one is withdrawn).
    parents_query: str | None = None
    rules: tuple[Rule, ...] = ()
    # Text shown in lists: the field whose value names the record.
    title_field: str | None = None
    extra: dict[str, Any] = field(default_factory=dict)

    def field(self, key: str) -> Field | None:
        return next((f for f in self.fields if f.key == key), None)

    def describe(self) -> dict[str, Any]:
        return {
            "kind": self.code,
            "label": self.label,
            "fields": [f.describe() for f in self.fields],
            "can_create": False,
        }


def end_not_before_start(start: str, end: str) -> Rule:
    def rule(values: dict[str, Any]) -> list[tuple[str, str]]:
        first, last = values.get(start), values.get(end)
        if first and last and str(last) < str(first):
            return [(end, f"{end} ({last}) is before {start} ({first})")]
        return []

    return rule


KINDS: dict[str, Kind] = {}


def register(kind: Kind) -> Kind:
    KINDS[kind.code] = kind
    return kind


def kind_of(code: str) -> Kind | None:
    return KINDS.get(code)


# ---------------------------------------------------------------- people

HONORIFICS = ("Adv.", "Dr.", "Prof.", "Shri", "Smt.")

register(
    Kind(
        code="person",
        label="Person",
        projection="person_current",
        title_field="name.en",
        fields=(
            Field("name.en", TEXT, "Name (English)", required=True),
            Field("name.ml", TEXT, "Name (Malayalam)"),
            Field("honorific", CODE, "Title", codes=HONORIFICS),
            Field("gender_code", CODE, "Gender", list_name="gender"),
        ),
    )
)
