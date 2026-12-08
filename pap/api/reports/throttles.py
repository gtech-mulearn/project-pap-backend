"""Per-connection limit on report intake (10 an hour, see DEFAULT_THROTTLE_RATES)."""

from __future__ import annotations

from typing import Any

from rest_framework.throttling import SimpleRateThrottle


class ReportRateThrottle(SimpleRateThrottle):
    """One bucket per reader connection, kept in the cache and never stored.

    Behind the CDN or tunnel the first X-Forwarded-For hop is the reader. Only POSTs
    count, so reading the address with GET never uses up the allowance.
    """

    scope = "reports"

    def get_cache_key(self, request: Any, view: Any) -> str | None:
        forwarded = request.META.get("HTTP_X_FORWARDED_FOR", "")
        ident = forwarded.split(",")[0].strip() or request.META.get("REMOTE_ADDR", "")
        return str(self.cache_format % {"scope": self.scope, "ident": ident})

    def allow_request(self, request: Any, view: Any) -> bool:
        if request.method != "POST":
            return True
        return bool(super().allow_request(request, view))
