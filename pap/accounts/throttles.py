"""Limits on sign-in tries: per connection and per account name (DEFAULT_THROTTLE_RATES).

They sit in front of the account lock (5 failures, 15 minutes): the lock protects one
account, these slow down guessing across many. The counts live in the cache, which is
Redis in production (shared by every worker) and local memory elsewhere. The cache key
for a name is its hash, so no name or email is kept in the cache.
"""

from __future__ import annotations

import hashlib
from typing import Any

from pap.api.reports.throttles import ReportRateThrottle


def _connection(request: Any) -> str:
    """The caller's address. Behind Cloudflare, CF-Connecting-IP is the address Cloudflare
    saw and cannot be set by the caller (the API is reachable only through the tunnel);
    X-Forwarded-For can, so it is only the fallback."""
    meta = request.META
    cloudflare = str(meta.get("HTTP_CF_CONNECTING_IP", "")).strip()
    if cloudflare:
        return cloudflare
    forwarded = str(meta.get("HTTP_X_FORWARDED_FOR", "")).split(",")[0].strip()
    return forwarded or str(meta.get("REMOTE_ADDR", ""))


class SignInRateThrottle(ReportRateThrottle):
    """Per connection; POSTs only."""

    scope = "sign_in"

    def get_cache_key(self, request: Any, view: Any) -> str | None:
        return str(self.cache_format % {"scope": self.scope, "ident": _connection(request)})


class AccountRateThrottle(ReportRateThrottle):
    """Per account name typed (username or email), whatever the connection."""

    scope = "sign_in_account"

    def get_cache_key(self, request: Any, view: Any) -> str | None:
        data = request.data if isinstance(request.data, dict) else {}
        name = str(data.get("login") or data.get("mfa_token") or "").strip().lower()
        if not name:
            return None
        ident = hashlib.sha256(name.encode("utf-8")).hexdigest()[:32]
        return str(self.cache_format % {"scope": self.scope, "ident": ident})
