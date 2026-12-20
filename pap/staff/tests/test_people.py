"""People through the staff edit API: add, link, title rule, withdraw rules, merged IDs."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from django.core.cache import cache
from django.db import connection
from django.test import Client, override_settings

from pap.api.tests import pages
from pap.ingest.ledger import Ledger, verify_chain
from pap.staff.tests.test_edits import (
    ON,
    REASON,
    bare_person,
    claims,
    current,
    person_id,
    send,
    url,
)

pytestmark = [pytest.mark.db, pytest.mark.django_db]

ADD = "/staff/v1/kinds/person/records"
ADD_LINK = "/staff/v1/kinds/person_link/records"
SOURCE = {
    "url": "https://example.org/members/2031",
    "title": "Members of the Test Council",
    "publisher": "Test Council Office",
    "record_type": "member_list",
}


@pytest.fixture(autouse=True)
def _fresh_throttle() -> None:
    cache.clear()


@pytest.fixture
def loaded(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    pages.load(tmp_path)
    pages.read_after_load(monkeypatch)


ML = "ടെസ്റ്റ് അംഗം"  # a Malayalam name: required when a person is added (A2)


def add(client: Client, values: dict[str, Any], **extra: Any) -> Any:
    values = {"name.ml": ML, **values}
    return send(
        client, "post", ADD, {"values": values, "reason": REASON, "source": SOURCE, **extra}
    )


# ---------------------------------------------------------------- adding a person


@override_settings(**ON)
def test_add_a_person_with_a_source(client: Client, loaded: None) -> None:
    response = add(
        client, {"name.en": "Test New Member", "name.ml": "ടെസ്റ്റ് പുതിയ", "honorific": "Dr."}
    )
    assert response.status_code == 201, response.content
    data = response.json()["data"]
    pid = data["id"]
    assert pid.startswith("pap-person:") and data["created"] is True
    assert set(data["values"]) == {"name.en", "name.ml", "honorific"}
    assert current(pid)["name"] == {"en": "Test New Member", "ml": "ടെസ്റ്റ് പുതിയ"}
    _value, kind, reason, _m, _vf = claims(pid, "name.en")[-1]
    assert kind == "official_document" and reason
    page = pages.get(client, f"people/{pid}")["data"]
    assert page["name"]["en"]["value"] == "Test New Member"
    assert verify_chain(connection.cursor()) == []


@override_settings(**ON)
def test_adding_checks_first_and_check_saves_nothing(client: Client, loaded: None) -> None:
    checked = add(client, {"name.en": "Test Checked Member"}, **{})
    assert checked.status_code == 201
    preview = send(
        client,
        "post",
        ADD + "?check=1",
        {
            "values": {"name.en": "Test Preview Member", "name.ml": ML},
            "reason": REASON,
            "source": SOURCE,
        },
    )
    assert preview.status_code == 200 and preview.json()["data"]["saved"] is False
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT count(*) FROM person_current WHERE name->>'en' = 'Test Preview Member'"
        )
        assert cursor.fetchone()[0] == 0


@pytest.mark.parametrize(
    ("body", "status"),
    [
        ({"values": {"name.en": "Test X"}, "reason": REASON}, 400),  # no source
        ({"values": {"name.ml": "ടെസ്റ്റ്"}, "reason": REASON, "source": SOURCE}, 400),  # no name
        (
            {
                "values": {"name.en": "Adv. Test X", "name.ml": ML},
                "reason": REASON,
                "source": SOURCE,
            },
            422,
        ),
        ({"values": {"name.en": "Test X"}, "reason": REASON, "source": SOURCE}, 400),  # no ml
        (
            {
                "values": {"name.en": "Test X", "name.ml": "Test X"},
                "reason": REASON,
                "source": SOURCE,
            },
            400,
        ),  # Latin letters in the Malayalam name
        (
            {
                "values": {"name.en": "Test X", "name.ml": "അഡ്വ. ടെസ്റ്റ്"},
                "reason": REASON,
                "source": SOURCE,
            },
            422,
        ),
        (
            {
                "values": {"name.en": "Test X", "name.ml": ML},
                "reason": REASON,
                "source": SOURCE,
                "state": "zz",
            },
            400,
        ),
        (
            {
                "values": {"name.en": "Test X", "name.ml": ML},
                "reason": REASON,
                "source": SOURCE,
                "force_new": 1,
            },
            400,
        ),
        (
            {
                "values": {"name.en": "Test X", "name.ml": ML, "status": "x"},
                "reason": REASON,
                "source": SOURCE,
            },
            400,
        ),
    ],
)
@override_settings(**ON)
def test_refused_additions(client: Client, loaded: None, body: dict[str, Any], status: int) -> None:
    assert send(client, "post", ADD, body).status_code == status


@override_settings(**ON)
def test_a_person_with_the_same_name_needs_force_new(client: Client, loaded: None) -> None:
    existing = person_id("Test Candidate One")
    same = add(client, {"name.en": "test  candidate one"})
    assert same.status_code == 409
    error = same.json()["error"]
    assert error["code"] == "possible_duplicate"
    assert [p["id"] for p in error["details"]["same_name"]] == [existing]
    forced = add(
        client,
        {"name.en": "Test Candidate One"},
        force_new=True,
        accept_warnings=["similar_person"],
    )
    assert forced.status_code == 201
    assert forced.json()["data"]["id"] != existing


@override_settings(**ON)
def test_a_title_is_kept_apart_from_the_name(client: Client, loaded: None) -> None:
    pid = person_id("Test Candidate One")
    titled = send(
        client,
        "patch",
        url(pid),
        {"values": {"name.en": "Dr. Test Candidate One"}, "reason": REASON},
    )
    assert titled.status_code == 422
    assert "honorific" in titled.json()["error"]["details"]["fields"]["name.en"]
    ok = send(client, "patch", url(pid), {"values": {"honorific": "Dr."}, "reason": REASON})
    assert ok.status_code == 200


# ---------------------------------------------------------------- profile links


@override_settings(**ON)
def test_add_and_withdraw_a_profile_link(client: Client, loaded: None) -> None:
    pid = person_id("Test Candidate One")
    body: dict[str, Any] = {
        "values": {
            "person_id": pid,
            "link_kind_code": "official_website",
            "url": "https://example.org/test-candidate-one",
        },
        "reason": REASON,
        "source": SOURCE,
    }
    made = send(client, "post", ADD_LINK, body)
    assert made.status_code == 201, made.content
    link = made.json()["data"]["id"]
    kinds = {lk["kind"] for lk in pages.get(client, f"people/{pid}")["data"]["links"]}
    assert "official_website" in kinds
    again = send(client, "post", ADD_LINK, body)
    assert again.status_code == 409 and again.json()["error"]["code"] == "exists"
    # the URL is part of the link's ID: it cannot be edited, only replaced
    moved = send(
        client, "patch", url(link), {"values": {"url": "https://example.org/x"}, "reason": REASON}
    )
    assert moved.status_code == 422 and moved.json()["error"]["code"] == "part_of_id"
    gone = send(client, "delete", url(link), {"reason": "The page was taken down."})
    assert gone.status_code == 200, gone.content
    kinds = {lk["kind"] for lk in pages.get(client, f"people/{pid}")["data"]["links"] or []}
    assert "official_website" not in kinds
    restored = send(client, "post", ADD_LINK, body)
    assert "restore it instead" in restored.json()["error"]["message"]


@override_settings(**ON)
def test_a_link_to_an_unknown_or_withdrawn_person_is_refused(client: Client, loaded: None) -> None:
    body: dict[str, Any] = {
        "values": {
            "person_id": "pap-person:nobody",
            "link_kind_code": "wikipedia",
            "url": "https://en.wikipedia.org/wiki/X",
        },
        "reason": REASON,
        "source": SOURCE,
    }
    assert send(client, "post", ADD_LINK, body).status_code == 400
    pid = bare_person("Test Gone Person")
    send(client, "delete", url(pid), {"reason": REASON, "accept_warnings": ["hides_public_page"]})
    body["values"]["person_id"] = pid
    refused = send(client, "post", ADD_LINK, body)
    assert refused.status_code == 400
    assert "withdrawn" in refused.json()["error"]["details"]["fields"]["person_id"]


# ---------------------------------------------------------------- withdrawing a person


@override_settings(**ON)
def test_a_person_with_terms_or_candidacies_cannot_be_withdrawn(
    client: Client, loaded: None
) -> None:
    pid = person_id("Test Candidate Two")  # a candidate, named by no claim
    response = send(client, "delete", url(pid), {"reason": REASON, "cascade": True})
    assert response.status_code == 409
    assert response.json()["error"]["code"] == "still_used"
    assert {u["kind"] for u in response.json()["error"]["details"]["used_by"]} == {"candidacy"}


@override_settings(**ON)
def test_links_go_with_the_person_only_on_cascade(client: Client, loaded: None) -> None:
    pid = bare_person("Test Linked Person")
    link = send(
        client,
        "post",
        ADD_LINK,
        {
            "values": {
                "person_id": pid,
                "link_kind_code": "wikipedia",
                "url": "https://en.wikipedia.org/wiki/Linked",
            },
            "reason": REASON,
            "source": SOURCE,
        },
    ).json()["data"]["id"]
    plain = send(client, "delete", url(pid), {"reason": REASON})
    assert plain.status_code == 409 and plain.json()["error"]["code"] == "has_children"
    assert plain.json()["error"]["details"]["children"] == [link]
    both = send(
        client,
        "delete",
        url(pid),
        {"reason": REASON, "cascade": True, "accept_warnings": ["hides_public_page"]},
    )
    assert both.status_code == 200 and both.json()["data"]["also"] == [link]
    assert client.get(url(link)).json()["data"]["withdrawn"] is True
    # the link cannot come back while its person is withdrawn
    back = send(client, "post", url(link, "/restore"), {"reason": REASON})
    assert back.status_code == 409 and back.json()["error"]["code"] == "parent_withdrawn"
    send(client, "post", url(pid, "/restore"), {"reason": REASON})
    assert send(client, "post", url(link, "/restore"), {"reason": REASON}).status_code == 200
    assert verify_chain(connection.cursor()) == []


# ---------------------------------------------------------------- merged people


@override_settings(**ON)
def test_a_merged_person_id_leads_to_the_person_kept(client: Client, loaded: None) -> None:
    kept = bare_person("Test Kept Person")
    retired = bare_person("Test Retired Person")
    ledger = Ledger(connection.cursor(), connection.connection)
    ledger.act_as("importer")
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT id, public_id FROM entity WHERE public_id IN (%s, %s)", (kept, retired)
        )
        by_public = {p: i for i, p in cursor.fetchall()}
        cursor.execute(
            "INSERT INTO merge_log (action_code, from_person_id, into_person_id, reason) "
            "VALUES ('merge', %s, %s, '{\"en\": \"same person\"}') RETURNING id",
            (by_public[retired], by_public[kept]),
        )
        log_id = cursor.fetchone()[0]
        cursor.execute(
            "INSERT INTO person_redirect (retired_person_id, target_person_id, merge_log_id) "
            "VALUES (%s, %s, %s)",
            (by_public[retired], by_public[kept], log_id),
        )
    body = client.get(url(retired)).json()["data"]
    assert body["id"] == kept and body["redirected_from"] == retired


@override_settings(**ON)
def test_people_loaded_without_a_malayalam_name_can_still_be_edited(
    client: Client, loaded: None
) -> None:
    """A2 and D2: the Malayalam name is required only when a person is added."""
    pid = bare_person("Test Loaded Without Malayalam")
    before = client.get(url(pid)).json()["data"]
    assert next(f for f in before["fields"] if f["key"] == "name.ml")["shown"] is None
    edit = send(client, "patch", url(pid), {"values": {"honorific": "Dr."}, "reason": REASON,
                                            "source": SOURCE})  # fmt: skip
    assert edit.status_code == 200, edit.json()
    named = send(client, "patch", url(pid), {"values": {"name.ml": ML}, "reason": REASON,
                                             "source": SOURCE})  # fmt: skip
    assert named.status_code == 200, named.json()
    cleared = send(client, "patch", url(pid), {"values": {"name.ml": None}, "reason": REASON,
                                               "source": SOURCE})  # fmt: skip
    assert cleared.status_code == 400
    missing = client.get("/staff/v1/kinds/person/records", {"q": "loaded without"}).json()["data"][
        "rows"
    ]
    assert missing[0]["values"]["name.ml"]["value"] == ML


@override_settings(**ON)
@pytest.mark.parametrize(
    ("kind", "link", "fine"),
    [
        ("wikipedia", "https://ml.wikipedia.org/wiki/Test", True),
        ("wikipedia", "https://example.org/wiki/Test", False),
        ("facebook", "https://www.facebook.com/test", True),
        ("x", "https://twitter.com/test", True),
        ("instagram", "https://instagr.am.example.org/test", False),
        ("official_website", "https://anything.example.org", True),
        ("official_website", "http://insecure.example.org", False),
    ],
)
def test_a_profile_link_is_secure_and_on_the_site_of_its_kind(
    client: Client, loaded: None, kind: str, link: str, fine: bool
) -> None:
    body = {
        "values": {"person_id": bare_person("Test Link Person"), "link_kind_code": kind,
                   "url": link},
        "reason": REASON,
        "source": SOURCE,
    }  # fmt: skip
    response = send(client, "post", ADD_LINK, body)
    assert (response.status_code == 201) is fine, response.content


@override_settings(**ON)
def test_the_same_page_is_not_added_twice_under_another_kind(client: Client, loaded: None) -> None:
    pid = bare_person("Test Twice Person")

    def add(kind: str, link: str) -> Any:
        values = {"person_id": pid, "link_kind_code": kind, "url": link}
        return send(client, "post", ADD_LINK, {"values": values, "reason": REASON,
                                               "source": SOURCE})  # fmt: skip

    assert add("official_website", "https://example.org/Twice/").status_code == 201
    again = add("official_profile_page", "https://example.org/twice")
    assert again.status_code == 409 and again.json()["error"]["code"] == "exists"
