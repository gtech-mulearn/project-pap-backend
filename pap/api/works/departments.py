"""The departments and offices that carry out works, each with one ID.

Most sources print an office only as text, so its ID is made from its name: "PWD Roads" and
"P.W.D. roads" give different IDs only if their letters differ. An office whose name is that of
a known organisation counts as the organisation, with the organisation's own ID.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from functools import reduce
from operator import or_
from typing import Any
from uuid import UUID

from django.db.models import Count, Q, QuerySet
from django.utils.text import slugify

from pap.api.works.offices import district_names, readable
from pap.db.models import OrganisationCurrent, WorkCurrent
from pap.shared.constants import LANGUAGES
from pap.util.response import bad_request


@dataclass
class Department:
    id: str
    name_in_source: Any
    works: int = 0
    name: Any = None  # the readable name; filled in by listed()
    org_ids: set[UUID] = field(default_factory=set)
    names: list[Any] = field(default_factory=list)  # every spelling, as recorded

    def matches(self) -> Q:
        """The works of this department."""
        parts = [Q(implementing_org_id__in=self.org_ids)] if self.org_ids else []
        parts += [Q(implementing_org__isnull=True, implementing_office_name=n) for n in self.names]
        return reduce(or_, parts, Q(pk__in=[]))


def name_id(name: Any) -> str:
    """The ID made from a name: its letters and digits, in the first language it has."""
    texts = [name[tag] for tag in LANGUAGES if name.get(tag)] if isinstance(name, dict) else []
    plain = re.sub(r"[(_]", " ", texts[0]) if texts else ""
    return slugify(plain, allow_unicode=True)


def departments(works: QuerySet[WorkCurrent]) -> dict[str, Department]:
    """The departments of these works by ID, with how many works each has; known organisations
    without works are there too, with 0. Works that name no office are in none."""
    orgs = list(OrganisationCurrent.objects.all())
    found = {
        o.public_id: Department(o.public_id, o.name, org_ids={o.entity_id}, names=[]) for o in orgs
    }
    by_entity = {o.entity_id: found[o.public_id] for o in orgs}
    by_name = {name_id(o.name): found[o.public_id] for o in orgs if name_id(o.name)}
    rows = (
        works.order_by()
        .values_list("implementing_org_id", "implementing_office_name")
        .annotate(n=Count("pk"))
    )
    for org_id, office, count in rows:
        department = by_entity.get(org_id)
        if department is None:
            key = name_id(office)
            if not key:
                continue
            department = by_name.setdefault(key, Department(key, office))
            found.setdefault(department.id, department)
            department.names.append(office)
        department.works += count
    return found


def of_department(works: QuerySet[WorkCurrent], asked: str) -> QuerySet[WorkCurrent]:
    """The works of one department; an ID that no department has is a 400."""
    department = departments(WorkCurrent.objects.all()).get(asked)
    if department is None:
        raise bad_request(
            "No department with this ID. GET /api/v1/works/departments lists them.",
            {"field": "department"},
        )
    return works.filter(department.matches())


def listed(works: QuerySet[WorkCurrent]) -> list[Department]:
    """Departments with works here, by name (never by how many works they have)."""
    rows = [d for d in departments(works).values() if d.works]
    districts = district_names(d.name_in_source for d in rows)
    for row in rows:
        row.name = readable(row.name_in_source, districts)
    return sorted(rows, key=lambda d: (name_id(d.name), d.id))
