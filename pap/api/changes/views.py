"""Change log endpoint (Django REST framework generic view).

GET /changes?since=&limit=   published claims recorded on or after the date, oldest first
"""

from __future__ import annotations

from typing import Any

from rest_framework import generics
from rest_framework.request import Request
from rest_framework.response import Response

from pap.api.changes import helpers
from pap.api.changes.serializers import ChangeSerializer
from pap.api.common.mixins import ApiViewMixin
from pap.api.common.pagination import read_paging
from pap.util.response import ok


class ChangeListView(ApiViewMixin, generics.ListAPIView):
    serializer_class = ChangeSerializer
    pagination_class = None

    def list(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        limit, _ = read_paging(request)
        found = helpers.changes(request.query_params.get("since"), limit)
        return ok(self.get_serializer(found, many=True).data, meta={"limit": limit})
