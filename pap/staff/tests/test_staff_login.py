"""What the staff API's database login (staff_edit, alter 0027) must never be able to do.

What it can do is tested by every other staff test: pap/conftest.py runs each /staff/v1/ call
as this login."""

from __future__ import annotations

import pytest
from django.conf import settings
from django.db import ProgrammingError, connection, transaction
from django.test import Client, override_settings

from pap.ingest.projector import BUILDERS
from pap.staff.registry import KINDS
from pap.staff.tests.test_edits import ON

pytestmark = [pytest.mark.db, pytest.mark.django_db]


@pytest.mark.parametrize(
    "statement",
    [
        "DROP TABLE claim",
        "TRUNCATE claim",
        "ALTER TABLE claim DISABLE TRIGGER USER",
        "CREATE TABLE extra (id int)",
        "SELECT pap_create_state_partition('tn')",
        "SET LOCAL session_replication_role = replica",
        "UPDATE claim SET value = NULL",
        "DELETE FROM claim",
        "UPDATE claim_event SET created_at = now()",
        "DELETE FROM claim_event",
        "DELETE FROM source_record",
        "UPDATE source_record SET title = NULL",
        "DELETE FROM entity",
        "DELETE FROM merge_log",
        "DELETE FROM auth_event",
        'DELETE FROM "user"',
        "UPDATE roles SET code = code",
        "INSERT INTO roles DEFAULT VALUES",
        "SELECT 1 FROM reader_challenge",
        "SELECT token_hash FROM reader_session",
        "DELETE FROM schema_history",
    ],
)
def test_the_staff_login_is_refused(statement: str) -> None:
    with (
        pytest.raises(ProgrammingError, match=r"permission denied|must be owner"),
        transaction.atomic(),
        connection.cursor() as cursor,
    ):
        cursor.execute("SET LOCAL ROLE staff_edit")
        cursor.execute(statement)


def test_the_staff_login_may_add_every_kind_of_record() -> None:
    """A new kind, or a new projection, without a grant in its alter fails here."""
    needed = {code: "INSERT" for code, kind in KINDS.items() if kind.can_create}
    needed.update({target.table: "INSERT, UPDATE, DELETE" for target in BUILDERS.values()})
    missing = []
    with connection.cursor() as cursor:
        for table, rights in needed.items():
            for right in ("SELECT", *rights.split(", ")):
                cursor.execute("SELECT has_table_privilege('staff_edit', %s, %s)", (table, right))
                if cursor.fetchone() != (True,):
                    missing.append((table, right))
    assert missing == []


def test_the_staff_login_has_no_special_powers() -> None:
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT rolsuper, rolcreaterole, rolcreatedb, rolreplication, rolbypassrls, "
            "(SELECT count(*) FROM pg_class c WHERE c.relowner = r.oid), "
            "(SELECT count(*) FROM pg_auth_members m WHERE m.member = r.oid) "
            "FROM pg_roles r WHERE rolname = 'staff_edit'"
        )
        assert cursor.fetchone() == (False, False, False, False, False, 0, 0)


@override_settings(**ON, STAFF_ALLOWED_ORIGINS=["https://console.example"])
def test_only_the_console_may_read_staff_answers_in_a_browser(client: Client) -> None:
    listed = client.get("/staff/v1/kinds", HTTP_ORIGIN="https://console.example")
    assert listed["Access-Control-Allow-Origin"] == "https://console.example"
    assert "Origin" in listed["Vary"]
    other = client.get("/staff/v1/kinds", HTTP_ORIGIN="https://evil.example")
    assert "Access-Control-Allow-Origin" not in other


@override_settings(**ON, STAFF_ALLOWED_ORIGINS=["*"], UPLOAD_ALLOWED_ORIGINS=["*"])
def test_a_star_opens_the_staff_api_to_nobody(client: Client) -> None:
    for path in ("/staff/v1/kinds", "/staff/v1/collection-uploads"):
        answer = client.options(path, HTTP_ORIGIN="https://evil.example")
        assert "Access-Control-Allow-Origin" not in answer, path


def test_the_settings_never_hold_a_star() -> None:
    assert "*" not in settings.STAFF_ALLOWED_ORIGINS + settings.UPLOAD_ALLOWED_ORIGINS
