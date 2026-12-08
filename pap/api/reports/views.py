"""Report intake endpoint (Django REST framework generic view).

POST /reports   a reader's error report; answers the reference to quote (RPT-2026-0001)

A repeated submission_key answers 200 with the same reference; a new report answers 201.
"""

from __future__ import annotations

from typing import Any

from rest_framework import generics
from rest_framework.request import Request
from rest_framework.response import Response

from pap.api.common.mixins import ApiViewMixin
from pap.api.reports import helpers
from pap.api.reports.serializers import ReportReceiptSerializer, ReportSerializer
from pap.api.reports.throttles import ReportRateThrottle
from pap.util.constants import NO_STORE
from pap.util.response import bad_request


class ReportCreateView(ApiViewMixin, generics.CreateAPIView):
    serializer_class = ReportSerializer
    throttle_classes = [ReportRateThrottle]

    def create(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        if not isinstance(request.data, dict):
            raise bad_request("send a JSON object")
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        receipt, created = helpers.store_report(serializer.validated_data)
        response = Response(ReportReceiptSerializer(receipt).data, status=201 if created else 200)
        response["Cache-Control"] = NO_STORE
        return response
