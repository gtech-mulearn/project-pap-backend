"""Limits on sign-in tries: per visitor and per account name (DEFAULT_THROTTLE_RATES).

They sit in front of the account lock (5 failures, 15 minutes): the lock protects one
account, these slow down guessing across many. The counts live in the cache, which is
Redis in production (shared by every worker) and local memory elsewhere. The cache key
for a name is its hash, so no name or email is kept in the cache.
"""

from __future__ import annotations

import hashlib
import hmac
from typing import Any

from django.conf import settings

from pap.api.reports.throttles import ReportRateThrottle

MIN_PROXY_KEY = 32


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


def client_address(request: Any) -> str:
    """The visitor's address. The website and the console call the API from their own server, so
    all their visitors would share one address. That server proves itself with
    PAP_READER_PROXY_KEY and then names the visitor; without the right key the name is ignored,
    so a caller cannot pick an address to dodge a limit."""
    key = str(settings.READER_PROXY_KEY)
    given = str(request.META.get("HTTP_X_PAP_PROXY_KEY", ""))
    named = str(request.META.get("HTTP_X_PAP_CLIENT_ADDRESS", "")).strip()
    if (
        named
        and len(key) >= MIN_PROXY_KEY
        and hmac.compare_digest(given.encode("utf-8"), key.encode("utf-8"))
    ):
        return named
    return _connection(request)


class SignInRateThrottle(ReportRateThrottle):
    """Per visitor; POSTs only."""

    scope = "sign_in"

    def get_cache_key(self, request: Any, view: Any) -> str | None:
        return str(self.cache_format % {"scope": self.scope, "ident": client_address(request)})


class RefreshRateThrottle(SignInRateThrottle):
    """Renewing a session has its own, looser limit: other people's wrong passwords must not
    sign out someone who is already in, and a refresh token cannot be guessed."""

    scope = "session_refresh"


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
