"""The department filter of the works list (issue #86)."""

from __future__ import annotations

import pytest
from django.test import Client

from pap.api.tests.pages import get
from pap.api.works.departments import name_id
from pap.api.works.offices import readable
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


# ---------------------------------------------------------------- readable names (#105)

IDA = "ERNAKULAM(DISTRICT COLLECTOR ERNAKULAM_IDA)"
DISTRICTS = {"ernakulam": {"en": "Ernakulam", "ml": "എറണാകുളം"}}


def test_the_export_name_is_shown_readable() -> None:
    assert readable({"en": IDA}, DISTRICTS) == {
        "en": "District Collector, Ernakulam",
        "ml": "ജില്ലാ കളക്ടർ, എറണാകുളം",
    }
    # A recorded Malayalam name wins; an unknown district gets no Malayalam.
    assert readable({"en": IDA, "ml": "രേഖയിലെ പേര്"}, DISTRICTS)["ml"] == "രേഖയിലെ പേര്"
    assert readable({"en": IDA}, {}) == {"en": "District Collector, Ernakulam"}
    assert readable({"en": IDA}, {"ernakulam": {"en": "Ernakulam"}}) == {
        "en": "District Collector, Ernakulam"
    }
    spaced = " ernakulam ( District  Collector Ernakulam_ida ) "
    assert readable({"en": spaced}, DISTRICTS)["en"] == "District Collector, Ernakulam"


@pytest.mark.parametrize(
    "name",
    [
        {"en": "PWD (Roads_Kochi)"},
        {"en": "ERNAKULAM(DISTRICT COLLECTOR IDUKKI_IDA)"},  # two districts: not ours to pick
        {"en": "ERNAKULAM(BLOCK OFFICER ERNAKULAM_IDA)"},  # an office we have no name for
        {"en": "DISTRICT COLLECTOR ERNAKULAM"},
        {"ml": "ജില്ലാ കളക്ടർ"},
        {"en": None},
        {},
        None,
    ],
)
def test_any_other_name_stays_as_recorded(name: object) -> None:
    assert readable(name, DISTRICTS) == name


def test_works_and_departments_show_both_names(client: Client) -> None:
    seed = Seed()
    district = seed.entity("ocd-division/country:in/state:kl/district:555", "district")
    seed.current(
        "place_current",
        district,
        {"place_type_code": "district", "name": DISTRICTS["ernakulam"], "slug": "ernakulam"},
    )
    work = seed.work("w1", implementing_office_name={"en": IDA})
    seed.work("w2", implementing_office_name={"en": "Council"})
    seed.work("w3")
    shown = readable({"en": IDA}, DISTRICTS)

    rows = get(client, "works/departments")["data"]
    assert [d["name"]["en"] for d in rows] == ["Council", "District Collector, Ernakulam"]
    assert rows[1] == {
        "id": "ernakulam-district-collector-ernakulam-ida",  # as before: links keep working
        "name": shown,
        "name_in_source": {"en": IDA},
        "works": 1,
    }
    [found] = get(client, "works", department=rows[1]["id"])["data"]
    assert (found["id"], found["carried_out_by"]) == (work.public_id, shown)
    assert found["carried_out_by_in_source"] == {"en": IDA}
    page = get(client, "works/pap-work:test/w3")["data"]
    assert page["carried_out_by"] is None and page["carried_out_by_in_source"] is None
