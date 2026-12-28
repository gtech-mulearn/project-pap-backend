"""Election endpoints (Django REST framework generic views and mixins).

GET /elections                    the elections we hold results for
                                  (?year= ?tenure= ?election_type=)
GET /elections/{id}               one election with its contests
GET /contests                     contests (?election= ?place= ?year= ?tenure= ?election_type=)
GET /contests/{id}                one contest with every candidate
GET /places/{id}/elections        the contests of one seat
"""

from __future__ import annotations

from typing import Any

from django.db.models import QuerySet
from rest_framework import generics

from pap.api.common.filters import PEOPLE_FILTERS, filter_elections, parse_filters
from pap.api.common.mixins import ApiViewMixin, NoHistoryMixin
from pap.api.elections import serializers as s
from pap.api.elections.helpers import contest_list, contest_results, contest_rows
from pap.db.models import ElectionCurrent
from pap.util.response import not_found


class ElectionListView(ApiViewMixin, generics.ListAPIView):
    query_names = PEOPLE_FILTERS
    serializer_class = s.ElectionSerializer
    pagination_class = None

    def get_queryset(self) -> QuerySet[ElectionCurrent]:
        rows = filter_elections(
            ElectionCurrent.objects.all(), parse_filters(self.request.query_params)
        )
        return rows.order_by("-election_year", "election_type_code", "public_id")


class ElectionDetailView(ApiViewMixin, generics.RetrieveAPIView):
    serializer_class = s.ElectionDetailSerializer

    def get_object(self) -> ElectionCurrent:
        election = ElectionCurrent.objects.filter(public_id=self.kwargs["election_id"]).first()
        if election is None:
            raise not_found("election")
        return election


class ContestListView(ApiViewMixin, generics.ListAPIView):
    query_names = PEOPLE_FILTERS | {"election"}
    serializer_class = s.ContestSerializer
    pagination_class = None

    def get_queryset(self) -> list[Any]:
        params = self.request.query_params
        # year and tenure both become an election-year range (year alone = that one year);
        # place (one seat or a comma list of seats) comes in through the shared filters
        return contest_list(params.get("election"), None, None, parse_filters(params))


class ContestDetailView(ApiViewMixin, generics.RetrieveAPIView):
    serializer_class = s.ContestSerializer

    def get_object(self) -> Any:
        contest = contest_rows().filter(id__public_id=self.kwargs["contest_id"]).first()
        if contest is None:
            raise not_found("contest")
        return contest_results([contest], with_candidates=True)[0]


class PlaceElectionsView(NoHistoryMixin, ApiViewMixin, generics.ListAPIView):
    """The contests of one seat (the old place() 'elections' suffix)."""

    serializer_class = s.ContestSerializer
    pagination_class = None

    def get_queryset(self) -> list[Any]:
        return contest_list(None, self.kwargs["public_id"], None)
