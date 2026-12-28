"""Matching names and codes to PAP IDs, for OpenRefine and other tools.

GET  /reconcile                  what the service offers (OpenRefine reads it first)
GET  /reconcile?queries={...}    possible matches for up to 20 names or codes
POST /reconcile                  the same, with `queries` as a form field (what OpenRefine sends)

The answers follow the Reconciliation Service API 0.2, so they are plain JSON without the
envelope every other address uses.
"""

from __future__ import annotations

from typing import Any

from django.urls import reverse
from rest_framework.parsers import FormParser, MultiPartParser
from rest_framework.renderers import JSONRenderer
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView

from pap.api.common.mixins import ApiViewMixin
from pap.api.reconcile import helpers


class ReconcileView(ApiViewMixin, APIView):
    """Possible PAP records for a list of names or official codes (OpenRefine)."""

    query_names = frozenset({"queries"})
    renderer_classes = [JSONRenderer]
    parser_classes = [FormParser, MultiPartParser]

    def get(self, request: Request) -> Response:
        if "queries" in request.query_params:
            return self._answer(request.query_params["queries"])
        here = request.build_absolute_uri(reverse("api:reconcile"))
        return Response(helpers.manifest(here.removesuffix("reconcile")))

    def post(self, request: Request) -> Response:
        return self._answer(str(request.data.get("queries", "")))

    def _answer(self, raw: str) -> Response:
        found: dict[str, Any] = {
            key: helpers.answer(query) for key, query in helpers.read_queries(raw).items()
        }
        return Response(found)
