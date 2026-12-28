"""Open data releases.

GET /releases   every dated release, newest first, with its files and their checksums
"""

from __future__ import annotations

from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView

from pap.api.common.mixins import ApiViewMixin
from pap.api.releases.helpers import card, packages


class ReleaseListView(ApiViewMixin, APIView):
    """Dated downloads of the whole record. Empty until the first release."""

    def get(self, request: Request) -> Response:
        return Response([card(p) for p in packages()])
