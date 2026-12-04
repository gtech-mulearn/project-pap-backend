"""Search endpoint (Django REST framework generic view).

GET /search?q=&type=&limit=   records whose name matches the text, by kind
"""

from __future__ import annotations

from typing import Any

from rest_framework import generics
from rest_framework.request import Request
from rest_framework.response import Response

from pap.api.common.mixins import ApiViewMixin
from pap.api.common.pagination import read_paging
from pap.api.search import helpers
from pap.api.search.serializers import SearchResultSerializer
from pap.util.response import ok


class SearchView(ApiViewMixin, generics.ListAPIView):
    serializer_class = SearchResultSerializer
    pagination_class = None

    def list(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        limit, _ = read_paging(request)
        found = helpers.search(
            request.query_params.get("q", ""), request.query_params.get("type"), limit
        )
        data = self.get_serializer(found, many=True).data
        return ok(data, meta={"limit": limit})
