"""Party endpoints (Django REST framework generic views and mixins).

GET /parties          every party (alphabetical) with its seats (?place= narrows the scope;
                      ?year= or ?tenure= counts the seats held then; ?election_type=);
                      independents and members whose party is not on record are in `meta`
GET /parties/{id}     one party or front: seats, current MPs, MLAs and local body heads,
                      its fronts (a party) or member parties (a front) with dates, and the
                      manifestos it issued. A front counts the seats and holders of the
                      parties in it today.
                      (?place= ?year= ?tenure= ?election_type= narrow the representatives)
"""

from __future__ import annotations

from typing import Any

from rest_framework import generics
from rest_framework.request import Request
from rest_framework.response import Response

from pap.api.common.filters import PEOPLE_FILTERS, parse_filters
from pap.api.common.mixins import ApiViewMixin
from pap.api.parties import helpers
from pap.api.parties.serializers import PartyDetailSerializer, PartyListSerializer
from pap.api.people.holdings import NOT_ON_RECORD
from pap.api.places.helpers import get_place
from pap.db.models import PartyCurrent
from pap.shared.constants import INDEPENDENT
from pap.util.response import ok


class PartyListView(ApiViewMixin, generics.ListAPIView):
    query_names = PEOPLE_FILTERS
    serializer_class = PartyListSerializer
    pagination_class = None

    def list(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        """Every row is a party you can fetch; seats with no party to show sit in `meta`."""
        filters = parse_filters(request.query_params)
        scope = request.query_params.get("place")
        counts = helpers.seat_counts(get_place(scope) if scope else None, filters)
        rows = [
            {
                "public_id": p.public_id,
                "kind": helpers.kind_of(p),
                "name": p.name,
                "short_name": p.short_name,
                "slug": p.slug,
                "seats": counts.get(p.entity_id, {}),
            }
            for p in helpers.party_rows()
        ]
        return ok(
            self.get_serializer(rows, many=True).data,
            meta={
                "independents": {"seats": counts.get(INDEPENDENT, {})},
                NOT_ON_RECORD: {"seats": counts.get(NOT_ON_RECORD, {})},
            },
        )


class PartyDetailView(ApiViewMixin, generics.RetrieveAPIView):
    query_names = PEOPLE_FILTERS
    serializer_class = PartyDetailSerializer

    def get_object(self) -> PartyCurrent:
        return helpers.get_party(self.kwargs["party_id"])
