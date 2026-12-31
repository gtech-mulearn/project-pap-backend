"""Small references to a place or a person, with everything a site needs to link them.

A ward's own slug is only `ward-1`, so a ward also names its local body. A person's slug can
belong to two people (rule 3 keeps them apart by ID); `slug_is_shared` says so, and the site
then links by ID instead of trying the slug and getting 409 `shared_slug`.
"""

from __future__ import annotations

from collections.abc import Iterable
from typing import Any

from django.core.exceptions import ObjectDoesNotExist
from django.db.models import Count

from pap.db.models import PersonCurrent, PersonRedirect, PlaceCurrent
from pap.shared.constants import PLACE_WARD

# What a query must load with a place so that place_ref() asks nothing more.
BODY_OF_PLACE = "local_body__place_current"


def local_body_ref(place: PlaceCurrent) -> dict[str, Any] | None:
    """The local body a ward is in; None for any other place."""
    if place.place_type_code != PLACE_WARD or place.local_body is None:
        return None
    try:
        body = place.local_body.place_current
    except ObjectDoesNotExist:
        return None
    return {"id": body.public_id, "name": body.name, "slug": body.slug}


def place_ref(place: PlaceCurrent | None, **extra: Any) -> dict[str, Any] | None:
    """A place as a small reference; a ward comes with its local body."""
    return None if place is None else named_place(place, **extra)


def named_place(place: PlaceCurrent, **extra: Any) -> dict[str, Any]:
    out = {"id": place.public_id, "name": place.name, "slug": place.slug, **extra}
    if place.place_type_code == PLACE_WARD:
        out["local_body"] = local_body_ref(place)
    return out


def mark_shared_slugs(people: Iterable[PersonCurrent]) -> None:
    """Note on each person whether someone else has the same slug: one query for all of them.
    A merged duplicate does not count, as in the lookup by slug (people/helpers.py)."""
    rows = list(people)
    slugs = {person.slug for person in rows if person.slug}
    shared: set[str | None] = set()
    if slugs:
        shared = set(
            PersonCurrent.objects.filter(slug__in=slugs)
            .exclude(entity_id__in=PersonRedirect.objects.values("retired_person_id"))
            .values("slug")
            .annotate(people=Count("entity_id"))
            .filter(people__gt=1)
            .values_list("slug", flat=True)
        )
    for person in rows:
        person.__dict__["slug_is_shared"] = person.slug in shared


def slug_is_shared(person: PersonCurrent) -> bool:
    """As marked with the rest of the page, or asked for this one person."""
    if "slug_is_shared" not in person.__dict__:
        mark_shared_slugs([person])
    return bool(person.__dict__["slug_is_shared"])
