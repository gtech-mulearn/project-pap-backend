"""Readers' error reports and the RTI register through the staff API.

A report is checked, then closed once as corrected (naming the staff edit that corrected the
reported record) or explained; closing writes the dated public note, and the correcting
claim's event is never a verification. An RTI request moves from prepared to filed to
replied (or closed by a refusal) as its dates and replies come in.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from django.core.cache import cache
from django.db import connection
from django.test import Client, override_settings

from pap.api.tests import pages
from pap.staff.tests.test_edits import ON, REASON, send, url

pytestmark = [pytest.mark.db, pytest.mark.django_db]

LETTER = {
    "url": "https://example.org/rti/reply-2032-1.pdf",
    "title": "RTI reply on ward works",
    "publisher": "Test Municipality",
    "record_type": "rti_reply",
}


@pytest.fixture(autouse=True)
def _fresh_throttle() -> None:
    cache.clear()


@pytest.fixture
def loaded(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    pages.load(tmp_path)
    pages.read_after_load(monkeypatch)


def one(sql: str, *params: Any) -> Any:
    with connection.cursor() as cursor:
        cursor.execute(sql, params)
        return cursor.fetchone()


def file_report(client: Client, key: str, **extra: Any) -> str:
    payload = {
        "issue_kind": "number_wrong",
        "description": "The seat's name is misspelt",
        "page_path": "/en/kl/ac/2008/77",
        "submission_key": key,
        **extra,
    }
    response = client.post("/api/v1/reports", payload, content_type="application/json")
    assert response.status_code == 201, response.json()
    return str(response.json()["data"]["reference"])


def act(client: Client, reference: str, action: str, body: dict[str, Any]) -> Any:
    return send(client, "post", f"/staff/v1/reports/{reference}/{action}", body)


# ---------------------------------------------------------------- reports


@override_settings(**ON)
def test_a_report_closed_as_corrected(client: Client, loaded: None) -> None:
    reference = file_report(client, "0f0e7d6c-5b4a-4398-8877-000000000001", target_id=pages.AC77)
    listed = client.get("/staff/v1/reports", {"state": "received"}).json()["data"]["reports"]
    assert [r["reference"] for r in listed] == [reference]
    assert listed[0]["record_id"] == pages.AC77
    checked = act(client, reference, "check", {"reason": REASON})
    assert checked.status_code == 200 and checked.json()["data"]["state"] == "checked"
    no_claim = act(
        client,
        reference,
        "close",
        {"resolution": "corrected", "note": {"en": "Name fixed"}, "reason": REASON},
    )
    assert no_claim.status_code == 400
    # A loaded value is not a correction: the claim must replace an earlier one.
    loaded_claim = client.get(url(pages.AC77)).json()["data"]["fields"]
    first = next(f["shown"]["claim_id"] for f in loaded_claim if f["shown"])
    not_an_edit = act(
        client,
        reference,
        "close",
        {"resolution": "corrected", "claim_id": first, "note": {"en": "x"}, "reason": REASON},
    )
    assert not_an_edit.status_code == 400
    edit = send(
        client, "patch", url(pages.AC77), {"values": {"name.en": "Test AC"}, "reason": REASON}
    )
    assert edit.status_code == 200, edit.json()
    claim = edit.json()["data"]["changed"][0]["after"]["claim_id"]
    # A claim on another record does not close this report.
    other = send(
        client, "patch", url(pages.PC12), {"values": {"name.en": "Test PC"}, "reason": REASON}
    )
    elsewhere = other.json()["data"]["changed"][0]["after"]["claim_id"]
    wrong_record = act(
        client,
        reference,
        "close",
        {"resolution": "corrected", "claim_id": elsewhere, "note": {"en": "x"}, "reason": REASON},
    )
    assert wrong_record.status_code == 400
    closed = act(
        client,
        reference,
        "close",
        {
            "resolution": "corrected",
            "claim_id": claim,
            "note": {"en": "The seat's name was corrected from the ECI list."},
            "reason": REASON,
        },
    )
    assert closed.status_code == 200, closed.json()
    assert closed.json()["data"]["record_id"] == pages.AC77
    note = one(
        "SELECT n.resolution_code, n.note_text ->> 'en', ev.event_type_code, ev.claim_id::text "
        "FROM correction_note n JOIN claim_event ev ON ev.id = n.claim_event_id "
        "JOIN report r ON r.id = n.report_id WHERE r.public_reference = %s",
        reference,
    )
    assert note == (
        "corrected",
        "The seat's name was corrected from the ECI list.",
        "report_correction",
        claim,
    )
    # The correction is still unverified: a report's event is never a verification.
    shown = client.get(url(pages.AC77)).json()["data"]["fields"]
    name = next(f for f in shown if f["key"] == "name.en")
    assert name["shown"]["verified"] is False
    again = act(
        client, reference, "close", {"resolution": "explained", "note": "x", "reason": REASON}
    )
    assert again.status_code == 409
    assert act(client, reference, "check", {"reason": REASON}).status_code == 409
    row = client.get(f"/staff/v1/reports/{reference}").json()["data"]
    assert row["state"] == "closed" and row["resolution"] == "corrected" and row["closed_at"]


@override_settings(**ON)
def test_a_report_explained_on_the_record_it_names(client: Client, loaded: None) -> None:
    loose = file_report(client, "0f0e7d6c-5b4a-4398-8877-000000000002", issue_kind="record_missing")
    attach = act(client, loose, "sources", {"source": LETTER, "reason": REASON})
    assert attach.status_code == 201, attach.json()
    assert act(client, loose, "sources", {"source": LETTER, "reason": REASON}).status_code == 409
    nowhere = act(
        client,
        loose,
        "close",
        {"resolution": "explained", "note": "Already listed", "reason": REASON},
    )
    assert nowhere.status_code == 400 and "record_id" in nowhere.json()["error"]["message"]
    closed = act(
        client,
        loose,
        "close",
        {
            "resolution": "explained",
            "note": {"en": "The record is already on the ward page."},
            "record_id": pages.WARD3,
            "reason": REASON,
        },
    )
    assert closed.status_code == 200, closed.json()
    row = client.get(f"/staff/v1/reports/{loose}").json()["data"]
    assert row["sources"][0]["title"] == LETTER["title"]
    assert client.get("/staff/v1/reports/RPT-2099-0001").status_code == 404
    assert client.get("/staff/v1/reports/nothing").status_code == 404
    assert client.get("/staff/v1/reports", {"state": "open"}).status_code == 400
    claim_on_explained = act(
        client,
        file_report(client, "0f0e7d6c-5b4a-4398-8877-000000000003", target_id=pages.AC77),
        "close",
        {
            "resolution": "explained",
            "note": "x",
            "claim_id": "0f0e7d6c-5b4a-4398-8877-000000000009",
            "reason": REASON,
        },
    )
    assert claim_on_explained.status_code == 400


# ---------------------------------------------------------------- RTI requests


@override_settings(**ON)
def test_an_rti_request_follows_its_letters(client: Client, loaded: None) -> None:
    base = {
        "place_id": pages.BODY,
        "topic_code": "works",
        "dataset_code": "works_local_plan",
        "office": {"en": "Secretary, Test Municipality"},
        "text": {"en": "Copies of the 2031-32 works register"},
        "reason": REASON,
    }
    for wrong in (
        {**base, "topic_code": "gossip"},
        {**base, "office": {"en": "Call 9847012345"}},
        {**base, "filed_on": "2099-01-01"},
        {**base, "place_id": pages.ELECTION},
        {k: v for k, v in base.items() if k != "text"},
    ):
        assert send(client, "post", "/staff/v1/rti-requests", wrong).status_code == 400, wrong
    added = send(client, "post", "/staff/v1/rti-requests", base)
    assert added.status_code == 201, added.json()
    request = added.json()["data"]
    assert request["state"] == "prepared"
    path = f"/staff/v1/rti-requests/{request['id']}"
    early = send(
        client,
        "post",
        f"{path}/replies",
        {"source": LETTER, "received_on": "2031-12-01", "reason": REASON},
    )
    assert early.status_code == 400  # not filed yet
    filed = send(
        client,
        "patch",
        path,
        {"filed_on": "2031-11-01", "due_on": "2031-12-01", "request_reference": "PAP/RTI/7"},
    )
    assert filed.status_code == 400  # no reason
    filed = send(
        client,
        "patch",
        path,
        {
            "filed_on": "2031-11-01",
            "due_on": "2031-12-01",
            "request_reference": "PAP/RTI/7",
            "reason": REASON,
        },
    )
    assert filed.status_code == 200, filed.json()
    assert filed.json()["data"]["state"] == "filed"
    before_filing = send(
        client,
        "post",
        f"{path}/replies",
        {"source": LETTER, "received_on": "2031-10-01", "reason": REASON},
    )
    assert before_filing.status_code == 400
    replied = send(
        client,
        "post",
        f"{path}/replies",
        {"source": LETTER, "received_on": "2031-11-25", "reason": REASON},
    )
    assert replied.status_code == 201, replied.json()
    assert replied.json()["data"]["state"] == "replied"
    assert replied.json()["data"]["replies"][0]["title"] == LETTER["title"]
    listed = client.get("/staff/v1/rti-requests", {"place": pages.BODY}).json()["data"]
    assert [r["id"] for r in listed["requests"]] == [request["id"]]
    closed = send(client, "post", f"{path}/close", {"reason": REASON})
    assert closed.status_code == 200 and closed.json()["data"]["state"] == "closed"
    late = send(client, "patch", path, {"appeal_filed_on": "2031-12-20", "reason": REASON})
    assert late.status_code == 409
    assert (
        send(
            client,
            "patch",
            f"/staff/v1/rti-requests/{'0' * 8}-0000-0000-0000-{'0' * 12}",
            {"reason": REASON, "due_on": "2031-01-01"},
        ).status_code
        == 404
    )


@override_settings(**ON)
def test_a_refusal_closes_an_rti_request(client: Client, loaded: None) -> None:
    added = send(
        client,
        "post",
        "/staff/v1/rti-requests",
        {
            "place_id": pages.WARD3,
            "topic_code": "ward_maps",
            "office": "Secretary, Test Municipality",
            "text": "The 2025 ward map",
            "filed_on": "2031-06-01",
            "reason": REASON,
        },
    )
    assert added.status_code == 201, added.json()
    assert added.json()["data"]["state"] == "filed"
    path = f"/staff/v1/rti-requests/{added.json()['data']['id']}"
    refused = send(
        client,
        "post",
        f"{path}/replies",
        {"source": LETTER, "received_on": "2031-07-01", "outcome": "refused", "reason": REASON},
    )
    assert refused.status_code == 201, refused.json()
    assert refused.json()["data"]["state"] == "closed"
    appeal_first = send(client, "patch", path, {"appeal_filed_on": "2031-05-01", "reason": REASON})
    assert appeal_first.status_code == 409
