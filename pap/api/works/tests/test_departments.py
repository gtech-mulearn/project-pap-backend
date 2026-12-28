"""The department filter of the works list (issue #86)."""

from __future__ import annotations

import pytest
from django.test import Client

from pap.api.tests.pages import get
from pap.api.works.departments import name_id
from pap.api.works.tests.seed import Seed

pytestmark = [pytest.mark.db, pytest.mark.django_db]


def test_works_are_filtered_by_department(client: Client) -> None:
    seed = Seed()
    pwd, water = {"en": "PWD (Roads_Kochi)"}, {"en": "Water Authority"}
    first = seed.work("w1", implementing_office_name=pwd)
    second = seed.work("w2", implementing_office_name=pwd, places=("ward2",))
    seed.work("w3", implementing_office_name=water)
    seed.work("w4")  # names no office

    found = get(client, "works/departments")["data"]
    assert {(d["id"], d["works"]) for d in found} == {
        ("pwd-roads-kochi", 2),
        ("water-authority", 1),
    }
    answer = get(client, "works", department="pwd-roads-kochi")
    assert {w["id"] for w in answer["data"]} == {first.public_id, second.public_id}
    assert answer["meta"]["total"] == 2

    ward = seed.places["ward1"].public_id
    assert get(client, "works", department="pwd-roads-kochi", place=ward)["meta"]["total"] == 1
    counts = {d["id"]: d["works"] for d in get(client, "works/departments", place=ward)["data"]}
    assert counts == {"pwd-roads-kochi": 1, "water-authority": 1}


def test_an_unknown_department_is_refused(client: Client) -> None:
    Seed().work("w1", implementing_office_name={"en": "PWD"})
    assert "department" in get(client, "works", 400, department="pdw")["error"]["message"]


def test_the_id_comes_from_the_name() -> None:
    assert name_id({"en": "ERNAKULAM(DISTRICT COLLECTOR ERNAKULAM_IDA)"}) == (
        "ernakulam-district-collector-ernakulam-ida"
    )
    assert name_id({"ml": "ജല അതോറിറ്റി"}) != ""
    assert name_id(None) == ""
