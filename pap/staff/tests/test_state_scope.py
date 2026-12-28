"""A grant for one state never writes on another state's records, whatever the address: files,
readers' reports, RTI requests and the match queue (every case an editor of Tamil Nadu)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any
from uuid import uuid4

import pytest
from django.core.cache import cache
from django.test import Client, override_settings

from pap.api.tests import pages
from pap.staff.tests.test_edits import ON, REASON, bare_person, person_id, send, url
from pap.staff.tests.test_files import PDF, PNG, upload
from pap.staff.tests.test_merges import _queue_item, resolve
from pap.staff.tests.test_permissions import _state, person
from pap.staff.tests.test_triage import LETTER, act, file_report, one

pytestmark = [pytest.mark.db, pytest.mark.django_db]


@pytest.fixture(autouse=True)
def _fresh_throttle() -> None:
    cache.clear()


@pytest.fixture
def loaded(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    pages.load(tmp_path)
    pages.read_after_load(monkeypatch)


@pytest.fixture
def outsider(loaded: None) -> Client:
    _state("tn")
    return person("editor", "tn")[1]


def refused(answer: Any) -> None:
    assert (answer.status_code, answer.json()["error"]["code"]) == (403, "out_of_scope")


@override_settings(**ON)
def test_files(outsider: Client, tmp_path: Path) -> None:
    pid = person_id("Test Candidate One")
    form = {"image_role": "portrait", "alt.en": "Portrait", "source": json.dumps(LETTER)}
    with override_settings(MEDIA_DIR=str(tmp_path / "m"), ARCHIVE_DIR=str(tmp_path / "a")):
        refused(upload(outsider, url(pid, "/images"), "a.png", PNG, **form))
        document = {"title": "Ward list", "publisher": "Test Office", "state": "kl"}
        refused(upload(outsider, "/staff/v1/documents", "l.pdf", PDF, **document))
    assert one("SELECT count(*) FROM entity_image")[0] == 0


@override_settings(**ON)
def test_reports(outsider: Client) -> None:
    reference = file_report(Client(), "0f0e7d6c-5b4a-4398-8877-000000000101", target_id=pages.AC77)
    refused(act(outsider, reference, "check", {"reason": REASON}))
    refused(act(outsider, reference, "sources", {"reason": REASON, "source": LETTER}))
    closing = {"resolution": "rejected", "reason": REASON}
    refused(act(outsider, reference, "close", closing))
    again = f"/staff/v1/reports/{reference}/replies/{uuid4()}/send"
    refused(send(outsider, "post", again, {}))
    assert one("SELECT workflow_state_code FROM report")[0] == "received"
    assert act(person("editor")[1], reference, "check", {"reason": REASON}).status_code == 200


@override_settings(**ON)
def test_rti_requests(outsider: Client) -> None:
    path = "/staff/v1/rti-requests"
    body = {
        "place_id": pages.WARD3,
        "topic_code": "works",
        "office": {"en": "Test Office"},
        "text": {"en": "A copy of the ward works register"},
        "filed_on": "2026-01-05",
        "reason": REASON,
    }
    refused(send(outsider, "post", path, body))
    made = send(person("editor")[1], "post", path, body)
    assert made.status_code == 201, made.json()
    own = f"{path}/{made.json()['data']['id']}"
    refused(send(outsider, "patch", own, {"due_on": "2026-02-05", "reason": REASON}))
    reply = {"received_on": "2026-02-01", "source": LETTER, "reason": REASON}
    refused(send(outsider, "post", f"{own}/replies", reply))
    refused(send(outsider, "post", f"{own}/close", {"reason": REASON}))


@override_settings(**ON)
def test_the_match_queue(outsider: Client) -> None:
    item = _queue_item(bare_person("Test Other Person"), person_id("Test Councillor Three"))
    for resolution in ("mint_new", "reject"):
        refused(resolve(outsider, item, {"resolution": resolution}))
    assert one("SELECT workflow_state_code FROM merge_queue_item WHERE id = %s", item)[0] == "open"
