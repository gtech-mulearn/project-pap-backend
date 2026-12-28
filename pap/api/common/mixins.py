"""View mixins shared by every API module (see the DRF docs on generic views and mixins).

Compose them in front of a DRF generic view, for example:

    class PlaceListView(NoHistoryMixin, ApiViewMixin, generics.ListAPIView): ...
"""

from __future__ import annotations

import hashlib
from typing import Any

from rest_framework.request import Request
from rest_framework.response import Response

from pap.api.common.facts import Facts
from pap.shared.constants import DEFAULT_LANGUAGE, LANGUAGES
from pap.util.constants import CACHE_CONTROL
from pap.util.response import bad_request, not_implemented

NO_HISTORY = "History (?on=YYYY-MM-DD) is not available yet; values are as of today."
# Every address takes these: a client may add its paging to any call, paged or not.
ALWAYS_ALLOWED = frozenset({"lang", "limit", "offset"})


class ApiViewMixin:
    """What every endpoint needs.

    - checks `?lang=` (en or ml);
    - answers 400 to a filter it does not know (`query_names`), so a misspelled one never
      returns the full list as if it had been applied;
    - gives each request a `Facts` collector, passed to serializers as context["facts"]
      and resolved once at the end (marks claims a checker verified);
    - adds an ETag and Cache-Control to GET answers, and answers 304 when the reader
      already has that version.
    """

    facts: Facts
    # The filters this address takes, besides ALWAYS_ALLOWED.
    query_names: frozenset[str] = frozenset()
    cache_reads = True
    cache_control = CACHE_CONTROL

    def initial(self, request: Request, *args: Any, **kwargs: Any) -> None:
        if request.query_params.get("lang", DEFAULT_LANGUAGE) not in LANGUAGES:
            raise bad_request(f"lang must be one of: {', '.join(LANGUAGES)}")
        self._check_names(request)
        self.facts = Facts()
        super().initial(request, *args, **kwargs)  # type: ignore[misc]

    def _check_names(self, request: Request) -> None:
        unknown = sorted(set(request.query_params) - self.query_names - ALWAYS_ALLOWED)
        if "on" in unknown:
            raise not_implemented(NO_HISTORY)
        if unknown:
            allowed = sorted(self.query_names | ALWAYS_ALLOWED)
            raise bad_request(
                f"Unknown filter: {', '.join(unknown)}. This address takes: {', '.join(allowed)}.",
                {"fields": unknown, "allowed": allowed},
            )

    def get_serializer_context(self) -> dict[str, Any]:
        context: dict[str, Any] = super().get_serializer_context()  # type: ignore[misc]
        context["facts"] = self.facts
        return context

    def finalize_response(
        self, request: Request, response: Response, *args: Any, **kwargs: Any
    ) -> Response:
        response = super().finalize_response(request, response, *args, **kwargs)  # type: ignore[misc]
        facts = getattr(self, "facts", None)
        if facts is not None and not getattr(response, "exception", False):
            facts.resolve()
        if self.cache_reads and request.method in ("GET", "HEAD") and response.status_code == 200:
            response.render()
            etag = '"' + hashlib.sha256(response.content).hexdigest()[:32] + '"'
            if request.headers.get("If-None-Match") == etag:
                response.status_code = 304
                response.content = b""
            response["ETag"] = etag
            response["Cache-Control"] = self.cache_control
        return response


class NoHistoryMixin:
    """Endpoints whose values cannot be asked for 'as of' a date yet: ?on= answers 501."""

    def initial(self, request: Request, *args: Any, **kwargs: Any) -> None:
        if "on" in request.query_params:
            raise not_implemented(NO_HISTORY)
        super().initial(request, *args, **kwargs)  # type: ignore[misc]
