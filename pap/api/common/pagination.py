"""limit/offset paging with the standard response shape (DRF pagination, see DRF docs)."""

from __future__ import annotations

from typing import Any

from django.http import HttpRequest
from rest_framework.pagination import LimitOffsetPagination
from rest_framework.response import Response

from pap.api.common.constants import DEFAULT_LIMIT, MAX_LIMIT
from pap.util.response import bad_request, ok, page_links


class ApiPagination(LimitOffsetPagination):
    """Like DRF's LimitOffsetPagination, but a wrong limit is an error, not silently fixed."""

    default_limit = DEFAULT_LIMIT
    max_limit = MAX_LIMIT

    def get_limit(self, request: Any) -> int:
        limit, _ = read_paging(request)
        return limit

    def get_offset(self, request: Any) -> int:
        _, offset = read_paging(request)
        return offset

    def get_paginated_response(self, data: Any) -> Response:
        return ok(
            data,
            meta={"total": self.count, "limit": self.limit, "offset": self.offset},
            links=page_links(self.request, self.count, self.limit, self.offset),
        )

    def get_paginated_response_schema(self, schema: dict[str, Any]) -> dict[str, Any]:
        return schema


def read_paging(request: HttpRequest | Any) -> tuple[int, int]:
    """(limit, offset) from the query string; 400 when they are not whole numbers in range."""
    query = request.GET
    try:
        limit = int(query.get("limit", DEFAULT_LIMIT))
        offset = int(query.get("offset", 0))
    except ValueError as exc:
        raise bad_request("limit and offset must be whole numbers") from exc
    if not 1 <= limit <= MAX_LIMIT or offset < 0:
        raise bad_request(f"limit must be 1-{MAX_LIMIT} and offset 0 or more")
    return limit, offset
