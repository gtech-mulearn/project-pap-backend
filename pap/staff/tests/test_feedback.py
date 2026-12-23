"""Staff side of reader messages: replies, closing, blocking and the switches."""

from __future__ import annotations

import json
import logging
import uuid
from typing import Any

import pytest
from django.core import mail
from django.core.cache import cache
from django.db import connection
from django.test import Client, override_settings

from pap.accounts.tests.staff import make_user, one, signed_in
from pap.api.works.tests.seed import Seed
from pap.db.models import ReportReply
from pap.reader.tests.helpers import (
    BASE,
    EMAIL,
    ask,
    call,
    confirm,
    data,
    error,
    last_code,
    reader_client,
    send_message,
    switch,
)
from pap.reader.tests.test_ratings import add_work, public, rate
from pap.staff.tests.test_edits import ON, REASON

pytestmark = [pytest.mark.db, pytest.mark.django_db]


@pytest.fixture(autouse=True)
def _on() -> Any:
    cache.clear()
    with override_settings(**ON):
        yield


@pytest.fixture
def work() -> str:
    return add_work(Seed()).public_id


def staff(client: Client, method: str, path: str, body: Any = None) -> Any:
    return call(client, method, f"/staff/v1/{path}", body)


def reply(client: Client, reference: str, text: str = "We checked it.", **more: Any) -> Any:
    body = {"text": text, "reply_key": str(uuid.uuid4()), **more}
    return staff(client, "POST", f"reports/{reference}/reply", body)


def close(client: Client, reference: str, resolution: str, **more: Any) -> Any:
    body = {"resolution": resolution, "reason": REASON, **more}
    return staff(client, "POST", f"reports/{reference}/close", body)


def notes() -> int:
    return int(one("SELECT count(*) FROM correction_note")[0])


# ---------------------------------------------------------------- reading


def test_staff_read_and_filter(client: Client, work: str) -> None:
    anu = reader_client()
    comment = send_message(anu, "comment", target_id=work, text="The road broke again")
    report = send_message(anu)
    listed = data(client.get("/staff/v1/reports?type=comment"))
    assert listed["total"] == 1 and listed["reports"][0]["reference"] == comment
    row = listed["reports"][0]
    assert row["sender"]["email"] == "a***@example.com" and row["sender"]["blocked"] is False
    assert EMAIL not in json.dumps(listed)
    assert [r["reference"] for r in data(client.get("/staff/v1/reports"))["reports"]] == [
        report,
        comment,
    ]
    assert data(client.get("/staff/v1/reports?offset=1"))["reports"][0]["reference"] == comment
    for bad in ("type=praise", "offset=-1", "offset=x", "state=lost"):
        assert client.get(f"/staff/v1/reports?{bad}").status_code == 400, bad


# ---------------------------------------------------------------- replying


def test_a_reply_is_emailed_and_shown_to_the_sender(client: Client, work: str) -> None:
    anu = reader_client()
    reference = send_message(anu, "comment", target_id=work, text="റോഡ്", lang="ml")
    answer = reply(client, reference, "Thank you.\nWe checked it.")
    assert answer.status_code == 201 and data(answer)["delivery"] == "sent"
    sent = mail.outbox[-1]
    assert sent.to == [EMAIL] and reference in sent.subject and "We checked it." in sent.body
    assert "മറുപടി" in sent.subject  # in the language they wrote in
    mine = data(anu.get(f"{BASE}/messages"))[0]
    assert mine["replies"][0]["text"] == "Thank you.\nWe checked it."
    assert "test.admin" not in json.dumps(mine) and "written_by" not in json.dumps(mine)
    assert data(client.get(f"/staff/v1/reports/{reference}"))["replies"][0]["delivery"] == "sent"


def test_a_repeated_click_sends_one_email(client: Client) -> None:
    reference = send_message(reader_client())
    before = len(mail.outbox)
    key = str(uuid.uuid4())
    first, again = (reply(client, reference, reply_key=key) for _ in range(2))
    assert (first.status_code, again.status_code) == (201, 200)
    assert len(mail.outbox) == before + 1 and ReportReply.objects.count() == 1
    other = send_message(reader_client("biju@example.com"))
    assert reply(client, other, reply_key=key).status_code == 400


def test_a_failed_email_keeps_the_reply_and_can_be_sent_again(
    client: Client, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG)
    reference = send_message(reader_client())
    with override_settings(EMAIL_BACKEND="pap.no.such.Backend"):
        answer = data(reply(client, reference))
    assert answer["delivery"] == "failed" and EMAIL not in caplog.text
    path = f"reports/{reference}/replies/{answer['reply_id']}/send"
    before = len(mail.outbox)
    assert data(staff(client, "POST", path))["delivery"] == "sent"
    assert data(staff(client, "POST", path)) == {"delivery": "sent", "changed": False}
    assert len(mail.outbox) == before + 1
    # While one try is under way, a second is refused.
    connection.cursor().execute(
        "UPDATE report_reply SET delivery_code = 'sending', sent_at = NULL, last_attempt_at = now()"
    )
    assert error(staff(client, "POST", path)) == "sending"
    wrong = send_message(reader_client("biju@example.com"))
    elsewhere = f"reports/{wrong}/replies/{answer['reply_id']}/send"
    assert staff(client, "POST", elsewhere).status_code == 404


def test_two_staff_replying_at_once(client: Client) -> None:
    reference = send_message(reader_client())
    assert reply(client, reference, seen_replies=0).status_code == 201
    late = reply(client, reference, "Another answer", seen_replies=0)
    assert error(late) == "changed_meanwhile"
    assert reply(client, reference, "Another answer", seen_replies=1).status_code == 201


def test_replies_that_cannot_be_emailed(client: Client) -> None:
    anu = reader_client()
    reference = send_message(anu)
    data(call(anu, "DELETE", "me"))
    answer = data(reply(client, reference))
    assert answer["delivery"] == "no_email"
    row = data(client.get(f"/staff/v1/reports/{reference}"))
    assert row["sender"]["deleted"] is True and row["sender"]["email"] is None
    second = send_message(reader_client("biju@example.com"))
    switch(email_verification=False)
    assert data(reply(client, second))["delivery"] == "no_email"


def test_reply_refusals(client: Client) -> None:
    reference = send_message(reader_client())
    before = len(mail.outbox)
    for text in ("", "  ", None, "x" * 4001, "call 9847012345"):
        assert reply(client, reference, text).status_code == 400  # type: ignore[arg-type]
    assert reply(client, reference, reply_key="x").status_code == 400
    assert reply(client, reference, subject="x").status_code == 400
    assert reply(client, "RPT-2099-9999").status_code == 404
    preview = call(
        client,
        "POST",
        f"/staff/v1/reports/{reference}/reply?check=1",
        {"text": "x", "reply_key": str(uuid.uuid4())},
    )
    assert preview.status_code == 200 and data(preview)["saved"] is False
    assert len(mail.outbox) == before and ReportReply.objects.count() == 0


def test_only_editors_and_admins_reply() -> None:
    reference = send_message(reader_client())
    for role in ("checker", "extractor"):
        person = signed_in(make_user(f"{role}.k", ((role, "kl"),)))
        assert person.get(f"/staff/v1/reports/{reference}").status_code == 200
        assert reply(person, reference).status_code == 403
    editor = signed_in(make_user("editor.k", (("editor", "kl"),)))
    assert reply(editor, reference).status_code == 201


# ---------------------------------------------------------------- closing


def test_private_endings_leave_nothing_public(client: Client, work: str) -> None:
    anu = reader_client()
    first = send_message(anu, "comment", target_id=work)
    assert error(close(client, first, "answered")) == "no_reply"
    for public_ending in ("explained", "corrected"):
        assert close(client, first, public_ending, note={"en": "x"}).status_code == 400
    assert close(client, first, "answered", note={"en": "x"}).status_code == 400
    data(reply(client, first))
    assert data(close(client, first, "answered"))["state"] == "closed"
    assert error(close(client, first, "answered")) == "closed"
    second = send_message(anu, "comment", target_id=work)
    assert data(close(client, second, "rejected"))["resolution"] == "rejected"
    assert notes() == 0
    assert reply(client, first, "One more thing").status_code == 201  # a closed one can be answered


def test_an_error_report_can_still_end_in_a_public_note(client: Client) -> None:
    seat = Seed().places["ac"].public_id
    reference = send_message(reader_client(), target_id=seat)
    data(close(client, reference, "explained", note={"en": "The figure matches the order."}))
    assert notes() == 1


# ---------------------------------------------------------------- blocking


def test_blocking_and_unblocking(client: Client, work: str) -> None:
    anu, biju = reader_client(), reader_client("biju@example.com")
    data(rate(anu, work, 1))
    data(rate(biju, work, 9))
    reference = send_message(anu)
    reader = data(client.get(f"/staff/v1/reports/{reference}"))["sender"]["id"]
    assert data(staff(client, "POST", f"readers/{reader}/block"))["changed"] is True
    assert data(staff(client, "POST", f"readers/{reader}/block"))["changed"] is False
    assert public(work)["average"] == 9.0 and public(work)["count"] == 1
    assert data(anu.get(f"{BASE}/me")) == {"signed_in": False}
    connection.cursor().execute(
        "UPDATE reader_challenge SET created_at = created_at - interval '2 minutes'"
    )
    asked = ask(anu)
    assert error(confirm(anu, asked, last_code())) == "blocked"
    data(staff(client, "POST", f"readers/{reader}/unblock"))
    assert public(work)["average"] == 5.0
    editor = signed_in(make_user("editor.k", (("editor", "kl"),)))
    assert staff(editor, "POST", f"readers/{reader}/block").status_code == 403
    assert staff(client, "POST", f"readers/{uuid.uuid4()}/block").status_code == 404
    assert staff(client, "POST", f"readers/{reader}/praise").status_code == 404


# ---------------------------------------------------------------- switches


def test_switches_are_seen_by_staff_and_changed_by_admins(client: Client) -> None:
    found = data(client.get("/staff/v1/settings/features"))
    state = {f["code"]: f["is_on"] for f in found["features"]}
    assert state == {
        "email_verification": True,
        "phone_verification": False,
        "ratings": True,
        "comments": True,
        "error_reports": True,
        "right_of_reply": True,
    }
    changed = data(staff(client, "PATCH", "settings/features", {"ratings": False}))
    row = next(f for f in changed["features"] if f["code"] == "ratings")
    assert row["is_on"] is False and row["changed_by"] and row["changed_at"]
    assert data(Client().get(f"{BASE}/settings"))["features"]["ratings"] is False
    data(staff(client, "PATCH", "settings/features", {"ratings": False}))  # no second row
    assert one("SELECT count(*) FROM feature_switch")[0] == 1
    checker = signed_in(make_user("checker.k", (("checker", "kl"),)))
    assert checker.get("/staff/v1/settings/features").status_code == 200
    assert staff(checker, "PATCH", "settings/features", {"ratings": True}).status_code == 403
    for body in ({}, {"praise": True}, {"ratings": "yes"}, {"ratings": 1}, ["ratings"]):
        assert staff(client, "PATCH", "settings/features", body).status_code == 400, body


def test_phone_needs_a_provider_first(client: Client) -> None:
    refused = staff(client, "PATCH", "settings/features", {"phone_verification": True})
    assert error(refused) == "not_set_up"
    with override_settings(SMS_BACKEND="pap.reader.tests.helpers.sms"):
        data(staff(client, "PATCH", "settings/features", {"phone_verification": True}))
        closed = data(
            staff(
                client,
                "PATCH",
                "settings/features",
                {"phone_verification": False, "email_verification": False},
            )
        )
    assert closed["sending_possible"] is False
