"""Limits on sign-in tries: per connection and per account name (DEFAULT_THROTTLE_RATES).

They sit in front of the account lock (5 failures, 15 minutes): the lock protects one
account, these slow down guessing across many. The cache key for a name is its hash, so no
name or email is kept in the cache.
"""

from __future__ import annotations

import hashlib
from typing import Any

from pap.api.reports.throttles import ReportRateThrottle


class SignInRateThrottle(ReportRateThrottle):
    """Per connection (first X-Forwarded-For hop); POSTs only."""

    scope = "sign_in"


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
