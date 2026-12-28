"""Contributions endpoint (Django REST framework generic view).

GET /contributions?action=&since=&order=&after=&limit=
    facts collected, corrected and checked, newest first; links.next is the next page
"""

from __future__ import annotations

from typing import Any

from rest_framework import generics
from rest_framework.request import Request
from rest_framework.response import Response

from pap.api.common.mixins import ApiViewMixin
from pap.api.common.pagination import read_paging
from pap.api.contributions.helpers import contributions
from pap.api.contributions.serializers import ContributionSerializer
from pap.util.response import ok


class ContributionListView(ApiViewMixin, generics.ListAPIView):
    """Facts collected, corrected and checked. Names are not given."""

    query_names = frozenset({"action", "since", "order", "after"})
    serializer_class = ContributionSerializer
    pagination_class = None

    def list(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        limit, _ = read_paging(request)
        page = contributions(request.query_params, limit)
        links = {}
        if page.next_after:
            following = request.query_params.copy()
            following["after"] = page.next_after
            links["next"] = f"{request.path}?{following.urlencode()}"
        return ok(
            self.get_serializer(page.items, many=True).data,
            meta={"limit": limit, "total": sum(page.counts.values()), "counts": page.counts},
            links=links,
        )
