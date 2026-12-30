"""Work endpoints (Django REST framework generic views and mixins).

GET /works         works (?place= ?status= ?fund= ?fy= ?category= ?department= ?proposed_by=),
                   with the total sanctioned; ?place=none lists the works still waiting for a
                   place, and ?proposed_by= a person's works, with or without a place
GET /works/departments   the departments that carry out works, with how many each has
GET /works/{id}    one work with its paper trail and places
GET /works/{id}/rating   what readers think of it: average out of 10 and how many rated
"""

from __future__ import annotations

from typing import Any
from uuid import UUID

from django.db.models import Q, QuerySet
from django.db.models.fields.json import KeyTextTransform
from rest_framework import generics
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView

from pap.api.common.constants import STATUS_CODES
from pap.api.common.merged import merged_ids
from pap.api.common.mixins import ApiViewMixin, NoHistoryMixin
from pap.api.common.pagination import read_paging
from pap.api.people.helpers import get_person
from pap.api.places.helpers import descendant_ids, get_place
from pap.api.works import serializers as s
from pap.api.works.departments import listed, of_department
from pap.api.works.helpers import (
    WorkRow,
    list_totals,
    money_totals,
    work_rows,
    works_in,
    works_without_place,
)
from pap.db.models import FundSchemeCurrent, WorkCurrent
from pap.reader.switches import ratings_shown
from pap.util.constants import CACHE_CONTROL_SHORT
from pap.util.opinion import summary
from pap.util.response import bad_request, not_found

NO_PLACE = "none"  # ?place=none


def asked_place(params: Any) -> str | None:
    place: str | None = params.get("place") or params.get("local_body")
    return place


def work_scope(params: Any) -> set[UUID] | None:
    """The places the request asks about (None: no place filter, or works without a place)."""
    place = asked_place(params)
    return descendant_ids(get_place(place)) if place and place != NO_PLACE else None


def work_queryset(params: Any, scope: set[UUID] | None) -> QuerySet[WorkCurrent]:
    """Works matching the filters that the database can apply (the status is worked out later)."""
    rows = WorkCurrent.objects.all() if scope is None else works_in(scope)
    if asked_place(params) == NO_PLACE:
        rows = works_without_place(rows)
    if params.get("status") and params["status"] not in STATUS_CODES:
        raise bad_request(f"status must be one of {', '.join(STATUS_CODES)}")
    if params.get("fund"):
        schemes = FundSchemeCurrent.objects.filter(
            Q(public_id=params["fund"]) | Q(fund_group_code=params["fund"])
        ).values("entity_id")
        rows = rows.filter(scheme_id__in=schemes)
    if params.get("fy"):
        try:
            year = int(params["fy"][:4])
        except ValueError as exc:
            raise bad_request("fy must look like 2025 or 2025-26") from exc
        rows = rows.filter(sanction_financial_year_start=year)
    if params.get("category"):
        rows = rows.filter(category_code=params["category"])
    if params.get("department"):
        rows = of_department(rows, params["department"])
    if params.get("proposed_by"):
        person = get_person(params["proposed_by"])
        rows = rows.filter(proposed_by_person_id__in=merged_ids(person.entity_id))
    return rows.order_by(KeyTextTransform("en", "title"), "public_id")


class WorkListView(NoHistoryMixin, ApiViewMixin, generics.ListAPIView):
    query_names = frozenset(
        {
            "place",
            "local_body",
            "status",
            "fund",
            "fy",
            "category",
            "department",
            "proposed_by",
        }
    )
    serializer_class = s.WorkSerializer
    totals: dict[str, Any]

    def initial(self, request: Request, *args: Any, **kwargs: Any) -> None:
        super().initial(request, *args, **kwargs)
        read_paging(request)  # a wrong limit or offset is answered before anything else

    def get_queryset(self) -> QuerySet[WorkCurrent] | list[WorkRow]:
        params = self.request.query_params
        scope = work_scope(params)
        works = work_queryset(params, scope)
        if not params.get("status"):
            self.totals = list_totals(works, scope)
            return works  # paginate_queryset works out the rows of one page only
        # A status is worked out from the events, so this filter has to read every work.
        rows = [r for r in work_rows(list(works)) if r.status == params["status"]]
        money = money_totals(rows, scope)
        self.totals = {key: money[key] for key in ("sanctioned_paise", "works_left_out")}
        return rows

    def paginate_queryset(self, queryset: Any) -> list[WorkRow]:
        page: list[Any] = super().paginate_queryset(queryset) or []
        return page if isinstance(queryset, list) else work_rows(page)

    def get_paginated_response(self, data: Any) -> Response:
        response: Response = super().get_paginated_response(data)
        response.data["meta"]["totals"] = self.totals
        return response


class WorkDepartmentsView(NoHistoryMixin, ApiViewMixin, generics.ListAPIView):
    """The departments and offices that carry out works, by name, with how many works each has."""

    query_names = frozenset({"place", "local_body", "proposed_by"})
    serializer_class = s.DepartmentSerializer
    pagination_class = None

    def get_queryset(self) -> list[Any]:
        params = self.request.query_params
        return listed(work_queryset(params, work_scope(params)))


class WorkDetailView(ApiViewMixin, generics.RetrieveAPIView):
    serializer_class = s.WorkDetailSerializer

    def get_object(self) -> WorkRow:
        work = WorkCurrent.objects.filter(public_id=self.kwargs["work_id"]).first()
        if work is None:
            raise not_found("work")
        return work_rows([work])[0]


class WorkRatingView(NoHistoryMixin, ApiViewMixin, APIView):
    """Public opinion, kept apart from the work's own answer: no source, no claim, and it never
    changes the status. Never part of an open-data release."""

    cache_control = CACHE_CONTROL_SHORT

    def get(self, request: Request, work_id: str) -> Response:
        work = WorkCurrent.objects.filter(public_id=work_id).values_list("entity_id", flat=True)
        found = work.first()
        if found is None:
            raise not_found("work")
        if not ratings_shown():
            return Response({"shown": False, "average": None, "count": None, "out_of": 10})
        return Response({"shown": True, **summary(found)})
