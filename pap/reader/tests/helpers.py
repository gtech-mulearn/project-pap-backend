"""Test helpers: verified readers and their messages (synthetic addresses only)."""

from __future__ import annotations

import re
from typing import Any

from django.core import mail
from django.test import Client

BASE = "/api/v1/reader"
EMAIL = "anu@example.com"
PHONE = "98470 12345"
TEXTS: list[tuple[str, str]] = []  # (phone, code) of every text message "sent"


def sms(phone: str, code: str) -> None:
    TEXTS.append((phone, code))


def broken_sms(phone: str, code: str) -> None:
    raise RuntimeError(f"provider down for {phone}")


def call(client: Client, method: str, path: str, body: Any = None, **extra: Any) -> Any:
    return client.generic(
        method,
        path if path.startswith("/") else f"{BASE}/{path}",
        data=client._encode_json({} if body is None else body, "application/json"),  # type: ignore[attr-defined]
        content_type="application/json",
        **extra,
    )


def ask(client: Client, contact: str = EMAIL, channel: str = "email", **extra: Any) -> Any:
    body = {"channel": channel, "contact": contact, "consent": True, **extra}
    return call(client, "POST", "codes", body)


def last_code() -> str:
    found = re.search(r"\b\d{6}\b", str(mail.outbox[-1].body))
    assert found is not None
    return found[0]


def confirm(client: Client, asked: Any, code: str) -> Any:
    body = {"challenge_id": asked.json()["data"]["challenge_id"], "code": code}
    return call(client, "POST", "codes/confirm", body)


def reader_client(email: str = EMAIL) -> Client:
    """A browser signed in as a reader who proved `email`."""
    client = Client()
    asked = ask(client, email)
    assert asked.status_code == 201, asked.json()
    done = confirm(client, asked, last_code())
    assert done.status_code == 200, done.json()
    return client


def send_message(client: Client, type: str = "error", **fields: Any) -> str:
    if type == "error":
        fields.setdefault("issue_kind", "other")
    answer = call(client, "POST", "messages", {"type": type, "text": "Looks wrong", **fields})
    assert answer.status_code == 201, answer.json()
    return str(answer.json()["data"]["reference"])


def error(answer: Any) -> str:
    return str(answer.json()["error"]["code"])


def data(answer: Any) -> Any:
    assert answer.status_code in (200, 201), answer.json()
    return answer.json()["data"]


def switch(**states: bool) -> None:
    from django.db import connection

    from pap.accounts import db

    with connection.cursor() as cur:
        db.act_as(cur, db.service_account(cur, "system"))
        for code, is_on in states.items():
            cur.execute("INSERT INTO feature_switch (code, is_on) VALUES (%s, %s)", (code, is_on))
