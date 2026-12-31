"""The date of birth of an MP or MLA (owner decision, 31 Dec 2026).

One exception to the privacy rule, with three limits that the sheet loader and the staff
edit form both apply through this module:

- only for a person who holds or held an MP or MLA seat;
- only from that person's own affidavit (Form 26), never from another document;
- staff only, until the owner decides to publish it: a claim of this field is never
  publishable (Ledger._append), so it reaches no public page, change log or open data
  release, whatever its source allows.
"""

from __future__ import annotations

from datetime import date
from typing import Any, Protocol
from uuid import UUID

from django.utils import timezone

FIELD = "birth_date"
SEAT_ROLES = ("mp", "mla")
AFFIDAVIT_TYPE = "affidavit_form_26"
MIN_AGE = 18
MAX_AGE = 120

# The person and every ID merged into them: a merge leaves their old rows in place.
_FAMILY = (
    "(SELECT %s::uuid UNION SELECT retired_person_id FROM person_redirect "
    "WHERE target_person_id = %s::uuid)"
)
_LIVE = (
    "NOT coalesce((SELECT w.value = 'true'::jsonb FROM claim w WHERE w.entity_id = {row}.id "
    "AND w.field_key = 'withdrawn' ORDER BY w.valid_from DESC, w.chain_seq DESC LIMIT 1), false)"
)
_SEAT = (
    "SELECT 1 FROM office_term t JOIN post p ON p.id = t.post_id "  # noqa: S608 - constants only
    f"WHERE t.person_id IN {_FAMILY} AND p.role_code = ANY(%s) AND {_LIVE.format(row='t')} LIMIT 1"
)
_AFFIDAVIT = (
    "SELECT 1 FROM candidacy k JOIN affidavit a ON a.candidacy_id = k.id "  # noqa: S608 - constants only
    "JOIN claim c ON c.entity_id = a.id AND c.state_code = a.state_code "
    "JOIN source_record r ON r.id = c.source_record_id "
    f"WHERE k.person_id IN {_FAMILY} AND c.source_record_id = %s "
    f"AND r.record_type_code = %s AND {_LIVE.format(row='a')} AND {_LIVE.format(row='k')} LIMIT 1"
)


class Reader(Protocol):
    def fetchone(self, query: str, params: tuple[Any, ...]) -> Any: ...


def holds_seat(ledger: Reader, person_id: UUID) -> bool:
    """The person holds, or held, an MP or MLA seat."""
    return ledger.fetchone(_SEAT, (person_id, person_id, list(SEAT_ROLES))) is not None


def is_own_affidavit(ledger: Reader, person_id: UUID, source_id: UUID) -> bool:
    """The source is the document of an affidavit this person filed."""
    params = (person_id, person_id, source_id, AFFIDAVIT_TYPE)
    return ledger.fetchone(_AFFIDAVIT, params) is not None


def problem(born: date) -> str | None:
    """Why a date cannot be a member's date of birth, or None."""
    today = timezone.localdate()
    age = today.year - born.year - ((today.month, today.day) < (born.month, born.day))
    if born > today:
        return "is in the future"
    if not MIN_AGE <= age <= MAX_AGE:
        return f"gives an age of {age}, which is not plausible"
    return None
