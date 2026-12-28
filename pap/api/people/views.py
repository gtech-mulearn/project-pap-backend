"""People endpoints (Django REST framework generic views and mixins).

GET /people                the directory of people in office (?level= ?party= ?place=
                           ?year= ?tenure= ?election_type=; year/tenure list past terms too)
GET /people/{id}           one person: offices held and elections stood in
"""

from __future__ import annotations

from typing import Any

from django.db.models import QuerySet
from rest_framework import generics

from pap.api.common.constants import STRIP_LEVELS
from pap.api.common.filters import PEOPLE_FILTERS, parse_filters
from pap.api.common.mixins import ApiViewMixin, NoHistoryMixin
from pap.api.people import helpers
from pap.api.people.holdings import holdings
from pap.api.people.serializers import DirectoryHoldingSerializer, PersonDetailSerializer
from pap.db.models import OfficeTermCurrent, PersonCurrent
from pap.util.response import bad_request


class PersonListView(NoHistoryMixin, ApiViewMixin, generics.ListAPIView):
    query_names = PEOPLE_FILTERS | {"level", "party"}
    serializer_class = DirectoryHoldingSerializer

    def get_queryset(self) -> QuerySet[OfficeTermCurrent]:
        params = self.request.query_params
        if params.get("level") and params["level"] not in STRIP_LEVELS:
            raise bad_request(f"level must be one of: {', '.join(STRIP_LEVELS)}")
        return helpers.directory_rows(
            params.get("level"), params.get("party"), None, parse_filters(params)
        )

    def paginate_queryset(self, queryset: QuerySet[OfficeTermCurrent]) -> list[Any] | None:
        page = super().paginate_queryset(queryset)
        return None if page is None else holdings(page)


class PersonDetailView(NoHistoryMixin, ApiViewMixin, generics.RetrieveAPIView):
    serializer_class = PersonDetailSerializer

    def get_object(self) -> PersonCurrent:
        return helpers.get_person(self.kwargs["person_id"])
