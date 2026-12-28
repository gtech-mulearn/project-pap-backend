"""Overview endpoint (Django REST framework generic view).

GET /overview?place=   representation, works by status and promises by topic of a place
"""

from __future__ import annotations

from typing import Any

from rest_framework import generics

from pap.api.common.mixins import ApiViewMixin
from pap.api.overview import helpers
from pap.api.overview.serializers import OverviewSerializer
from pap.util.response import bad_request


class OverviewView(ApiViewMixin, generics.RetrieveAPIView):
    query_names = frozenset({"place"})
    serializer_class = OverviewSerializer

    def get_object(self) -> dict[str, Any]:
        place_id = self.request.query_params.get("place")
        if not place_id:
            raise bad_request("place is required (e.g. the Lok Sabha seat)")
        return helpers.overview(place_id)
