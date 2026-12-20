"""Warnings before a save (note N16, A12): shown in the preview, and a save must accept them
by code (`accept_warnings`) or it answers 409 warnings_not_accepted. Errors still block."""

from __future__ import annotations

from typing import Any

import pytest
from django.test import Client, override_settings

from pap.staff.tests.test_edits import ON, REASON, loaded, person_id, send, url  # noqa: F401

pytestmark = [pytest.mark.db, pytest.mark.django_db]

SOURCE = {"url": "https://example.org/eci/list-2031", "title": "List 2031", "publisher": "ECI"}


def codes(answer: Any) -> list[str]:
    data = answer.json()
    found = (data["data"] or {}).get("warnings") or (data["error"]["details"] or {}).get(
        "warnings", []
    )
    return [w["code"] for w in found]


@override_settings(**ON)
def test_a_similar_person_is_a_warning_to_accept(client: Client, loaded: None) -> None:  # noqa: F811
    body = {
        "values": {"name.en": "Test Candidate One", "name.ml": "ടെസ്റ്റ് ഒന്ന്"},
        "reason": REASON,
        "source": SOURCE,
        "force_new": True,  # the same name exactly is refused without it (possible_duplicate)
    }
    preview = send(client, "post", "/staff/v1/kinds/person/records", body, check="1")
    assert preview.status_code == 200, preview.json()
    warning = preview.json()["data"]["warnings"][0]
    assert warning["code"] == "similar_person" and warning["needs_accepting"] is True
    assert warning["links"][0]["id"] == person_id("Test Candidate One")
    refused = send(client, "post", "/staff/v1/kinds/person/records", body)
    assert refused.status_code == 409
    assert refused.json()["error"]["code"] == "warnings_not_accepted"
    assert refused.json()["error"]["details"]["missing"] == ["similar_person"]
    saved = send(
        client,
        "post",
        "/staff/v1/kinds/person/records",
        {**body, "accept_warnings": ["similar_person"]},
    )
    assert saved.status_code == 201, saved.json()
    assert codes(saved) == ["similar_person"]


@override_settings(**ON)
def test_editing_a_verified_value_warns(client: Client, loaded: None) -> None:  # noqa: F811
    pid = person_id("Test Candidate One")
    assert send(client, "post", url(pid, "/verify"), {}).status_code == 200
    body = {"values": {"name.en": "Test Candidate Uno"}, "reason": REASON}
    preview = send(client, "patch", url(pid), body, check="1")
    assert "changes_verified" in codes(preview)
    assert send(client, "patch", url(pid), body).status_code == 409
    done = send(client, "patch", url(pid), {**body, "accept_warnings": ["changes_verified"]})
    assert done.status_code == 200, done.json()

    same = send(
        client, "patch", url(pid), {"values": {"name.en": "Test Candidate Uno"}, "reason": REASON}
    )
    assert same.status_code == 200  # a note only: nothing to accept
    assert codes(same) == ["nothing_to_change"]


@override_settings(**ON)
def test_withdrawing_a_person_warns_that_the_page_goes(client: Client, loaded: None) -> None:  # noqa: F811
    made = send(
        client,
        "post",
        "/staff/v1/kinds/person/records",
        {
            "values": {"name.en": "Test Lonely Person", "name.ml": "ഒറ്റ"},
            "reason": REASON,
            "source": SOURCE,
        },
    ).json()["data"]["id"]
    preview = send(client, "delete", url(made), {"reason": REASON}, check="1")
    assert codes(preview) == ["hides_public_page"]
    assert send(client, "delete", url(made), {"reason": REASON}).status_code == 409
    gone = send(
        client, "delete", url(made), {"reason": REASON, "accept_warnings": ["hides_public_page"]}
    )
    assert gone.status_code == 200 and gone.json()["data"]["withdrawn"] is True
    bad = send(client, "delete", url(made), {"reason": REASON, "accept_warnings": "all"})
    assert bad.status_code == 400
