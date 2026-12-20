"""Topics, topic card labels, local body type labels and the coverage register through the
staff API. They are reference rows, not claims: a row changes in place, the audit columns
say who changed it, codes never change, and a dataset requested by RTI names its request.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from django.core.cache import cache
from django.db import connection
from django.test import Client, override_settings

from pap.api.tests import pages
from pap.staff.tests.conftest import ADMIN
from pap.staff.tests.test_edits import ON, REASON, send, url
from pap.staff.tests.test_new_places import add

pytestmark = [pytest.mark.db, pytest.mark.django_db]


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


def organisation(client: Client) -> str:
    response = add(
        client,
        "organisation",
        {"name.en": "Test Water Authority", "org_kind_code": "agency"},
    )
    assert response.status_code == 201, response.json()
    return str(response.json()["data"]["id"])


@override_settings(**ON)
def test_add_and_relabel_a_topic(client: Client, loaded: None) -> None:
    body = {"code": "coastal_safety", "label": {"en": "Coastal safety"}, "reason": REASON}
    added = send(client, "post", "/staff/v1/topics", body)
    assert added.status_code == 201, added.json()
    assert send(client, "post", "/staff/v1/topics", body).status_code == 409
    for wrong in (
        {**body, "code": "Coastal Safety"},
        {**body, "code": "beaches", "label": {"ml": "Beaches"}},  # Latin text as Malayalam
        {**body, "code": "beaches", "label": {"ml": "കടൽത്തീരം"}},  # no English
        {**body, "code": "beaches", "label": {"en": "Call 9876543210"}},
        {"code": "beaches", "label": {"en": "Beaches"}},  # no reason
    ):
        assert send(client, "post", "/staff/v1/topics", wrong).status_code == 400, wrong
    relabel = send(
        client,
        "patch",
        "/staff/v1/topics/coastal_safety",
        {"label": {"ml": "തീരസുരക്ഷ"}, "reason": REASON},
    )
    assert relabel.status_code == 200, relabel.json()
    row = one(
        "SELECT t.label ->> 'en', t.label ->> 'ml', u.username FROM topic t "
        "JOIN \"user\" u ON u.id = t.updated_by WHERE t.code = 'coastal_safety'"
    )
    assert row == ("Coastal safety", "തീരസുരക്ഷ", ADMIN)  # the signed-in person
    missing = send(client, "patch", "/staff/v1/topics/nothing", {"label": {}, "reason": REASON})
    assert missing.status_code == 404
    listed = client.get("/staff/v1/topics").json()["data"]["topics"]
    assert "coastal_safety" in [t["code"] for t in listed]
    # A promise may now take the new topic.
    with connection.cursor() as cursor:
        cursor.execute("SELECT public_id FROM entity WHERE entity_type_code = 'promise' LIMIT 1")
        promise = cursor.fetchone()[0]
    topic = send(
        client,
        "patch",
        url(promise),
        {"values": {"topic_code": "coastal_safety"}, "reason": REASON},
    )
    assert topic.status_code == 200, topic.json()


@override_settings(**ON)
def test_a_topic_card_names_departments(client: Client, loaded: None) -> None:
    send(
        client,
        "post",
        "/staff/v1/topics",
        {"code": "drinking_water", "label": {"en": "Drinking water"}, "reason": REASON},
    )
    org = organisation(client)
    path = "/staff/v1/topics/drinking_water/organisations"
    added = send(client, "post", path, {"organisation_id": org, "sort_order": 1, "reason": REASON})
    assert added.status_code == 201, added.json()
    assert added.json()["data"]["state"] == "kl"
    again = send(client, "post", path, {"organisation_id": org, "reason": REASON})
    assert again.status_code == 409
    not_an_org = send(client, "post", path, {"organisation_id": pages.AC77, "reason": REASON})
    assert not_an_org.status_code == 400
    [card] = [
        t
        for t in client.get("/staff/v1/topics").json()["data"]["topics"]
        if t["code"] == "drinking_water"
    ]
    assert card["labels"][0]["organisation_id"] == org
    # The label holds the organisation in place until it is taken off.
    held = send(client, "delete", url(org), {"reason": REASON})
    assert held.status_code == 409
    removed = send(client, "delete", f"{path}/{org}", {"reason": REASON})
    assert removed.status_code == 200, removed.json()
    assert send(client, "delete", f"{path}/{org}", {"reason": REASON}).status_code == 404
    assert send(client, "delete", url(org), {"reason": REASON}).status_code == 200


@override_settings(**ON)
def test_local_body_type_labels(client: Client, loaded: None) -> None:
    types = client.get("/staff/v1/local-body-types").json()["data"]["types"]
    assert {t["code"] for t in types} >= {"gp", "mty", "mcorp"}
    changed = send(
        client,
        "patch",
        "/staff/v1/local-body-types/mty",
        {"label": {"ml": "നഗരസഭ"}, "reason": REASON},
    )
    assert changed.status_code == 200, changed.json()
    assert changed.json()["data"]["label"] == {"en": "Municipality", "ml": "നഗരസഭ"}
    gone = send(
        client, "patch", "/staff/v1/local-body-types/xx", {"label": {"en": "X"}, "reason": REASON}
    )
    assert gone.status_code == 404
    no_english = send(
        client, "patch", "/staff/v1/local-body-types/mty", {"label": {"en": None}, "reason": REASON}
    )
    assert no_english.status_code == 400


@override_settings(**ON)
def test_the_coverage_register(client: Client, loaded: None) -> None:
    body = {"place_id": pages.WARD3, "dataset_code": "site_checks", "reason": REASON}
    set_ = send(client, "put", "/staff/v1/coverage", {**body, "state": "partial"})
    assert set_.status_code == 200, set_.json()
    shown = client.get("/staff/v1/coverage", {"place": pages.WARD3}).json()["data"]["coverage"]
    assert {"dataset_code": "site_checks", "state": "partial"}.items() <= next(
        c for c in shown if c["dataset_code"] == "site_checks"
    ).items()
    again = send(client, "put", "/staff/v1/coverage", {**body, "state": "available"})
    assert again.status_code == 200
    count = one(
        "SELECT count(*), max(coverage_state_code) FROM coverage_entry c JOIN entity e "
        "ON e.id = c.place_id WHERE e.public_id = %s AND c.dataset_code = 'site_checks'",
        pages.WARD3,
    )
    assert count == (1, "available")
    rti = send(client, "put", "/staff/v1/coverage", {**body, "state": "requested"})
    assert rti.status_code == 400 and "rti_request_id" in rti.json()["error"]["message"]
    request = one(
        "INSERT INTO rti_request (target_entity_id, topic_code, receiving_office_name, "
        "request_text, workflow_state_code) SELECT id, 'works', '{\"en\": \"Test office\"}', "
        "'{\"en\": \"RTI letter 1\"}', 'filed' FROM entity WHERE public_id = %s RETURNING id",
        pages.WARD3,
    )[0]
    unknown = send(
        client,
        "put",
        "/staff/v1/coverage",
        {**body, "state": "requested", "rti_request_id": "pap-rti:nothing"},
    )
    assert unknown.status_code == 400
    requested = send(
        client,
        "put",
        "/staff/v1/coverage",
        {**body, "state": "requested", "rti_request_id": str(request)},
    )
    assert requested.status_code == 200, requested.json()
    shown = client.get("/staff/v1/coverage", {"place": pages.WARD3}).json()["data"]["coverage"]
    [row] = [c for c in shown if c["dataset_code"] == "site_checks"]
    assert row["state"] == "requested" and row["rti_request_id"] == str(request)
    for wrong in (
        {**body, "state": "done"},
        {**body, "dataset_code": "gossip", "state": "missing"},
        {**body, "state": "missing", "checked_on": "2099-01-01"},
        {**body, "place_id": "pap-party:in/nothing", "state": "missing"},
    ):
        response = send(client, "put", "/staff/v1/coverage", wrong)
        assert response.status_code in (400, 404), wrong
    assert client.get("/staff/v1/coverage").status_code == 400


@override_settings(**ON)
def test_the_coverage_grid_periods_and_bulk_set(client: Client, loaded: None) -> None:
    # The collection loader's old key reads as "current" until a staff set moves it.
    one(
        "INSERT INTO coverage_entry (place_id, dataset_code, coverage_key, coverage_state_code, "
        "last_checked_at) SELECT id, 'wards', 'collection', 'partial', now() FROM entity "
        "WHERE public_id = %s RETURNING id",
        pages.BODY,
    )
    grid = client.get(
        "/staff/v1/coverage/grid", {"within": pages.BODY, "dataset": "wards", "page_size": "200"}
    ).json()["data"]
    assert grid["period"] == {"code": "current", "label": "Current"}
    assert grid["datasets"] == [{"code": "wards", "label": grid["datasets"][0]["label"]}]
    ward = next(p for p in grid["places"] if p["id"] == pages.WARD3)
    cell = ward["cells"]["wards"]
    assert cell["state"]["label"] == "Partly available" and cell["inherited"] is True
    assert cell["inherited_from"]["id"] == pages.BODY  # from the local body above it
    body_row = client.get("/staff/v1/coverage/grid", {"q": pages.BODY}).json()["data"]["places"]
    assert body_row[0]["cells"]["wards"]["holds"]["count"] >= 1  # wards PAP holds, counted

    # One state for the body and every ward inside it, previewed first.
    body = {
        "place_id": pages.BODY,
        "include_inside": True,
        "dataset_code": "ward_members_and_local_body_heads",
        "state": "not_added_yet",
        "period": "2025-30",
        "reason": REASON,
    }
    preview = client.put("/staff/v1/coverage?check=1", body, content_type="application/json")
    assert preview.status_code == 200, preview.json()
    shown = preview.json()["data"]
    assert len(shown["changes"]) >= 2 and shown["changes"][0]["after"]["label"] == "Not added yet"
    assert any(w["code"] == "many_places" for w in shown["warnings"])
    assert one("SELECT count(*) FROM coverage_entry WHERE coverage_key = '2025-30'") == (
        0,
    )  # a preview saves nothing
    saved = send(client, "put", "/staff/v1/coverage", body)
    assert saved.status_code == 200
    assert one("SELECT count(*) FROM coverage_entry WHERE coverage_key = '2025-30'")[0] >= 2

    place = client.get("/staff/v1/coverage", {"place": pages.WARD3, "period": "2025-30"}).json()[
        "data"
    ]
    members = next(
        d for d in place["datasets"] if d["dataset"]["code"] == "ward_members_and_local_body_heads"
    )
    assert members["entries"][0]["period"] == {"code": "2025-30", "label": "2025-30"}
    assert members["entries"][0]["state"]["code"] == "not_added_yet"
    periods = client.get("/staff/v1/coverage/grid", {"q": pages.BODY}).json()["data"]["periods"]
    assert [p["code"] for p in periods][:2] == ["current", "2025-30"]

    # Setting "current" moves the old loader's row instead of keeping two current rows.
    moved = send(
        client,
        "put",
        "/staff/v1/coverage",
        {"place_id": pages.BODY, "dataset_code": "wards", "state": "available", "reason": REASON},
    )
    assert moved.json()["data"]["changes"][0]["before"]["code"] == "partial"
    keys = one(
        "SELECT string_agg(coverage_key, ',') FROM coverage_entry c JOIN entity e ON "
        "e.id = c.place_id WHERE e.public_id = %s AND c.dataset_code = 'wards'",
        pages.BODY,
    )
    assert keys == ("current",)
    assert send(client, "put", "/staff/v1/coverage", {**body, "period": "soon"}).status_code == 400
