"""Limits per connection (DEFAULT_THROTTLE_RATES). Counts live in the cache, never in a table.

The website calls /api/v1/reader/ from its own server. It proves itself with PAP_READER_PROXY_KEY
and then names the reader's address; without the right key that header is ignored, so a caller
cannot pick an address to dodge the limit.
"""

from __future__ import annotations

import hashlib
import hmac
from typing import Any

from django.conf import settings
from rest_framework.throttling import SimpleRateThrottle

from pap.accounts.throttles import _connection

MIN_PROXY_KEY = 32


def client_address(request: Any) -> str:
    key = str(settings.READER_PROXY_KEY)
    given = str(request.META.get("HTTP_X_PAP_PROXY_KEY", ""))
    named = str(request.META.get("HTTP_X_PAP_CLIENT_ADDRESS", "")).strip()
    if (
        named
        and len(key) >= MIN_PROXY_KEY
        and hmac.compare_digest(given.encode("utf-8"), key.encode("utf-8"))
    ):
        return named
    return str(_connection(request))


class _PerConnection(SimpleRateThrottle):
    def get_cache_key(self, request: Any, view: Any) -> str | None:
        if request.method in ("GET", "HEAD", "OPTIONS"):
            return None  # reading is not limited here
        ident = hashlib.sha256(client_address(request).encode("utf-8")).hexdigest()[:32]
        return str(self.cache_format % {"scope": self.scope, "ident": ident})


class CodeThrottle(_PerConnection):
    scope = "reader_codes"


class WriteThrottle(_PerConnection):
    scope = "reader_writes"
