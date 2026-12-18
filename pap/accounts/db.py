"""The database connection sign-in uses, and the checks that sign-in is set up here."""

from __future__ import annotations

import json
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any
from uuid import UUID

from django.conf import settings
from django.db import connections, transaction

from pap.accounts.constants import MIN_SIGNING_KEY_LENGTH
from pap.util.response import unavailable


def alias() -> str:
    """The write-capable alias of the staff process; 503 when sign-in is not set up here."""
    name = str(settings.AUTH_DATABASE)
    if name not in settings.DATABASES:
        raise unavailable("Sign-in is not set up on this server.")
    key = str(settings.JWT_SIGNING_KEY)
    if len(key) < MIN_SIGNING_KEY_LENGTH or key == settings.SECRET_KEY:
        raise unavailable("Sign-in is not set up on this server.")
    return name


@contextmanager
def cursor(acting: UUID | None = None) -> Iterator[Any]:
    """One transaction on the sign-in alias; writes are recorded as `acting` (pap.user_id)."""
    name = alias()
    with transaction.atomic(using=name), connections[name].cursor() as cur:
        if acting is not None:
            act_as(cur, acting)
        yield cur


def act_as(cur: Any, user_id: UUID) -> None:
    cur.execute("SELECT set_config('pap.user_id', %s, true)", (str(user_id),))


def service_account(cur: Any, key: str) -> UUID:
    cur.execute('SELECT id FROM "user" WHERE service_key = %s', (key,))
    row = cur.fetchone()
    if row is None:
        raise unavailable(f"Service account {key!r} is missing: run database/seeds/bootstrap.sql.")
    return UUID(str(row[0]))


def event(
    cur: Any,
    code: str,
    user_id: UUID | None,
    actor_id: UUID | None = None,
    details: dict[str, Any] | None = None,
) -> None:
    """One auth_event row (append-only). Never put an email, address or password in it."""
    cur.execute(
        "INSERT INTO auth_event (event_code, user_id, actor_id, details) VALUES (%s, %s, %s, %s)",
        (
            code,
            str(user_id) if user_id else None,
            str(actor_id) if actor_id else None,
            json.dumps(details) if details else None,
        ),
    )
