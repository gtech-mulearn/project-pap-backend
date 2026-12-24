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
    # What is sent, part of the message, and the field it is shown beside.
    cases: list[tuple[dict[str, Any], str, str | list[str]]] = [
        ({}, "type must be one of", "type"),
        ({"type": "praise"}, "type must be one of", "type"),
        ({**error_report, "issue_kind": "nope"}, "issue_kind must be one of", "issue_kind"),
        ({**error_report, "text": "   "}, "Write your message.", "text"),
        ({**error_report, "text": "x" * 2001}, "longer than 2,000 characters", "text"),
        ({**error_report, "text": "a\x00b"}, "cannot be stored", "text"),
        ({**error_report, "text": "call 9847012345"}, "phone number", "text"),
        (
            {**error_report, "text": "write to a@example.com"},
            "Your message contains an email address. Please remove it: ",
            "text",
        ),
        ({**error_report, "email": "a@example.com"}, "unknown field(s): email", ["email"]),
        (
            {**error_report, "document_url": "javascript:alert(1)"},
            "http:// or https://",
            "document_url",
        ),
        (
            {**error_report, "document_url": "https://eci.gov.in@evil.example/"},
            "plain web link",
            "document_url",
        ),
        ({**error_report, "target_id": "pap-nothing:1"}, "not a record on this site", "target_id"),
        ({**error_report, "type": ["error"]}, "type must be one of", "type"),
        ({**error_report, "issue_kind": {}}, "issue_kind must be one of", "issue_kind"),
        ({**error_report, "page_path": "x"}, "must be a site path", "page_path"),
        ({**error_report, "submission_key": "x"}, "must be a UUID", "submission_key"),
        ({**error_report, "lang": "fr"}, "lang must be en or ml", "lang"),
        ({"type": "comment", "text": "x"}, "target_id is required", "target_id"),
        ({"type": "comment", "text": "x", "target_id": seat}, "only about a work", "target_id"),
        (
            {"type": "comment", "text": "x", "target_id": work, "document_url": DOCUMENT},
            "unknown",
            ["document_url"],
        ),
        ({**reply}, "only about a person or party", "target_id"),
        ({**reply, "sender_role": "friend"}, "sender_role must be one of", "sender_role"),
        ({**reply, "document_url": None}, "needs a link to an official document", "document_url"),
    ]
    for body, expected, field in cases:
        answer = post(client, **body)
        assert answer.status_code == 400, body
        refused = answer.json()["error"]
        assert expected in refused["message"], body
        assert refused["details"] == {"fields" if isinstance(field, list) else "field": field}, body
        assert "description" not in refused["message"] and "suggested" not in refused["message"]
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


def test_one_reader_can_comment_on_a_work_again_and_again() -> None:
    work = add_work(Seed()).public_id
    client = reader_client()
    words = ["The road broke", "Still broken", "Still broken"]  # the same words twice are fine
    sent = [send_message(client, "comment", target_id=work, text=text) for text in words]
    listed = data(client.get(f"{BASE}/messages"))
    assert [m["reference"] for m in listed] == sent[::-1] and len(set(sent)) == 3
    assert [m["text"] for m in listed] == words[::-1]


def test_my_messages_come_in_pages() -> None:
    client = reader_client()
    sent = [send_message(client) for _ in range(3)]
    send_message(reader_client("biju@example.com"))  # never counted in Anu's total
    first = client.get(f"{BASE}/messages?limit=2").json()
    assert [m["reference"] for m in first["data"]] == [sent[2], sent[1]]
    meta = first["meta"]
    assert (meta["total"], meta["limit"], meta["offset"]) == (3, 2, 0)
    rest = client.get(first["links"]["next"]).json()
    assert [m["reference"] for m in rest["data"]] == [sent[0]] and "next" not in rest["links"]
    assert client.get(f"{BASE}/messages").json()["meta"]["limit"] == 50
    for wrong in ("limit=0", "limit=101", "offset=-1", "limit=x"):
        assert client.get(f"{BASE}/messages?{wrong}").status_code == 400, wrong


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
