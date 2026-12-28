"""Limits per connection (DEFAULT_THROTTLE_RATES). Counts live in the cache, never in a table.

The website calls /api/v1/reader/ from its own server. It proves itself with PAP_READER_PROXY_KEY
and then names the reader's address (client_address in pap/accounts/throttles.py).
"""

from __future__ import annotations

import hashlib
from typing import Any

from rest_framework.throttling import SimpleRateThrottle

from pap.accounts.throttles import client_address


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
