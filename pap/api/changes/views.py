"""Change log endpoint (Django REST framework generic view).

GET /changes?since=&after=&limit=   published claims recorded on or after the date, oldest
                                    first; links.next (?after=<claim_id>) is the next page
            &id=&type=&corrections=true&order=newest
                                    one record, one kind, only replaced values, newest first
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
    query_names = frozenset({"since", "after", "id", "type", "corrections", "order"})
    serializer_class = ChangeSerializer
    pagination_class = None

    def list(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        limit, _ = read_paging(request)
        query = request.query_params
        page = helpers.changes(helpers.parse_filters(query), query.get("after"), limit)
        links = {}
        if page.next_after:
            following = query.copy()
            following["after"] = page.next_after
            links["next"] = f"{request.path}?{following.urlencode()}"
        return ok(
            self.get_serializer(page.changes, many=True).data,
            meta={"limit": limit, "total": page.total},
            links=links,
        )
