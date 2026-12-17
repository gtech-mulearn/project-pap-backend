"""Organisations and official IDs through the staff edit API.

Organisations: add (one record per real body, national bodies under 'in'), correct (the ID
stays, the slug follows the name), no parent loops, no move between national and state,
withdraw refused while named, the row rebuilt from the claims as the loader wrote it.

Official IDs (external_id, alter 0019): add with a source, one key names one record, retire
(never delete), a retired mapping is not re-added by a reload, and lookups skip it.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from django.core.cache import cache
from django.db import DatabaseError, connection, transaction
from django.test import Client, override_settings

from pap.api.tests import pages
from pap.ingest.ledger import Ledger, verify_chain
from pap.ingest.projector import Projector
from pap.staff.tests.test_edits import ON, REASON, send, url

pytestmark = [pytest.mark.db, pytest.mark.django_db]

SOURCE = {
    "url": "https://example.org/gov/departments",
    "title": "List of departments",
    "publisher": "Test Government",
    "record_type": "government_order",
}
KWA = "pap-org:kl/test-water-authority"


@pytest.fixture(autouse=True)
def _fresh_throttle() -> None:
    cache.clear()


@pytest.fixture
def loaded(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    pages.load(tmp_path)
    pages.read_after_load(monkeypatch)


def add(client: Client, values: dict[str, Any], **extra: Any) -> Any:
    return send(
        client,
        "post",
        "/staff/v1/kinds/organisation/records",
        {"values": values, "reason": REASON, "source": SOURCE, **extra},
    )


def edit(client: Client, public_id: str, values: dict[str, Any]) -> Any:
    return send(client, "patch", url(public_id), {"values": values, "reason": REASON})


def org_row(public_id: str) -> dict[str, Any] | None:
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT name, short_name, org_kind_code, government_level_code, slug, "
            "parent_org_id, state_code FROM organisation_current WHERE public_id = %s",
            (public_id,),
        )
        found = cursor.fetchone()
    if found is None:
        return None
    keys = ("name", "short_name", "kind", "level", "slug", "parent", "state")
    out = dict(zip(keys, found, strict=True))
    for key in ("name", "short_name"):
        if isinstance(out[key], str):
            out[key] = json.loads(out[key])
    return out


def water(client: Client, **extra: Any) -> Any:
    return add(
        client,
        {
            "name.en": "Test Water Authority",
            "name.ml": "ടെസ്റ്റ് ജല അതോറിറ്റി",
            "short_name.en": "TWA",
            "org_kind_code": "agency",
            "government_level_code": "state",
        },
        **extra,
    )


# ---------------------------------------------------------------- organisations


@override_settings(**ON)
def test_add_organisation_writes_identity_claims_and_row(client: Client) -> None:
    response = water(client)
    assert response.status_code == 201, response.json()
    assert response.json()["data"]["id"] == KWA
    row = org_row(KWA)
    assert row is not None
    assert row["name"] == {"en": "Test Water Authority", "ml": "ടെസ്റ്റ് ജല അതോറിറ്റി"}
    assert row["short_name"] == {"en": "TWA"}
    assert (row["kind"], row["level"], row["slug"], row["state"]) == (
        "agency",
        "state",
        "test-water-authority",
        "kl",
    )
    assert verify_chain(connection.cursor()) == []


@override_settings(**ON)
def test_same_name_is_a_possible_duplicate_until_force_new(client: Client) -> None:
    assert water(client).status_code == 201
    again = add(client, {"name.en": "T.W.A.", "org_kind_code": "office"})
    assert again.status_code == 409
    assert again.json()["error"]["code"] == "possible_duplicate"
    assert again.json()["error"]["details"]["same_name"][0]["id"] == KWA
    # A different body with the very same name gets its own ID, never the first one's.
    forced = water(client, force_new=True)
    assert forced.status_code == 201
    assert forced.json()["data"]["id"] == f"{KWA}-2"


@override_settings(**ON)
def test_union_body_is_national_and_cannot_be_moved(client: Client) -> None:
    response = add(
        client,
        {
            "name.en": "Test Union Ministry",
            "org_kind_code": "department",
            "government_level_code": "national",
        },
    )
    assert response.status_code == 201
    public_id = response.json()["data"]["id"]
    assert public_id == "pap-org:in/test-union-ministry"
    moved = edit(client, public_id, {"government_level_code": "state"})
    assert moved.status_code == 422
    assert "government_level_code" in moved.json()["error"]["details"]["fields"]
    # And a state body cannot become national.
    water(client)
    up = edit(client, KWA, {"government_level_code": "national"})
    assert up.status_code == 422


@override_settings(**ON)
def test_parent_cannot_loop(client: Client) -> None:
    water(client)
    office = add(
        client,
        {"name.en": "Test Water Office Aluva", "org_kind_code": "office", "parent_org_id": KWA},
    )
    assert office.status_code == 201, office.json()
    office_id = office.json()["data"]["id"]
    assert org_row(office_id)["parent"] is not None  # type: ignore[index]
    loop = edit(client, KWA, {"parent_org_id": office_id})
    assert loop.status_code == 422
    assert "loop" in loop.json()["error"]["details"]["fields"]["parent_org_id"]
    itself = edit(client, KWA, {"parent_org_id": KWA})
    assert itself.status_code == 422


@override_settings(**ON)
def test_corrected_name_keeps_the_id_and_moves_the_slug(client: Client) -> None:
    water(client)
    response = edit(
        client, KWA, {"name.en": "Test Water Authority Kerala", "org_kind_code": "authority"}
    )
    assert response.status_code == 200, response.json()
    row = org_row(KWA)
    assert row is not None
    assert row["slug"] == "test-water-authority-kerala"
    assert row["kind"] == "authority"
    assert row["name"]["en"] == "Test Water Authority Kerala"


@override_settings(**ON)
def test_withdraw_refused_while_named_then_restored(client: Client, loaded: None) -> None:
    water(client)
    scheme = "pap-scheme:kl/test_sdf"
    named = edit(client, scheme, {"administering_org_id": KWA})
    assert named.status_code == 200, named.json()
    refused = send(client, "delete", url(KWA), {"reason": REASON})
    assert refused.status_code == 409
    assert refused.json()["error"]["code"] == "still_named"
    cleared = send(
        client, "delete", url(scheme, "/fields/administering_org_id"), {"reason": REASON}
    )
    assert cleared.status_code == 200, cleared.json()
    gone = send(client, "delete", url(KWA), {"reason": REASON})
    assert gone.status_code == 200, gone.json()
    assert org_row(KWA) is None
    # A withdrawn organisation cannot be named again until it is restored.
    again = edit(client, scheme, {"administering_org_id": KWA})
    assert again.status_code == 400
    back = send(client, "post", url(KWA, "/restore"), {"reason": REASON})
    assert back.status_code == 200
    assert org_row(KWA) is not None


@override_settings(**ON)
def test_withdraw_refused_while_a_topic_label_names_it(client: Client) -> None:
    """A topic card's department label (topic_organisation) is a row outside the registry;
    it still blocks the withdrawal, so no page shows a label for a withdrawn body."""
    water(client)
    with connection.cursor() as cursor:
        cursor.execute(
            "INSERT INTO topic (code, label) VALUES ('test_water', '{\"en\": \"Water\"}') "
            "RETURNING id"
        )
        topic_id = cursor.fetchone()[0]
        cursor.execute(
            "INSERT INTO topic_organisation (state_code, topic_id, organisation_id) "
            "SELECT 'kl', %s, id FROM entity WHERE public_id = %s",
            (topic_id, KWA),
        )
    refused = send(client, "delete", url(KWA), {"reason": REASON})
    assert refused.status_code == 409
    assert refused.json()["error"]["code"] == "still_used"
    used_by = refused.json()["error"]["details"]["used_by"]
    assert used_by == [{"id": "topic card label: test_water", "kind": "topic labels"}]


@override_settings(**ON)
def test_search_finds_by_short_name(client: Client) -> None:
    water(client)
    found = client.get("/staff/v1/kinds/organisation/records?q=TWA").json()["data"]["records"]
    assert [r["id"] for r in found] == [KWA]


def test_rebuild_gives_what_the_loader_wrote(tmp_path: Path) -> None:
    data = pages.rows()
    data["Organisations"] = [
        {
            "row_ref": "ORG-0001",
            "name_en": "Test Housing Department",
            "name_local": "ടെസ്റ്റ് ഭവന വകുപ്പ്",
            "short_name": "THD",
            "kind": "Department",
            "gov_level": "State",
            "source_ref": "SRC-0002",
        }
    ]
    pages.load(tmp_path, data)
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT entity_id, name, short_name, org_kind_code, government_level_code, slug "
            "FROM organisation_current ORDER BY entity_id"
        )
        before = [tuple(r) for r in cursor.fetchall()]
        assert len(before) == 1
        ledger = Ledger(cursor, connection.connection)
        ledger.act_as("importer")
        Projector(ledger).rebuild(before[0][0])
        cursor.execute(
            "SELECT entity_id, name, short_name, org_kind_code, government_level_code, slug "
            "FROM organisation_current ORDER BY entity_id"
        )
        after = [tuple(r) for r in cursor.fetchall()]
    assert before == after


# ---------------------------------------------------------------- official IDs


def ext(client: Client, public_id: str, body: dict[str, Any], **query: str) -> Any:
    return send(
        client,
        "post",
        url(public_id, "/external-ids"),
        {"reason": REASON, "source": SOURCE, **body},
        **query,
    )


def listing(client: Client, public_id: str) -> list[dict[str, Any]]:
    response = client.get(url(public_id, "/external-ids"))
    assert response.status_code == 200
    rows: list[dict[str, Any]] = response.json()["data"]["external_ids"]
    return rows


@override_settings(**ON)
def test_add_list_and_retire_an_official_id(client: Client, loaded: None) -> None:
    body = {"system": "wikidata", "key": "Q999001"}
    preview = ext(client, pages.BODY, body, check="1")
    assert preview.status_code == 200 and preview.json()["data"]["saved"] is False
    assert not [r for r in listing(client, pages.BODY) if r["system"] == "wikidata"]

    added = ext(client, pages.BODY, body)
    assert added.status_code == 201, added.json()
    xid = added.json()["data"]["external_id"]
    assert ext(client, pages.BODY, body).json()["error"]["code"] == "exists"
    held = ext(client, pages.WARD3, body)
    assert held.status_code == 409
    assert held.json()["error"]["details"]["held_by"] == [pages.BODY]

    retired = send(client, "post", f"/staff/v1/external-ids/{xid}/retire", {"reason": REASON})
    assert retired.status_code == 200 and retired.json()["data"]["changed"] is True
    again = send(client, "post", f"/staff/v1/external-ids/{xid}/retire", {"reason": REASON})
    assert again.json()["data"]["changed"] is False
    shown = [r for r in listing(client, pages.BODY) if r["system"] == "wikidata"]
    assert len(shown) == 1 and shown[0]["retired"] is True
    assert shown[0]["retired_reason"] == {"en": REASON}

    # The key is free again: the ward may now take it, and the history keeps both.
    assert ext(client, pages.WARD3, body).status_code == 201


@override_settings(**ON)
def test_retired_mapping_is_not_re_added_by_a_reload(client: Client, loaded: None) -> None:
    rows = [r for r in listing(client, pages.BODY) if r["system"] == "sec_local_body"]
    with connection.cursor() as cursor:
        ledger = Ledger(cursor, connection.connection)
        ledger.act_as("importer")
        body_id = ledger.fetch_required(
            "SELECT id FROM entity WHERE public_id = %s", (pages.BODY,)
        )[0]
        ledger.external_id(body_id, "kl", "sec_local_body", "SEC-T1")
    rows = [r for r in listing(client, pages.BODY) if r["system"] == "sec_local_body"]
    assert len(rows) == 1
    send(
        client,
        "post",
        f"/staff/v1/external-ids/{rows[0]['external_id']}/retire",
        {"reason": REASON},
    )
    with connection.cursor() as cursor:
        ledger = Ledger(cursor, connection.connection)
        ledger.act_as("importer")
        ledger.external_id(body_id, "kl", "sec_local_body", "SEC-T1")  # the same sheet again
        assert ledger.find_external("kl", "sec_local_body", "SEC-T1") is None
        assert ledger.find_external_everywhere("kl", "sec_local_body", "SEC-T1") == []
    assert len([r for r in listing(client, pages.BODY) if r["system"] == "sec_local_body"]) == 1


@override_settings(**ON)
def test_retired_rows_never_change_or_go(client: Client, loaded: None) -> None:
    added = ext(client, pages.BODY, {"system": "wikidata", "key": "Q42"})
    xid = added.json()["data"]["external_id"]
    send(client, "post", f"/staff/v1/external-ids/{xid}/retire", {"reason": REASON})
    for statement in (
        "UPDATE external_id SET retired_at = NULL, retired_by = NULL, retired_reason = NULL "
        "WHERE id = %s",
        "UPDATE external_id SET external_key = 'Q43' WHERE id = %s",
        "DELETE FROM external_id WHERE id = %s",
    ):
        with pytest.raises(DatabaseError), transaction.atomic(), connection.cursor() as cursor:
            cursor.execute(statement, (xid,))


@override_settings(**ON)
def test_official_id_refusals(client: Client, loaded: None) -> None:
    unknown = ext(client, pages.BODY, {"system": "made_up", "key": "1"})
    assert unknown.status_code == 400
    phone = ext(client, pages.BODY, {"system": "wikidata", "key": "+91 98470 12345"})
    assert phone.status_code == 400
    no_source = send(
        client,
        "post",
        url(pages.BODY, "/external-ids"),
        {"reason": REASON, "system": "wikidata", "key": "Q1"},
    )
    assert no_source.status_code == 400
    missing = send(
        client,
        "post",
        "/staff/v1/external-ids/00000000-0000-7000-8000-000000000000/retire",
        {"reason": REASON},
    )
    assert missing.status_code == 404
