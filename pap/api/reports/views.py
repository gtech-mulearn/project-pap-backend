"""POST /reports has moved: anonymous reports ended on 23 Dec 2026 (alter 0025).

A reader now verifies an email or phone first and sends the report to /api/v1/reader/messages, so
that staff can answer. The old address says so instead of "nothing here".
"""

from __future__ import annotations

from typing import Any

from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView

from pap.util.response import ApiError


class ReportCreateView(APIView):
    def post(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        raise ApiError(
            410,
            "gone",
            "Reports are now sent from the site after verifying your email "
            "(POST /api/v1/reader/messages).",
        )
