"""Verification in the collection sheet (template 2.1): a ticked row, checked by a checker,
loads verified; anything less loads unverified and goes to the review console."""

from __future__ import annotations

import io
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any
from uuid import uuid4

import pytest
from django.core.management import call_command
from django.core.management.base import CommandError
from django.db import connection

from pap.ingest.collection import values
from pap.ingest.collection.constants import VERIFY_COLUMNS
from pap.ingest.collection.reader import Collection, read_collection
from pap.ingest.collection.spec import load_spec
from pap.ingest.tests import collection_factory as factory
from pap.util.emails import email_sha256

CHECKER = "checker@example.org"
STAMP = "2026-12-16T10:30:00+05:30"
PROMISE_CLAIMS = (
    "SELECT c.id FROM claim c JOIN entity e ON e.id = c.entity_id "
    "WHERE e.entity_type_code = 'promise' "
    "AND NOT EXISTS (SELECT 1 FROM claim s WHERE s.supersedes_claim_id = c.id)"
)


def _tick(data: factory.Rows, tab: str = "Promises", email: str | None = CHECKER) -> None:
    data[tab][0].update(is_verified=True, verified_by=email, verified_at=STAMP)


def _read(tmp_path: Path, data: factory.Rows, **kw: Any) -> Collection:
    return read_collection(factory.write(tmp_path / "c.xlsx", data, **kw))


def _warnings(found: Collection) -> list[str]:
    return [str(i) for i in found.issues if i.level == "warn"]


# ---------------------------------------------------------------- the template


def test_every_tab_that_cites_a_source_has_the_verification_columns() -> None:
    spec = load_spec()
    assert spec.version == "2.1"
    with_columns = {
        name for name, tab in spec.tabs.items() if "is_verified" in {c.key for c in tab.columns}
    }
    assert len(with_columns) == 35
    assert with_columns.isdisjoint({"Sources", "RTI requests", "RTI replies", "Coverage"})
    promises = spec.tabs["Promises"]
    assert [c.key for c in promises.columns][-3:] == list(VERIFY_COLUMNS)
    assert promises.column("verified_by").private  # the email never goes into the audit row
    assert not any(promises.column(k).required for k in VERIFY_COLUMNS)


@pytest.mark.parametrize(
    ("cell", "expected"),
    [(True, True), (False, False), ("TRUE", True), ("no", False), ("1", True)],
)
def test_a_tick_reads_as_true_or_false(cell: Any, expected: bool) -> None:
    assert values.tick(cell) == (expected, None)


def test_a_tick_that_is_not_one_is_a_problem() -> None:
    value, problem = values.tick("checked")
    assert value is None and problem and "expected a tick" in problem


def test_verified_at_keeps_its_offset_and_defaults_to_india_time() -> None:
    india = timezone(timedelta(hours=5, minutes=30))
    assert values.date_time(STAMP) == (datetime(2026, 12, 16, 10, 30, tzinfo=india), None)
    assert values.date_time("2026-12-16 10:30:00")[0] == datetime(
        2026, 12, 16, 10, 30, tzinfo=india
    )
    assert values.date_time(datetime(2026, 12, 16, 10, 30))[0].utcoffset() == timedelta(
        hours=5, minutes=30
    )
    value, problem = values.date_time("yesterday")
    assert value is None and problem


# ---------------------------------------------------------------- reading


def test_unticked_boxes_on_empty_rows_are_not_rows(tmp_path: Path) -> None:
    data = factory.rows()
    # Every pre-filled row of the sheet shows an unticked box (FALSE).
    data["Promises"] += [{"row_ref": f"PROM-{n:04d}", "is_verified": False} for n in range(2, 40)]
    found = _read(tmp_path, data)
    assert len(found.rows["Promises"]) == 1
    assert [i for i in found.issues if i.level == "skip"] == []


def test_a_file_from_the_older_template_reads_without_warnings(tmp_path: Path) -> None:
    found = _read(tmp_path, factory.rows(), version="2.0", drop=frozenset(VERIFY_COLUMNS))
    assert found.version == "2.0" and not found.rejected
    assert not any("verif" in i for i in _warnings(found))
    assert found.ok("Promises")[0].get("is_verified") is None


def test_a_tick_without_an_email_loads_unverified(tmp_path: Path) -> None:
    data = factory.rows()
    _tick(data, email=None)
    found = _read(tmp_path, data)
    row = found.ok("Promises")[0]
    assert row.get("is_verified") is False
    assert any("'Verified by' is empty" in i for i in _warnings(found))


def test_a_tick_with_something_other_than_an_email_loads_unverified(tmp_path: Path) -> None:
    data = factory.rows()
    _tick(data, email="the checker")
    found = _read(tmp_path, data)
    assert found.ok("Promises")[0].get("is_verified") is False
    assert any("not an email address" in i for i in _warnings(found))


def test_an_email_on_an_unticked_row_is_dropped(tmp_path: Path) -> None:
    data = factory.rows()
    data["Promises"][0].update(is_verified=False, verified_by=CHECKER, verified_at=STAMP)
    row = _read(tmp_path, data).ok("Promises")[0]
    assert (row.get("verified_by"), row.get("verified_at")) == (None, None)


# ---------------------------------------------------------------- loading


def _query(query: str, *params: Any) -> list[tuple[Any, ...]]:
    with connection.cursor() as cursor:
        cursor.execute(query, params)
        return [tuple(r) for r in cursor.fetchall()]


def _count(query: str, *params: Any) -> int:
    return int(_query(query, *params)[0][0])


def _load(path: Path, *args: str) -> str:
    out = io.StringIO()
    call_command("load_collection", str(path), *args, "--all", stdout=out)
    return out.getvalue()


def _make_checker(
    email: str = CHECKER,
    *,
    state: str = "kl",
    role: str = "checker",
    active: bool = True,
    expired: bool = False,
) -> str:
    """A human account with the email's hash and one role grant (as the database manager
    would set it up)."""
    with connection.cursor() as cursor:
        cursor.execute("SELECT id FROM \"user\" WHERE service_key = 'system'")
        cursor.execute("SELECT set_config('pap.user_id', %s, true)", (str(cursor.fetchone()[0]),))
        cursor.execute(
            'INSERT INTO "user" (account_kind_code, auth_issuer, auth_subject, display_name, '
            "email_sha256, is_active) VALUES ('human', 'https://id.example.org', %s, "
            "'Test checker', %s, %s) RETURNING id",
            (uuid4().hex, email_sha256(email), active),
        )
        user_id = str(cursor.fetchone()[0])
        cursor.execute(
            "INSERT INTO user_link_role (user_id, role_id, state_code, starts_at, expires_at) "
            "SELECT %s, id, %s, now() - interval '2 days', "
            "CASE WHEN %s THEN now() - interval '1 day' END FROM roles WHERE code = %s",
            (user_id, state, expired, role),
        )
    return user_id


def _verified_by(user_id: str) -> int:
    return _count(
        "SELECT count(*) FROM claim_event WHERE event_type_code = 'verified' AND created_by = %s",
        user_id,
    )


@pytest.mark.db
@pytest.mark.django_db
def test_a_ticked_row_loads_verified_in_the_checkers_name(tmp_path: Path) -> None:
    checker = _make_checker()
    data = factory.rows()
    _tick(data)
    output = _load(factory.write(tmp_path / "c.xlsx", data))

    assert "uploading the same file again adds nothing" in output
    promise_claims = _query(PROMISE_CLAIMS)
    assert promise_claims
    # Every current claim of the ticked promise is verified, by the checker, once.
    assert _verified_by(checker) == len(promise_claims)
    assert _count(
        "SELECT count(*) FROM claim_event WHERE claim_id = ANY(%s::uuid[])",
        [str(c[0]) for c in promise_claims],
    ) == len(promise_claims)
    # Rows nobody ticked stay unverified.
    assert _count("SELECT count(*) FROM claim_event") == len(promise_claims)
    reason = _query("SELECT reason->>'en' FROM claim_event LIMIT 1")[0][0]
    assert STAMP in reason


@pytest.mark.db
@pytest.mark.django_db
def test_the_email_is_never_stored(tmp_path: Path) -> None:
    _make_checker()
    data = factory.rows()
    _tick(data)
    _load(factory.write(tmp_path / "c.xlsx", data))
    for query in (
        "SELECT count(*) FROM import_row WHERE mapped_values::text ILIKE %s",
        "SELECT count(*) FROM claim_event WHERE reason::text ILIKE %s",
        "SELECT count(*) FROM claim WHERE value::text ILIKE %s",
    ):
        assert _count(query, f"%{CHECKER}%") == 0
    # The check is not empty: the address is in the sheet that was loaded.
    assert _count("SELECT count(*) FROM claim_event") > 0


@pytest.mark.db
@pytest.mark.django_db
def test_loading_the_ticked_file_again_adds_nothing(tmp_path: Path) -> None:
    checker = _make_checker()
    data = factory.rows()
    _tick(data)
    path = factory.write(tmp_path / "c.xlsx", data)
    _load(path)
    first = _verified_by(checker)
    _load(path)
    assert _verified_by(checker) == first


@pytest.mark.db
@pytest.mark.django_db
def test_a_check_run_verifies_nothing(tmp_path: Path) -> None:
    _make_checker()
    data = factory.rows()
    _tick(data)
    _load(factory.write(tmp_path / "c.xlsx", data), "--check")
    assert _count("SELECT count(*) FROM claim_event") == 0


@pytest.mark.db
@pytest.mark.django_db
@pytest.mark.parametrize(
    "who",
    [
        {"email": "someone.else@example.org"},  # no account with this email
        {"role": "editor"},  # an account, but not a checker
        {"active": False},  # a deactivated account
        {"expired": True},  # the checker grant has ended
    ],
)
def test_a_row_ticked_by_someone_who_is_not_a_checker_loads_unverified(
    tmp_path: Path, who: dict[str, Any]
) -> None:
    _make_checker(**{"email": CHECKER, **who})
    data = factory.rows()
    _tick(data)
    output = _load(factory.write(tmp_path / "c.xlsx", data))
    assert "not an active checker" in output
    assert _count("SELECT count(*) FROM claim_event") == 0
    assert _query(PROMISE_CLAIMS)  # the promise itself is loaded


@pytest.mark.db
@pytest.mark.django_db
def test_a_changed_value_is_verified_and_the_old_one_left_alone(tmp_path: Path) -> None:
    checker = _make_checker()
    _load(factory.write(tmp_path / "a.xlsx"))  # first upload: nobody ticked it
    data = factory.rows()
    data["Promises"][0]["target_quantity"] = 600
    _tick(data)
    _load(factory.write(tmp_path / "b.xlsx", data))

    old, new = _query(
        "SELECT c.id FROM claim c JOIN entity e ON e.id = c.entity_id "
        "WHERE e.entity_type_code = 'promise' AND c.field_key = 'target_quantity' "
        "ORDER BY c.chain_seq"
    )
    verified = {
        r[0] for r in _query("SELECT claim_id FROM claim_event WHERE created_by = %s", checker)
    }
    assert new[0] in verified
    assert old[0] not in verified  # superseded: the checker looked at the new value
    assert _verified_by(checker) == len(_query(PROMISE_CLAIMS))


# ---------------------------------------------------------------- the hash command


def test_the_hash_command_prints_the_stored_form() -> None:
    out = io.StringIO()
    call_command("staff_email_hash", "  Checker@Example.ORG ", stdout=out)
    assert out.getvalue().strip() == email_sha256(CHECKER)


def test_the_hash_command_refuses_something_that_is_not_an_email() -> None:
    with pytest.raises(CommandError, match="not an email"):
        call_command("staff_email_hash", "checker")
