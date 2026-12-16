"""Who an edit is recorded as.

Staff sign-in is not built yet (owner decision, 16 Dec 2026: build the edit API now, wire
sign-in later). Until then every edit is recorded as the `staff_console` service account
(seeded by database/seeds/bootstrap.sql), and the edit endpoints are off unless
PAP_STAFF_EDITS_ENABLED is set, which is done only on the dev server.

When sign-in exists, `actor()` returns the signed-in person's account and the views check
their role (editor to edit; checker to verify). Nothing else changes.
"""

from __future__ import annotations

from typing import Any

STAFF_CONSOLE = "staff_console"


def actor(request: Any) -> str:
    """The service key the request's writes are recorded as."""
    return STAFF_CONSOLE
