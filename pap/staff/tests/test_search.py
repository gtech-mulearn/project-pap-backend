"""The console's global search box (note N40, A35)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from django.test import Client, override_settings

from pap.api.tests import pages
from pap.staff.tests.test_edits import ON, REASON, bare_person, person_id, send, url

pytestmark = [pytest.mark.db, pytest.mark.django_db]


@pytest.fixture
def loaded(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    pages.load(tmp_path)
    pages.read_after_load(monkeypatch)


def search(client: Client, **params: Any) -> dict[str, Any]:
    response = client.get("/staff/v1/search", params)
    assert response.status_code == 200, response.content
    found: dict[str, Any] = response.json()["data"]
    return found


@override_settings(**ON)
def test_search_finds_every_kind_by_its_words(client: Client, loaded: None) -> None:
    found = search(client, q="candidate one")
    top = found["results"][0]
    assert top["label"] == "Test Candidate One" and top["kind"] == "person"
    assert top["matched"]["label"] == "Name (English)"
    assert found["total"] == sum(k["count"] for k in found["by_kind"])
    places = search(client, q="testtown")
    assert "local_body" in {r["kind"] for r in places["results"]}
    only = search(client, q="test", kind="party")
    assert only["results"] and {r["kind"] for r in only["results"]} == {"party"}
    promise = search(client, q="500 homes")
    assert promise["results"][0]["kind"] == "promise"


@override_settings(**ON)
def test_search_finds_names_typed_any_way_and_unpublished_people(
    client: Client, loaded: None
) -> None:
    typed = search(client, q="tst candidat one")
    assert "Test Candidate One" in [r["label"] for r in typed["results"]]
    bare = bare_person("Unpublished Searchable Person")
    found = search(client, q="searchable")
    assert bare in [r["id"] for r in found["results"]]


@override_settings(**ON)
def test_search_by_id_and_withdrawn_records_are_flagged(client: Client, loaded: None) -> None:
    pid = person_id("Test Candidate Two")
    by_id = search(client, q=pid)
    assert by_id["results"][0]["id"] == pid
    assert by_id["results"][0]["matched"]["label"] == "ID"
    bare = bare_person("Withdrawn Searchable Person")
    assert (
        send(
            client,
            "delete",
            url(bare),
            {"reason": REASON, "accept_warnings": ["hides_public_page"]},
        ).status_code
        == 200
    )
    gone = next(r for r in search(client, q="withdrawn searchable")["results"] if r["id"] == bare)
    assert gone["withdrawn"] is True


@override_settings(**ON)
def test_search_refuses_what_it_cannot_do(client: Client, loaded: None) -> None:
    assert client.get("/staff/v1/search", {"q": "a"}).status_code == 400
    assert client.get("/staff/v1/search", {"q": "test", "kind": "nope"}).status_code == 400
    assert client.get("/staff/v1/search", {"q": "test", "limit": "99"}).status_code == 400
    assert search(client, q="zzzzqqqq")["results"] == []
    assert search(client, q="100%_")["total"] == 0
