"""The activity log: who did what, across records, accounts, settings and registers."""

from __future__ import annotations

from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from django.db import connection
from django.test import Client, override_settings
from django.utils import timezone

from pap.accounts import db
from pap.accounts.tests.staff import make_user, signed_in
from pap.api.tests import pages
from pap.staff.activity import _READERS, _STREAMS, ACTIONS
from pap.staff.tests.conftest import ADMIN
from pap.staff.tests.test_edits import ON, REASON, bare_person, person_id, send, url

pytestmark = [pytest.mark.db, pytest.mark.django_db]
LOG = "/staff/v1/activity"


@pytest.fixture
def loaded(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    pages.load(tmp_path)
    pages.read_after_load(monkeypatch)


def log(client: Client, **params: Any) -> dict[str, Any]:
    answer = client.get(LOG, {"page_size": "200", **params})
    assert answer.status_code == 200, answer.content
    found: dict[str, Any] = answer.json()["data"]
    return found


def run(query: str, params: tuple[Any, ...] = (), acting: Any = None) -> None:
    with connection.cursor() as cur:
        db.act_as(cur, acting or db.service_account(cur, "system"))
        cur.execute(query, params)


@override_settings(**ON)
def test_only_admins_read_the_log(loaded: None) -> None:
    for role in ("editor", "checker", "extractor"):
        answer = signed_in(make_user(f"{role}.log", ((role, "kl"),))).get(LOG)
        assert answer.status_code == 403, role
        assert answer.json()["error"]["code"] == "role_required"
    assert Client().get(LOG).status_code == 401


@override_settings(**ON)
def test_an_edit_and_a_verified_click_name_the_person(client: Client, loaded: None) -> None:
    pid = person_id("Test Candidate One")
    editor = signed_in(make_user("edit.or", (("editor", "kl"),)))
    checker = signed_in(make_user("check.er", (("checker", "kl"),)))
    body = {"values": {"honorific": "Dr."}, "reason": REASON}
    assert send(editor, "patch", url(pid), body).status_code == 200
    done = send(checker, "post", url(pid, "/verify"), {"fields": ["honorific"]})
    assert done.status_code == 200, done.content

    [edit] = log(client, by="edit.or", area="records")["entries"]
    assert (edit["action"], edit["area"]) == ("changed", "records")
    assert edit["by"]["username"] == "edit.or" and edit["by"]["kind"] == "person"
    assert edit["subject"]["id"] == pid and edit["subject"]["label"] == "Test Candidate One"
    assert edit["field"] == {"key": "honorific", "label": "Title"}
    assert (edit["before"]["value"], edit["after"]["value"]) == ("Smt.", "Dr.")
    assert edit["reason"] == {"en": REASON}
    assert edit["source"]["id"] and edit["last_change_only"] is False

    [click] = log(client, by="check.er", action="verified")["entries"]
    assert click["claim_id"] == edit["claim_id"]
    assert click["before"] is None and click["after"]["value"] == "Dr."


@override_settings(**ON)
def test_withdrawing_and_restoring(client: Client, loaded: None) -> None:
    pid = bare_person("Test Log Person")
    body = {"reason": "Loaded twice by mistake.", "accept_warnings": ["hides_public_page"]}
    assert send(client, "delete", url(pid), body).status_code == 200
    assert send(client, "post", url(pid, "/restore"), {"reason": REASON}).status_code == 200
    gone = log(client, action="withdrawn")["entries"]
    back = log(client, action="restored")["entries"]
    assert [e["subject"]["id"] for e in gone] == [pid]
    # Records loaded as live hold a first `withdrawn: false`; that is not a restore.
    assert [e["subject"]["id"] for e in back] == [pid]
    assert gone[0]["field"]["label"] == "Withdrawn" and gone[0]["by"]["username"] == ADMIN


@override_settings(**ON)
def test_a_merge_names_both_people(client: Client, loaded: None) -> None:
    gone, kept = bare_person("Test Twin One"), bare_person("Test Twin Two")
    run(
        "INSERT INTO merge_log (action_code, from_person_id, into_person_id, reason) "
        "SELECT 'merge', f.id, i.id, '{\"en\": \"Same person.\"}' FROM entity f, entity i "
        "WHERE f.public_id = %s AND i.public_id = %s",
        (gone, kept),
    )
    [entry] = log(client, action="merged")["entries"]
    assert entry["before"] == {"value": gone, "label": "Test Twin One"}
    assert entry["after"] == {"value": kept, "label": "Test Twin Two"}
    assert entry["reason"] == {"en": "Same person."}


@override_settings(**ON)
def test_account_events_hold_no_contact_detail(client: Client) -> None:
    email = "log.person@example.org"
    made = send(
        client,
        "post",
        "/staff/v1/users",
        {
            "username": "log.person",
            "display_name": "Log Person",
            "email": email,
            "password": "Long enough test pass 2032",
            "roles": [{"role": "checker", "state": "kl"}],
        },
    )
    assert made.status_code in (200, 201), made.content
    with connection.cursor() as cur:
        db.event(cur, "sign_in_failed", None, details={"reason": "unknown"})
        db.event(cur, "sign_in_ok", make_user("signs.in"), details={"mfa": False})
    answer = client.get(LOG, {"area": "accounts"})
    assert email not in answer.content.decode()
    entries = {e["action"]: e for e in answer.json()["data"]["entries"]}
    assert entries["user_created"]["by"]["username"] == ADMIN
    assert entries["user_created"]["subject"]["label"] == "log.person"
    assert entries["role_granted"]["details"]["role"] == "checker"
    assert entries["sign_in_ok"]["by"]["username"] == "signs.in"
    failed = entries["sign_in_failed"]  # nobody knows who typed it
    assert failed["by"] is None and failed["subject"] is None
    assert failed["details"] == {"cause": "unknown"} and failed["reason"] is None


@override_settings(**ON)
def test_settings_and_registers(client: Client, loaded: None) -> None:
    for on in ("true", "false"):
        run("INSERT INTO feature_switch (code, is_on) VALUES ('ratings', %s)", (on,))
        run(
            "INSERT INTO map_setting (state_code, code, value, reason) "
            "VALUES ('kl', 'enabled', %s::jsonb, '{\"en\": \"Trial.\"}')",
            (on,),
        )
    switched = log(client, area="settings")["entries"]
    assert len(switched) == 4
    newest = next(e for e in switched if e["action"] == "map_setting_changed")
    assert (newest["before"], newest["after"]) == ({"value": True}, {"value": False})
    assert newest["reason"] == {"en": "Trial."} and newest["state"] == "kl"

    run("INSERT INTO topic (code, label) VALUES ('log_topic', '{\"en\": \"Log topic\"}')")
    run("UPDATE topic SET label = '{\"en\": \"New label\"}' WHERE code = 'log_topic'")
    [topic] = log(client, action="topic_changed")["entries"]
    assert topic["subject"]["label"] == "New label" and topic["last_change_only"] is True


@override_settings(**ON)
def test_a_readers_words_never_show(client: Client) -> None:
    run(
        "INSERT INTO report (submission_key, public_reference, report_type_code, description, "
        "workflow_state_code) VALUES (gen_random_uuid(), 'RPT-2031-0001', 'correction', "
        "'{\"en\": \"Private words.\"}', 'received')"
    )
    assert log(client, action="report_handled")["total"] == 0  # nobody handled it yet
    run("UPDATE report SET workflow_state_code = 'checked'")
    answer = client.get(LOG, {"action": "report_handled"})
    assert "Private words" not in answer.content.decode()
    [entry] = answer.json()["data"]["entries"]
    assert entry["subject"]["id"] == "RPT-2031-0001"
    assert entry["details"]["state_now"] == "checked"


@override_settings(**ON)
def test_filters_order_and_pages(client: Client, loaded: None) -> None:
    everything = log(client)
    assert everything["total"] > 20
    times = [e["at"] for e in everything["entries"]]
    assert times == sorted(times, reverse=True)
    first = log(client, page_size="7")["entries"]
    second = log(client, page_size="7", page="2")["entries"]
    seen = [(e["id"], e["action"]) for e in first + second]
    assert seen == [(e["id"], e["action"]) for e in everything["entries"][:14]]

    people = log(client, kind="person")["entries"]
    assert people and {e["subject"]["kind"] for e in people} == {"person"}
    services = log(client, by_kind="service")["entries"]
    assert services and {e["by"]["kind"] for e in services} == {"service"}
    assert {e["state"] for e in log(client, state="kl")["entries"]} == {"kl"}

    # The fixture sets the clock to 2032; rows carry the database's own date, read in India.
    today = timezone.localtime(datetime.fromisoformat(times[0])).date()
    assert log(client, **{"from": today.isoformat(), "to": today.isoformat()})["total"]
    assert log(client, **{"from": (today + timedelta(days=1)).isoformat()})["total"] == 0
    assert log(client, to=(today - timedelta(days=1)).isoformat())["total"] == 0

    for wrong in (
        {"area": "nope"}, {"action": "nope"}, {"area": "accounts", "action": "merged"},
        {"kind": "nope"}, {"by": "nobody.here"}, {"by_kind": "robot"}, {"from": "yesterday"},
        {"to": "9999-12-31"}, {"page": "0"},
    ):  # fmt: skip
        assert client.get(LOG, wrong).status_code == 400, wrong


@override_settings(**ON)
def test_every_action_can_be_asked_for(client: Client) -> None:
    for area, actions in ACTIONS.items():
        for action in actions:
            assert log(client, area=area, action=action)["total"] >= 0
    assert [a["code"] for a in log(client)["options"]["areas"]] == list(ACTIONS) == list(_STREAMS)


@override_settings(**ON)
def test_every_reader_query_runs(client: Client) -> None:
    """Rows of the rarer tables need long set-ups: at least their queries must be valid."""
    from pap.staff.edits import Editor
    from pap.staff.lists import Lists

    with connection.cursor() as cur:
        lists = Lists(Editor(cur, connection.connection))
        for name, read in _READERS.items():
            assert read(lists, ["00000000-0000-0000-0000-000000000000"]) == {}, name
