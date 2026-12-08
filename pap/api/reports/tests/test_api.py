"""Report intake: happy path, refusals, idempotent retries, per-connection limit."""

from __future__ import annotations

import re
from typing import Any

import pytest
from django.core.cache import cache
from django.test import Client

from pap.api.works.tests.seed import Seed
from pap.db.models import Report

pytestmark = [pytest.mark.db, pytest.mark.django_db]

KEY = "0f0e7d6c-5b4a-4398-8877-665544332211"
GOOD: dict[str, Any] = {"issue_kind": "number_wrong", "description": "Votes look wrong"}


@pytest.fixture(autouse=True)
def fresh_throttle() -> None:
    cache.clear()


def post(client: Client, payload: Any, **extra: Any) -> Any:
    return client.post("/api/v1/reports", payload, content_type="application/json", **extra)


def error_of(response: Any) -> str:
    assert response.status_code == 400, response.content
    body = response.json()
    assert body["has_error"] and body["data"] is None and body["error"]["code"] == "bad_request"
    message: str = body["error"]["message"]
    return message


def test_happy_path_stores_a_received_report(client: Client) -> None:
    seed = Seed()
    payload = {
        **GOOD,
        "page_path": "/en/kl/ac/2008/77?tab=1",
        "target_id": seed.places["ac"].public_id,
        "suggested_url": "https://example.test/doc.pdf",
        "submission_key": KEY,
        "lang": "ml",
    }
    response = post(client, payload)
    assert response.status_code == 201
    assert response["Cache-Control"] == "no-store"
    data = response.json()["data"]
    assert re.fullmatch(r"RPT-\d{4}-\d{4}", data["reference"]) and data["status"] == "received"
    report = Report.objects.get(public_reference=data["reference"])
    assert report.workflow_state_code == "received"
    assert report.report_type_code == "correction" and report.issue_kind_code == "number_wrong"
    assert report.description == {"ml": "Votes look wrong"}
    assert report.page_path == "/en/kl/ac/2008/77"  # the query string is dropped
    assert report.target_entity_id == seed.places["ac"].id
    assert str(report.submission_key) == KEY


def test_missing_source_kind_and_running_reference(client: Client) -> None:
    first = post(client, {"issue_kind": "record_missing", "description": "No order"})
    second = post(client, GOOD)
    assert first.status_code == second.status_code == 201
    numbers = [int(r.json()["data"]["reference"][-4:]) for r in (first, second)]
    assert numbers[1] == numbers[0] + 1
    report = Report.objects.get(public_reference=first.json()["data"]["reference"])
    assert report.report_type_code == "missing_source"


def test_same_submission_key_is_answered_not_stored_twice(client: Client) -> None:
    payload = {**GOOD, "submission_key": KEY}
    first = post(client, payload)
    retry = post(client, payload)
    assert (first.status_code, retry.status_code) == (201, 200)
    assert retry.json()["data"] == first.json()["data"]
    assert Report.objects.filter(submission_key=KEY).count() == 1


def test_phone_number_and_email_in_the_text_are_refused(client: Client) -> None:
    phone = post(client, {**GOOD, "description": "call me on 9847012345"})
    assert "phone number" in error_of(phone)
    email = post(client, {**GOOD, "description": "write to someone@example.com"})
    assert "email address" in error_of(email)
    assert Report.objects.count() == 0


def test_there_is_no_email_field(client: Client) -> None:
    response = post(client, {**GOOD, "email": "a@b.c"})
    assert error_of(response) == "unknown field(s): email"
    assert Report.objects.count() == 0


def test_bad_input_is_a_400_with_a_plain_message(client: Client) -> None:
    cases: list[tuple[Any, str]] = [
        ({}, "issue_kind must be one of"),
        ({"issue_kind": "nope", "description": "x"}, "issue_kind must be one of"),
        ({"issue_kind": "other"}, "description is required"),
        ({"issue_kind": "other", "description": "   "}, "description is required"),
        ({"issue_kind": "other", "description": "x" * 2001}, "longer than 2000"),
        ({**GOOD, "lang": "fr"}, "lang must be en or ml"),
        ({**GOOD, "page_path": "en/kl"}, "page_path must be a site path"),
        ({**GOOD, "page_path": 5}, "page_path must be a site path"),
        ({**GOOD, "suggested_url": "ftp://x.test/a"}, "suggested_url must start with"),
        ({**GOOD, "suggested_url": "https://x.test/" + "a" * 500}, "at most 500"),
        ({**GOOD, "submission_key": "not-a-uuid"}, "submission_key must be a UUID"),
        ({**GOOD, "target_id": "pap-nothing:zz"}, "target_id is not a record on this site"),
        (["a list"], "send a JSON object"),
    ]
    for payload, expected in cases:
        cache.clear()  # invalid attempts count against the limit too
        assert expected in error_of(post(client, payload)), payload
    assert Report.objects.count() == 0


def test_a_body_that_is_not_json_is_a_400(client: Client) -> None:
    response = client.post("/api/v1/reports", "{broken", content_type="application/json")
    assert error_of(response) == "send a JSON object"


def test_only_get_is_not_allowed(client: Client) -> None:
    response = client.get("/api/v1/reports")
    assert response.status_code == 405
    body = response.json()
    assert body["error"]["code"] == "method_not_allowed"
    assert body["error"]["details"] == {"allowed": ["POST"]}
    assert client.put("/api/v1/reports", GOOD, content_type="application/json").status_code == 405


def test_eleventh_report_in_an_hour_from_one_connection_is_refused(client: Client) -> None:
    for n in range(10):
        assert post(client, GOOD, REMOTE_ADDR="10.0.0.1").status_code == 201, n
    blocked = post(client, GOOD, REMOTE_ADDR="10.0.0.1")
    assert blocked.status_code == 429
    assert blocked.json()["error"]["code"] == "too_many_requests"
    assert int(blocked["Retry-After"]) > 0
    # Another connection is unaffected, and reading the address never counts.
    assert post(client, GOOD, REMOTE_ADDR="10.0.0.2").status_code == 201
    assert client.get("/api/v1/reports", REMOTE_ADDR="10.0.0.1").status_code == 405


def test_the_reader_is_the_first_forwarded_address(client: Client) -> None:
    for _ in range(10):
        post(client, GOOD, HTTP_X_FORWARDED_FOR="203.0.113.5, 10.1.1.1", REMOTE_ADDR="10.9.9.9")
    same = post(client, GOOD, HTTP_X_FORWARDED_FOR="203.0.113.5", REMOTE_ADDR="10.8.8.8")
    assert same.status_code == 429
    other = post(client, GOOD, HTTP_X_FORWARDED_FOR="203.0.113.6", REMOTE_ADDR="10.9.9.9")
    assert other.status_code == 201
