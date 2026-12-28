"""GET /schema   the OpenAPI 3.1 file of this API, for programs (plain JSON, no envelope)"""

from __future__ import annotations

from rest_framework.renderers import JSONRenderer
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView

from pap.api.common.mixins import ApiViewMixin
from pap.api.schema.openapi import document


class SchemaView(ApiViewMixin, APIView):
    """The OpenAPI description of this API."""

    renderer_classes = [JSONRenderer]

    def get(self, request: Request) -> Response:
        return Response(document())
