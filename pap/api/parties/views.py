"""Party endpoints (Django REST framework generic views and mixins).

GET /parties          every party (alphabetical) with its seats (?place= narrows the scope)
GET /parties/{id}     one party or front: seats, current MPs, MLAs and local body heads,
                      its fronts (a party) or member parties (a front) with dates, and the
                      manifestos it issued. A front counts the seats and holders of the
                      parties in it today.
                      (?place= ?year= ?tenure= ?election_type= narrow the representatives)
"""

from __future__ import annotations

from typing import Any

from rest_framework import generics

from pap.api.common.mixins import ApiViewMixin
from pap.api.parties import helpers
from pap.api.parties.serializers import PartyDetailSerializer, PartyListSerializer
from pap.api.places.helpers import get_place
from pap.db.models import PartyCurrent


class PartyListView(ApiViewMixin, generics.ListAPIView):
    serializer_class = PartyListSerializer
    pagination_class = None

    def get_queryset(self) -> list[dict[str, Any]]:
        scope = self.request.query_params.get("place")
        counts = helpers.seat_counts(get_place(scope) if scope else None)
        rows: list[dict[str, Any]] = [
            {
                "public_id": p.public_id,
                "kind": helpers.kind_of(p),
                "name": p.name,
                "short_name": p.short_name,
                "slug": p.slug,
                "seats": counts.get(p.public_id, {}),
            }
            for p in helpers.party_rows()
        ]
        if None in counts:
            rows.append({"public_id": None, "seats": counts[None]})
        return rows


class PartyDetailView(ApiViewMixin, generics.RetrieveAPIView):
    serializer_class = PartyDetailSerializer

    def get_object(self) -> PartyCurrent:
        return helpers.get_party(self.kwargs["party_id"])
