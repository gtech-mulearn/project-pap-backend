"""Private messages: who may send what, what is refused, and that nobody else can read them."""

from __future__ import annotations

from typing import Any

import pytest
from django.test import Client

from pap.api.works.tests.seed import Seed
from pap.db.models import Report
from pap.reader.tests.helpers import (
    BASE,
    call,
    data,
    error,
    reader_client,
    send_message,
    switch,
)
from pap.reader.tests.test_ratings import add_work

pytestmark = [pytest.mark.db, pytest.mark.django_db]

KEY = "0f0e7d6c-5b4a-4398-8877-665544332211"
DOCUMENT = "https://example.org/order.pdf"


def post(client: Client, **body: Any) -> Any:
    return call(client, "POST", "messages", body)


def report(reference: str) -> Report:
    return Report.objects.get(public_reference=reference)


def test_each_kind_is_stored_for_staff() -> None:
    seed = Seed()
    work = add_work(seed)
    person = seed.entity("pap-person:0190aaaa-0000-7000-8000-000000000001", "person")
    client = reader_client()
    wrong = report(
        send_message(
            client,
            issue_kind="record_missing",
            page_path="/en/kl/ac/2008/77?tab=1",
            target_id=seed.places["ac"].public_id,
            document_url=DOCUMENT,
        )
    )
    assert (wrong.report_type_code, wrong.page_path) == ("missing_source", "/en/kl/ac/2008/77")
    comment = report(
        send_message(client, "comment", target_id=work.public_id, lang="ml", text="റോഡ്")
    )
    assert comment.report_type_code == "comment" and comment.description == {"ml": "റോഡ്"}
    reply = report(
        send_message(
            client,
            "right_of_reply",
            target_id=person.public_id,
            sender_role="representative",
            document_url=DOCUMENT,
        )
    )
    assert reply.sender_role_code == "representative" and reply.reader_id == comment.reader_id
    numbers = [int(r.public_reference[-4:]) for r in (wrong, comment, reply)]
    assert numbers == [numbers[0], numbers[0] + 1, numbers[0] + 2]


def test_refusals() -> None:
    seed = Seed()
    work = add_work(seed).public_id
    seat = seed.places["ac"].public_id
    client = reader_client()
    error_report = {"type": "error", "issue_kind": "other", "text": "x"}
    reply = {
        "type": "right_of_reply",
        "text": "x",
        "sender_role": "party_office",
        "target_id": seat,
        "document_url": DOCUMENT,
    }
    cases: list[tuple[dict[str, Any], str]] = [
        ({}, "type must be one of"),
        ({"type": "praise"}, "type must be one of"),
        ({**error_report, "issue_kind": "nope"}, "issue_kind must be one of"),
        ({**error_report, "text": "   "}, "description is required"),
        ({**error_report, "text": "x" * 2001}, "longer than 2000"),
        ({**error_report, "text": "a\x00b"}, "cannot be stored"),
        ({**error_report, "text": "call 9847012345"}, "phone number"),
        ({**error_report, "text": "write to a@example.com"}, "email address"),
        ({**error_report, "email": "a@example.com"}, "unknown field(s): email"),
        ({**error_report, "document_url": "javascript:alert(1)"}, "http:// or https://"),
        ({**error_report, "document_url": "https://eci.gov.in@evil.example/"}, "plain web link"),
        ({**error_report, "target_id": "pap-nothing:1"}, "not a record on this site"),
        ({**error_report, "lang": "fr"}, "lang must be en or ml"),
        ({"type": "comment", "text": "x"}, "target_id is required"),
        ({"type": "comment", "text": "x", "target_id": seat}, "only about a work"),
        ({"type": "comment", "text": "x", "target_id": work, "document_url": DOCUMENT}, "unknown"),
        ({**reply}, "only about a person or party"),
        ({**reply, "sender_role": "friend"}, "sender_role must be one of"),
        ({**reply, "document_url": None}, "needs a link to an official document"),
    ]
    for body, expected in cases:
        answer = post(client, **body)
        assert answer.status_code == 400, body
        assert expected in answer.json()["error"]["message"], body
    assert call(client, "POST", "messages", ["x"]).status_code == 400
    assert Report.objects.count() == 0


def test_the_same_message_sent_twice_is_stored_once() -> None:
    client = reader_client()
    body = {"type": "error", "issue_kind": "other", "text": "x", "submission_key": KEY}
    first, again = post(client, **body), post(client, **body)
    assert (first.status_code, again.status_code) == (201, 200)
    assert data(first) == data(again) and Report.objects.count() == 1
    other = post(reader_client("biju@example.com"), **body)
    assert other.status_code == 409  # and does not hand over the first person's reference
    assert "RPT-" not in other.content.decode()


def test_html_is_kept_as_plain_text() -> None:
    client = reader_client()
    send_message(client, text="<script>alert(1)</script>")
    listed = client.get(f"{BASE}/messages")
    assert data(listed)[0]["text"] == "<script>alert(1)</script>"
    assert listed["Content-Type"].startswith("application/json")


def test_people_see_only_their_own() -> None:
    anu, biju = reader_client(), reader_client("biju@example.com")
    mine = send_message(anu, text="Anu's private words")
    send_message(biju)
    assert [m["reference"] for m in data(anu.get(f"{BASE}/messages"))] == [mine]
    assert mine not in biju.get(f"{BASE}/messages").content.decode()
    assert Client().get(f"{BASE}/messages").status_code == 401


def test_no_public_answer_holds_a_message() -> None:
    work = add_work(Seed()).public_id
    client = reader_client()
    send_message(client, "comment", target_id=work, text="Zebracrossing broke")
    paths = (f"works/{work}", f"works/{work}/rating", "works", "changes", "search?q=Zebracrossing")
    for path in paths:
        answer = Client().get(f"/api/v1/{path}")
        assert answer.status_code == 200, path
        body = answer.json()
        body.pop("links"), body.pop("meta")
        assert "Zebracrossing" not in str(body), path


def test_ten_an_hour() -> None:
    client = reader_client()
    for _ in range(10):
        send_message(client)
    assert post(client, type="error", issue_kind="other", text="x").status_code == 429
    send_message(reader_client("biju@example.com"))


@pytest.mark.parametrize(
    ("code", "kind"),
    [("comments", "comment"), ("error_reports", "error"), ("right_of_reply", "right_of_reply")],
)
def test_each_kind_has_its_switch(code: str, kind: str) -> None:
    seed = Seed()
    bodies: dict[str, dict[str, Any]] = {
        "comment": {"target_id": add_work(seed).public_id},
        "error": {"issue_kind": "other"},
        "right_of_reply": {
            "target_id": seed.entity("pap-party:x", "party", "in").public_id,
            "sender_role": "party_office",
            "document_url": DOCUMENT,
        },
    }
    client = reader_client()
    earlier = send_message(client, kind, **bodies[kind])
    switch(**{code: False})
    for name, extra in bodies.items():
        answer = post(client, type=name, text="x", **extra)
        assert (answer.status_code == 409) == (name == kind), name
        if name == kind:
            assert error(answer) == "feature_off"
    assert earlier in client.get(f"{BASE}/messages").content.decode()  # old ones stay readable


def test_the_old_anonymous_address_says_where_to_go() -> None:
    answer = call(Client(), "POST", "/api/v1/reports", {"issue_kind": "other"})
    assert answer.status_code == 410 and error(answer) == "gone"
    assert Client().get("/api/v1/reports").status_code == 405
