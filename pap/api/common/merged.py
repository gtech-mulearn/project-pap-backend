"""Merged people: one person is shown once, whichever ID their records still carry.

A staff merge retires a duplicate person ID and points it at the person who was kept
(`person_redirect`, rebuilt from the active merges by pap/staff/merges.py). Nothing is
rewritten: a candidacy, work or manifesto keeps the ID it was loaded with (rule 7), so
reads fold the retired IDs into the kept person here.
"""

from __future__ import annotations

from collections.abc import Iterable
from uuid import UUID

from pap.api.common.once import once
from pap.db.models import PersonCurrent, PersonRedirect


def merged_ids(person_id: UUID) -> list[UUID]:
    """The person's own ID plus every retired ID that now points at them."""
    retired = PersonRedirect.objects.filter(target_person_id=person_id).values_list(
        "retired_person_id", flat=True
    )
    return [person_id, *retired]


def ids_of(person: PersonCurrent) -> list[UUID]:
    """merged_ids() of a person whose page is being built, read once for the page."""
    return once(person, "ids_of", lambda: merged_ids(person.entity_id))


def kept_ids(person_ids: Iterable[UUID | None]) -> dict[UUID, UUID]:
    """For each retired ID among `person_ids`, the ID of the person who was kept."""
    wanted = {p for p in person_ids if p is not None}
    if not wanted:
        return {}
    return dict(
        PersonRedirect.objects.filter(retired_person_id__in=wanted).values_list(
            "retired_person_id", "target_person_id"
        )
    )


def kept_id(person_id: UUID) -> UUID | None:
    """The kept person for a retired ID, or None when the ID was never retired."""
    return kept_ids([person_id]).get(person_id)
