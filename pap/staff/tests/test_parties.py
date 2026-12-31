"""Parties, fronts and front memberships through the staff edit API: add (one record per real
party), correct, colour and code checks, one front at a time, withdraw and restore, and the
party row rebuilt from the claims."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from django.core.cache import cache
from django.db import connection
from django.test import Client, override_settings

from pap.api.tests import pages
from pap.ingest import ids
from pap.ingest.ledger import Ledger, verify_chain
from pap.ingest.projector import Projector
from pap.ingest.workbooks import SourceDef
from pap.staff.tests.test_edits import ON, REASON, person_id, send, url

pytestmark = [pytest.mark.db, pytest.mark.django_db]

TPA = "pap-party:in/tpa"
TF = "pap-front:in/tf"
MEMBERSHIP = ids.front_membership(TF, TPA, "2030-01-01")
SOURCE = {
    "url": "https://example.org/eci/parties-2031",
    "title": "List of political parties",
    "publisher": "Test Election Commission",
    "record_type": "member_list",
}
COLUMNS = (
    "entity_id, public_id, name, short_name, slug, colour_hex, recognition_code, symbol, "
    "symbol_image_id, fact_refs"
)


@pytest.fixture(autouse=True)
def _fresh_throttle() -> None:
    cache.clear()


@pytest.fixture
def loaded(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    pages.load(tmp_path)
    pages.read_after_load(monkeypatch)


def edit(client: Client, public_id: str, values: dict[str, Any], **extra: Any) -> Any:
    return send(client, "patch", url(public_id), {"values": values, "reason": REASON, **extra})


def add(client: Client, kind: str, values: dict[str, Any], **extra: Any) -> Any:
    return send(
        client,
        "post",
        f"/staff/v1/kinds/{kind}/records",
        {"values": values, "reason": REASON, "source": SOURCE, **extra},
    )


def withdraw(client: Client, public_id: str, **extra: Any) -> Any:
    return send(client, "delete", url(public_id), {"reason": REASON, **extra})


def restore(client: Client, public_id: str) -> Any:
    return send(client, "post", url(public_id) + "/restore", {"reason": REASON})


def problems(response: Any) -> dict[str, str]:
    fields: dict[str, str] = response.json()["error"]["details"]["fields"]
    return fields


def row(public_id: str) -> dict[str, Any] | None:
    with connection.cursor() as cursor:
        cursor.execute(
            f"SELECT {COLUMNS} FROM party_current WHERE public_id = %s",  # noqa: S608
            (public_id,),
        )
        found = cursor.fetchone()
    if found is None:
        return None
    out = dict(zip([c.strip() for c in COLUMNS.split(",")], found, strict=True))
    for key in ("name", "short_name", "symbol", "fact_refs"):
        if isinstance(out[key], str):
            out[key] = json.loads(out[key])
    return out


def rows() -> list[tuple[Any, ...]]:
    with connection.cursor() as cursor:
        cursor.execute(f"SELECT {COLUMNS} FROM party_current ORDER BY entity_id")  # noqa: S608
        return [tuple(r) for r in cursor.fetchall()]


def _refs(raw: Any) -> dict[str, Any]:
    refs = json.loads(raw) if isinstance(raw, str) else raw
    return {k: v for k, v in (refs or {}).items() if v is not None}


# ---------------------------------------------------------------- the party row


def test_rebuilding_parties_gives_what_the_loader_wrote(tmp_path: Path) -> None:
    pages.load(tmp_path)
    loaded = rows()
    with connection.cursor() as cursor:
        ledger = Ledger(cursor, connection.connection)
        ledger.act_as("importer")
        for item in loaded:
            Projector(ledger).rebuild(item[0])
    rebuilt = rows()
    assert len(loaded) == len(rebuilt) >= 2  # TPA and the front TF
    for before, after in zip(loaded, rebuilt, strict=True):
        assert before[:-1] == after[:-1], before[1]
        old, new = _refs(before[-1]), _refs(after[-1])
        assert {k: new.get(k) for k in old} == old, before[1]


def test_a_party_known_by_its_abbreviation_is_named_by_it() -> None:
    """The MP and MLA workbook knows a party only by the abbreviation printed in a result."""
    with connection.cursor() as cursor:
        ledger = Ledger(cursor, connection.connection)
        ledger.act_as("importer")
        source = ledger.source(
            SourceDef("r", "Result sheet", "Test office", "https://example.org/r", "other"), "in"
        )
        entity_id = ledger.entity("pap-party:in/xyz", "party", "in")
        ledger.identity("party", entity_id, {"state_code": "in"})
        ledger.claim(entity_id, "in", "short_name.en", "XYZ", pages.READ_ON, source, {})
        Projector(ledger).rebuild(entity_id)
    found = row("pap-party:in/xyz")
    assert found is not None
    assert found["name"] == {"en": "XYZ"} and found["short_name"] == {"en": "XYZ"}
    assert found["slug"] == "xyz"
    assert found["fact_refs"]["name"] == found["fact_refs"]["short_name"]


# ---------------------------------------------------------------- the source


@override_settings(**ON)
def test_a_party_can_cite_a_link_already_used_in_kerala(client: Client, loaded: None) -> None:
    """Issue #132: the preview answered 500, as the link was filed under Kerala."""
    with connection.cursor() as cursor:
        ledger = Ledger(cursor, connection.connection)
        ledger.act_as("staff_console")
        kerala = ledger.source(
            SourceDef(
                "staff",
                SOURCE["title"],
                SOURCE["publisher"],
                SOURCE["url"],
                SOURCE["record_type"],
            ),
            "kl",
        )
    values = {"name.en": "Test Party Omega", "short_name.en": "TPO"}
    preview = send(
        client,
        "post",
        "/staff/v1/kinds/party/records",
        {"values": values, "reason": REASON, "source": SOURCE},
        check="1",
    )
    assert preview.status_code == 200, preview.content
    saved = add(client, "party", values)
    assert saved.status_code == 201, saved.content
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT id, state_code FROM source_record WHERE original_url = %s", (SOURCE["url"],)
        )
        assert cursor.fetchall() == [(kerala.id, "kl")]
        cursor.execute(
            "SELECT DISTINCT c.state_code, c.source_record_id FROM claim c "
            "JOIN entity e ON e.id = c.entity_id WHERE e.public_id = 'pap-party:in/tpo'"
        )
        assert cursor.fetchall() == [("in", kerala.id)]


# ---------------------------------------------------------------- correcting


@override_settings(**ON)
def test_correct_a_party(client: Client, loaded: None) -> None:
    response = edit(
        client,
        TPA,
        {
            "name.en": "Test Party Alpha (Kerala)",
            "colour_hex": "AABBCC",
            "recognition_code": "National party",
            "symbol.en": "Lamp",
            "symbol.ml": "വിളക്ക്",
        },
    )
    assert response.status_code == 200, response.content
    found = row(TPA)
    assert found is not None
    assert found["name"]["en"] == "Test Party Alpha (Kerala)"
    assert found["colour_hex"] == "#aabbcc" and found["recognition_code"] == "national"
    assert found["symbol"] == {"en": "Lamp", "ml": "വിളക്ക്"}
    page = pages.get(client, f"parties/{TPA}")["data"]
    assert page["name"]["value"]["en"] == "Test Party Alpha (Kerala)"
    assert page["name"]["verified"] is False
    for field, wrong in (
        ("colour_hex", "red"),
        ("recognition_code", "big party"),
        ("symbol.ml", "Lamp"),
    ):
        refused = edit(client, TPA, {field: wrong})
        assert refused.status_code in (400, 422), (field, refused.content)
    assert edit(client, TPA, {"short_name.en": None}).status_code == 400  # required


@override_settings(**ON)
def test_a_new_short_name_keeps_the_id_and_moves_the_slug(client: Client, loaded: None) -> None:
    assert edit(client, TPA, {"short_name.en": "TPAK"}).status_code == 200
    found = row(TPA)
    assert found is not None and found["slug"] == "tpak" and found["public_id"] == TPA
    assert pages.get(client, f"parties/{TPA}")["data"]["short_name"]["value"]["en"] == "TPAK"


# ---------------------------------------------------------------- adding


@override_settings(**ON)
def test_add_a_party_and_a_front(client: Client, loaded: None) -> None:
    party = add(client, "party", {"short_name.en": "NTP", "name.en": "New Test Party"})
    assert party.status_code == 201, party.content
    assert party.json()["data"]["id"] == "pap-party:in/ntp"
    found = row("pap-party:in/ntp")
    assert found is not None and found["name"] == {"en": "New Test Party"}
    front = add(client, "front", {"short_name.en": "NTF"})
    assert front.status_code == 201, front.content
    assert row("pap-front:in/ntf") is not None
    # Parties and fronts are national records.
    elsewhere = add(client, "party", {"short_name.en": "STP"}, state="kl")
    assert elsewhere.status_code == 400
    assert verify_chain(connection.cursor()) == []


@override_settings(**ON)
def test_one_record_per_real_party(client: Client, loaded: None) -> None:
    again = add(client, "party", {"short_name.en": "TPA"})
    assert again.status_code == 409 and again.json()["error"]["code"] == "exists"
    dotted = add(client, "party", {"short_name.en": "T.P.A."})
    assert dotted.status_code == 409
    assert dotted.json()["error"]["code"] == "possible_duplicate"
    same_name = add(client, "party", {"short_name.en": "TPX", "name.en": "test party alpha"})
    assert same_name.status_code == 409
    assert [p["id"] for p in same_name.json()["error"]["details"]["same_name"]] == [TPA]
    forced = add(
        client, "party", {"short_name.en": "TPX", "name.en": "Test Party Alpha"}, force_new=True
    )
    assert forced.status_code == 201, forced.content


# ---------------------------------------------------------------- memberships


@override_settings(**ON)
def test_a_party_is_in_one_front_at_a_time(client: Client, loaded: None) -> None:
    other = add(client, "front", {"short_name.en": "OTF"})
    assert other.status_code == 201
    otf = other.json()["data"]["id"]
    overlapping = add(
        client, "front_membership", {"front_id": otf, "party_id": TPA, "from_on": "2031-01-01"}
    )
    assert overlapping.status_code == 422, overlapping.content
    assert MEMBERSHIP in problems(overlapping)["from_on"]
    left = edit(client, MEMBERSHIP, {"to_on": "2031-01-01"})
    assert left.status_code == 200, left.content
    moved = add(
        client, "front_membership", {"front_id": otf, "party_id": TPA, "from_on": "2031-01-01"}
    )
    assert moved.status_code == 201, moved.content
    reopen = edit(client, MEMBERSHIP, {"to_on": None})
    assert reopen.status_code == 422 and "to_on" in problems(reopen)
    backwards = edit(client, MEMBERSHIP, {"to_on": "2029-01-01"})
    assert backwards.status_code == 422 and "to_on" in problems(backwards)
    fixed = edit(client, MEMBERSHIP, {"from_on": "2030-02-01"})
    assert fixed.status_code == 422 and fixed.json()["error"]["code"] == "part_of_id"


@override_settings(**ON)
def test_a_membership_names_a_live_front_and_party(client: Client, loaded: None) -> None:
    wrong = add(
        client, "front_membership", {"front_id": TPA, "party_id": TF, "from_on": "2032-01-01"}
    )
    assert wrong.status_code == 400
    assert set(problems(wrong)) == {"front_id", "party_id"}


# ---------------------------------------------------------------- withdraw and restore


@override_settings(**ON)
def test_a_party_in_use_cannot_be_withdrawn(client: Client, loaded: None) -> None:
    # TPA issued a manifesto (an identity link): held in place.
    held = withdraw(client, TPA, cascade=True)
    assert held.status_code == 409 and held.json()["error"]["code"] == "still_used"
    assert [u["kind"] for u in held.json()["error"]["details"]["used_by"]] == ["manifesto"]
    # A party a candidacy names (a claim) cannot go either, until the candidacy changes.
    new = add(client, "party", {"short_name.en": "NTP"}).json()["data"]["id"]
    candidacy = ids.candidacy(
        ids.contest(pages.ELECTION, pages.AC77), person_id("Test Candidate Two")
    )
    assert edit(client, candidacy, {"party_id": new}).status_code == 200
    named = withdraw(client, new)
    assert named.status_code == 409 and named.json()["error"]["code"] == "still_named"
    assert named.json()["error"]["details"]["named_by"] == [
        {"id": candidacy, "kind": "candidacy", "field": "party_id"}
    ]
    assert edit(client, candidacy, {"party_id": "independent"}).status_code == 200
    assert withdraw(client, new).status_code == 200


@override_settings(**ON)
def test_withdraw_and_restore_a_front_with_its_members(client: Client, loaded: None) -> None:
    alone = withdraw(client, TF)
    assert alone.status_code == 409 and alone.json()["error"]["code"] == "has_children"
    gone = withdraw(client, TF, cascade=True)
    assert gone.status_code == 200, gone.content
    assert gone.json()["data"]["also"] == [MEMBERSHIP]
    assert row(TF) is None
    assert TF not in {p["id"] for p in pages.get(client, "parties")["data"]}
    assert client.get(f"/api/v1/parties/{TF}").status_code == 404
    early = restore(client, MEMBERSHIP)
    assert early.status_code == 409
    assert early.json()["error"]["details"]["withdrawn_parents"] == [TF]
    assert restore(client, TF).status_code == 200
    assert restore(client, MEMBERSHIP).status_code == 200
    found = row(TF)
    assert found is not None and found["name"]["en"] == "Test Front"
    assert verify_chain(connection.cursor()) == []


@override_settings(**ON)
def test_find_parties_fronts_and_memberships(client: Client, loaded: None) -> None:
    def found(kind: str, q: str) -> list[str]:
        response = client.get(f"/staff/v1/kinds/{kind}/records", {"q": q})
        assert response.status_code == 200, response.content
        return [r["id"] for r in response.json()["data"]["records"]]

    assert found("party", "tpa") == [TPA]
    assert found("party", "alpha") == [TPA]
    assert found("front", "test front") == [TF]
    assert found("front_membership", "tpa") == [MEMBERSHIP]
    assert withdraw(client, TF, cascade=True).status_code == 200
    assert found("front", "test front") == [TF]  # a withdrawn one can still be found


# ---------------------------------------------------------------- party roles (A21, D17, D18)

# A position is filed under the person's state, so it cites a Kerala source, not the national one.
HELD = {
    "source": {
        "url": "https://example.org/party/state-committee-2030",
        "title": "State committee list 2030",
        "publisher": "Test Party Alpha",
    }
}


@override_settings(**ON)
def test_party_roles_are_made_once_and_held_by_people(client: Client, loaded: None) -> None:
    made = add(
        client,
        "party_role",
        {
            "party_id": TPA,
            "name.en": "State Secretary",
            "name.ml": "സംസ്ഥാന സെക്രട്ടറി",
            "level_code": "state",
        },
    )
    assert made.status_code == 201, made.content
    role = made.json()["data"]["id"]
    assert role == "pap-partyrole:pap-party:in/tpa#state-secretary"
    again = add(client, "party_role", {"party_id": TPA, "name.en": "State Secretary"})
    assert again.status_code == 409
    wrong_level = add(client, "party_role", {"party_id": TPA, "name.en": "X", "level_code": "ward"})
    assert wrong_level.status_code == 400

    pid = person_id("Test Candidate One")
    held = add(
        client,
        "party_position",
        {"party_id": TPA, "person_id": pid, "party_role_id": role, "start_on": "2030-01-01"},
        **HELD,
    )
    assert held.status_code == 201, held.content
    position = client.get(url(held.json()["data"]["id"])).json()["data"]
    shown = {f["key"]: f["shown"] for f in position["fields"] if f["shown"]}
    assert shown["role.en"]["value"] == "State Secretary"  # taken from the role

    roles = client.get(f"/staff/v1/records/{TPA}/sections", {"only": "party_role"}).json()["data"]
    listed = roles["sections"][0]["rows"]
    assert [row["label"] for row in listed] == ["Test Party Alpha (TPA) · State Secretary"]
    options = client.get("/staff/v1/options/party_role").json()["data"]["options"]
    assert [o["label"] for o in options] == ["Test Party Alpha (TPA) · State Secretary"]
    nothing = add(client, "party_position", {"party_id": TPA, "person_id": pid}, **HELD)
    assert nothing.status_code == 422
    assert "party_role_id" in nothing.json()["error"]["details"]["fields"]


@override_settings(**ON)
def test_a_position_holds_a_role_of_its_own_party(client: Client, loaded: None) -> None:
    other = add(
        client,
        "party",
        {"short_name.en": "TPB", "name.en": "Test Party Beta", "name.ml": "ടെസ്റ്റ് പാർട്ടി"},
    )
    assert other.status_code == 201, other.content
    role = add(
        client, "party_role", {"party_id": other.json()["data"]["id"], "name.en": "Treasurer"}
    ).json()["data"]["id"]
    refused = add(
        client,
        "party_position",
        {"party_id": TPA, "person_id": person_id("Test Candidate One"), "party_role_id": role},
        **HELD,
    )
    assert refused.status_code == 422
    assert "another party" in refused.json()["error"]["details"]["fields"]["party_role_id"]
