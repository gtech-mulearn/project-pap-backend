"""Council meetings and decisions through the staff edit API.

A meeting is its local body and day (and its number when the council met twice that day); a
decision is one item of the meeting's minutes. Withdrawing a meeting takes its decisions
with it, and a council with meetings on record cannot be withdrawn.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from django.core.cache import cache
from django.db import connection
from django.test import Client, override_settings

from pap.api.tests import pages
from pap.ingest import ids
from pap.staff.tests.test_edits import ON, REASON, send, url
from pap.staff.tests.test_new_places import add

pytestmark = [pytest.mark.db, pytest.mark.django_db]

MEETING = ids.council_meeting(pages.BODY, "2032-04-10")


@pytest.fixture(autouse=True)
def _fresh_throttle() -> None:
    cache.clear()


@pytest.fixture
def loaded(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    pages.load(tmp_path)
    pages.read_after_load(monkeypatch)


def work() -> str:
    with connection.cursor() as cursor:
        cursor.execute("SELECT public_id FROM entity WHERE entity_type_code = 'work' LIMIT 1")
        return str(cursor.fetchone()[0])


def meeting(client: Client, force_new: bool = False, **values: Any) -> Any:
    extra = {"force_new": True} if force_new else {}
    return add(
        client,
        "council_meeting",
        {
            "local_body_id": pages.BODY,
            "met_on": "2032-04-10",
            "meeting_kind_code": "ordinary",
            "summary.en": "Budget review and road works",
            **values,
        },
        **extra,
    )


@override_settings(**ON)
def test_a_meeting_is_its_council_and_day(client: Client, loaded: None) -> None:
    response = meeting(client)
    assert response.status_code == 201, response.json()
    assert response.json()["data"]["id"] == MEETING
    again = meeting(client)
    assert again.status_code == 409 and again.json()["error"]["code"] == "exists"
    second = meeting(client, sitting_number="14/2032")
    assert second.status_code == 409
    assert second.json()["error"]["code"] == "possible_duplicate"
    second = meeting(client, sitting_number="14/2032", force_new=True)
    assert second.status_code == 201, second.json()
    assert second.json()["data"]["id"] == ids.council_meeting(pages.BODY, "2032-04-10-14-2032")
    moved = send(
        client, "patch", url(MEETING), {"values": {"met_on": "2032-04-11"}, "reason": REASON}
    )
    assert moved.status_code == 422 and moved.json()["error"]["code"] == "part_of_id"
    not_a_body = meeting(client, local_body_id=pages.WARD3)
    assert not_a_body.status_code == 400


@override_settings(**ON)
def test_decisions_go_with_their_meeting(client: Client, loaded: None) -> None:
    assert meeting(client).status_code == 201
    road = work()
    response = add(
        client,
        "council_decision",
        {
            "meeting_id": MEETING,
            "item_number": "7",
            "subject.en": "Market road resurfacing",
            "decision.en": "Approved; tender to be called",
            "work_id": road,
            "amount_paise": 150000000,
        },
    )
    assert response.status_code == 201, response.json()
    decision = response.json()["data"]["id"]
    assert decision == ids.council_decision(MEETING, "7")
    assert (
        add(
            client,
            "council_decision",
            {"meeting_id": MEETING, "item_number": "7", "subject.en": "x"},
        ).status_code
        == 409
    )
    no_subject = add(client, "council_decision", {"meeting_id": MEETING, "item_number": "8"})
    assert no_subject.status_code == 422
    found = client.get("/staff/v1/kinds/council_decision/records", {"q": "resurfacing"})
    assert [r["id"] for r in found.json()["data"]["records"]] == [decision]
    # The decision names the work: the work cannot go while it does.
    named = send(client, "delete", url(road), {"reason": REASON, "cascade": True})
    assert named.status_code == 409
    # The council keeps its meetings.
    body = send(client, "delete", url(pages.BODY), {"reason": REASON, "cascade": True})
    assert body.status_code == 409 and body.json()["error"]["code"] == "still_used"
    alone = send(client, "delete", url(MEETING), {"reason": REASON})
    assert alone.status_code == 409 and alone.json()["error"]["code"] == "has_children"
    gone = send(client, "delete", url(MEETING), {"reason": REASON, "cascade": True})
    assert gone.status_code == 200, gone.json()
    assert decision in gone.json()["data"]["also"]
    # A decision comes back only with its meeting.
    early = send(client, "post", url(decision, "/restore"), {"reason": REASON})
    assert early.status_code == 409 and early.json()["error"]["code"] == "parent_withdrawn"
    assert send(client, "post", url(MEETING, "/restore"), {"reason": REASON}).status_code == 200
    assert send(client, "post", url(decision, "/restore"), {"reason": REASON}).status_code == 200
