"""What each database login may do (alter 0025): the whole reader flow runs as reader_intake,
which can touch nothing else, and the public login sees scores without who gave them."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager

import pytest
from django.db import ProgrammingError, connection, transaction
from django.test import Client

from pap.api.works.tests.seed import Seed
from pap.reader import service
from pap.reader.tests.helpers import BASE, call, data, reader_client, send_message
from pap.reader.tests.test_ratings import add_work

pytestmark = [pytest.mark.db, pytest.mark.django_db]


@contextmanager
def login(role: str) -> Iterator[None]:
    with connection.cursor() as cur:
        cur.execute(f"SET ROLE {role}")
        try:
            yield
        finally:
            cur.execute("RESET ROLE")


def allowed(sql: str) -> bool:
    try:
        with transaction.atomic(), connection.cursor() as cur:
            cur.execute(sql)
    except ProgrammingError as exc:
        assert "permission denied" in str(exc)
        return False
    return True


def test_the_reader_login_can_do_the_whole_flow_and_nothing_else() -> None:
    work = add_work(Seed()).public_id
    with login("reader_intake"):
        client = reader_client()
        data(call(client, "PUT", f"works/{work}/rating", {"score": 7}))
        data(call(client, "PUT", f"works/{work}/rating", {"score": 8}))
        data(client.get(f"{BASE}/works/{work}/rating"))
        send_message(client, "comment", target_id=work)
        assert len(data(client.get(f"{BASE}/messages"))) == 1
        data(call(client, "DELETE", f"works/{work}/rating"))
        call(client, "POST", "sign-out")
        service.clean_up()
        for sql in (
            "SELECT 1 FROM claim",
            "SELECT 1 FROM user_credential",
            'SELECT email_sha256 FROM "user"',
            "UPDATE report SET workflow_state_code = 'checked'",
            "DELETE FROM report",
            "INSERT INTO feature_switch (code, is_on) VALUES ('ratings', false)",
            "UPDATE entity SET state_code = 'in'",
            "INSERT INTO report_reply (report_id, reply_key, body) VALUES (null, null, 'x')",
            "SELECT created_by FROM report_reply",
        ):
            assert not allowed(sql), sql


def test_the_reader_login_can_delete_an_account() -> None:
    with login("reader_intake"):
        data(call(reader_client(), "DELETE", "me"))


def test_the_public_login_sees_scores_only() -> None:
    work = add_work(Seed()).public_id
    data(call(reader_client(), "PUT", f"works/{work}/rating", {"score": 7}))
    with login("pap_read"):
        assert data(Client().get(f"/api/v1/works/{work}/rating"))["average"] == 7.0
        for sql in (
            "SELECT reader_id FROM work_rating",
            "SELECT created_at FROM work_rating",
            "INSERT INTO work_rating (score) VALUES (1)",
            "SELECT 1 FROM reader",
            "SELECT 1 FROM reader_challenge",
            "SELECT 1 FROM reader_session",
            "SELECT 1 FROM report",
            "SELECT 1 FROM report_reply",
            "SELECT created_by FROM feature_switch",
        ):
            assert not allowed(sql), sql


def test_the_retired_intake_login_has_nothing_left() -> None:
    with login("report_intake"):
        assert not allowed("SELECT 1 FROM report") and not allowed("SELECT id FROM entity")
