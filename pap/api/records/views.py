"""Source record endpoint (Django REST framework generic view).

GET /records/{hash12}   one source record and the pages that cite it (paged)
"""

from __future__ import annotations

from typing import Any

from rest_framework import generics
from rest_framework.request import Request
from rest_framework.response import Response

from pap.api.common.mixins import ApiViewMixin
from pap.api.common.pagination import read_paging
from pap.api.records import helpers
from pap.api.records.serializers import RecordSerializer
from pap.db.models import SourceCurrent
from pap.util.response import ok, page_links


class RecordView(ApiViewMixin, generics.RetrieveAPIView):
    serializer_class = RecordSerializer

    def get_object(self) -> SourceCurrent:
        return helpers.get_record(self.kwargs["hash12"])

    def retrieve(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        limit, offset = read_paging(request)
        record = self.get_object()
        usage = helpers.used_by(record.entity_id)
        context = {**self.get_serializer_context(), "used_by_page": usage[offset : offset + limit]}
        data = RecordSerializer(record, context=context).data
        # "data" is one record; the paging applies to its used_by list.
        return ok(
            data,
            meta={"total": len(usage), "limit": limit, "offset": offset},
            links=page_links(request, len(usage), limit, offset),
        )
