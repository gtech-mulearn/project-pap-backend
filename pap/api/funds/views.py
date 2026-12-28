"""Fund and loan endpoints (Django REST framework generic views and mixins).

GET /funds?place=   a seat's or local body's fund positions (?fy=) and, for a local body, loans
GET /loans?place=   a local body's loans and its outstanding debt
"""

from __future__ import annotations

from typing import Any

from rest_framework import generics

from pap.api.common.mixins import ApiViewMixin, NoHistoryMixin
from pap.api.funds import serializers as s
from pap.api.funds.helpers import fund_positions, loans_of, place_debt
from pap.api.places.helpers import get_place
from pap.shared.constants import PLACE_LOCAL_BODY
from pap.util.response import bad_request


class FundsView(NoHistoryMixin, ApiViewMixin, generics.RetrieveAPIView):
    query_names = frozenset({"place", "fy"})
    serializer_class = s.FundsSerializer

    def get_object(self) -> s.FundsPage:
        params = self.request.query_params
        if not params.get("place"):
            raise bad_request("place is required (the local body or seat whose funds to show)")
        place = get_place(params["place"])
        year = None
        if params.get("fy"):
            try:
                year = int(params["fy"][:4])
            except ValueError as exc:
                raise bad_request("fy must look like 2025 or 2025-26") from exc
        is_body = place.place_type_code == PLACE_LOCAL_BODY
        return s.FundsPage(
            place=place,
            positions=fund_positions(place, year),
            loans=list(loans_of(place.entity_id)) if is_body else [],
        )


class LoansView(ApiViewMixin, generics.RetrieveAPIView):
    query_names = frozenset({"place"})
    serializer_class = s.LoansSerializer

    def get_object(self) -> dict[str, Any]:
        place_id = self.request.query_params.get("place")
        if not place_id:
            raise bad_request("place is required (a local body)")
        place = get_place(place_id)
        return {"debt": place_debt(place.entity_id), "loans": list(loans_of(place.entity_id))}
