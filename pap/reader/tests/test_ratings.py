"""Scores of works: limits, one per person, the average, and never touching the record."""

from __future__ import annotations

from typing import Any

import pytest
from django.db import connection
from django.test import Client

from pap.api.works.tests.seed import Item, Seed
from pap.db.models import WorkCurrent, WorkRating
from pap.reader.tests.helpers import BASE, call, data, error, reader_client, switch

pytestmark = [pytest.mark.db, pytest.mark.django_db]


def add_work(seed: Seed, key: str = "road") -> Item:
    item = seed.entity(f"pap-work:kl/{key}", "work")
    seed.ledger.identity("work", item.id, {"state_code": "kl"})
    seed.current("work_current", item, {"title": {"en": "Ward 12 road repair"}})
    return item


@pytest.fixture
def work() -> str:
    return add_work(Seed()).public_id


def rate(client: Client, work: str, score: Any) -> Any:
    return call(client, "PUT", f"works/{work}/rating", {"score": score})


def public(work: str) -> Any:
    return data(Client().get(f"/api/v1/works/{work}/rating"))


def test_the_average_is_shown_from_the_first_rating(work: str) -> None:
    assert public(work) == {"shown": True, "average": None, "count": 0, "out_of": 10}
    anu, biju = reader_client(), reader_client("biju@example.com")
    assert data(rate(anu, work, 7)) == {"mine": 7, "average": 7.0, "count": 1, "out_of": 10}
    data(rate(biju, work, 4))
    assert public(work) == {"shown": True, "average": 5.5, "count": 2, "out_of": 10}
    assert data(anu.get(f"{BASE}/works/{work}/rating"))["mine"] == 7


def test_the_public_average_is_cached_only_briefly(work: str) -> None:
    client = Client()
    assert client.get(f"/api/v1/works/{work}/rating")["Cache-Control"] == "public, max-age=10"
    assert "max-age=60" in client.get(f"/api/v1/works/{work}")["Cache-Control"]


def test_rating_again_replaces_and_taking_back_leaves_no_zero(work: str) -> None:
    anu = reader_client()
    for score in (7, 7, 2):
        data(rate(anu, work, score))
    assert WorkRating.objects.count() == 1 and public(work)["average"] == 2.0
    assert data(call(anu, "DELETE", f"works/{work}/rating"))["mine"] is None
    assert public(work)["average"] is None and public(work)["count"] == 0
    assert call(anu, "DELETE", f"works/{work}/rating").status_code == 200  # twice is fine


@pytest.mark.parametrize("score", [0, 11, -1, 7.5, 7.0, "7", True, None, [7]])
def test_only_whole_numbers_from_one_to_ten(work: str, score: Any) -> None:
    refused = rate(reader_client(), work, score)
    assert refused.status_code == 400
    assert refused.json()["error"]["details"] == {"field": "score"}
    assert WorkRating.objects.count() == 0


def test_only_published_works_can_be_rated(work: str) -> None:
    anu = reader_client()
    seat = "ocd-division/country:in/state:kl/delimitation:2008/ac:77"
    for other in ("pap-work:kl/none", seat):
        assert rate(anu, other, 5).status_code == 404
        assert Client().get(f"/api/v1/works/{other}/rating").status_code == 404
    data(rate(anu, work, 5))
    WorkCurrent.objects.filter(public_id=work).delete()  # what withdrawing a work does
    assert rate(anu, work, 6).status_code == 404
    assert Client().get(f"/api/v1/works/{work}/rating").status_code == 404
    assert call(anu, "DELETE", f"works/{work}/rating").status_code == 200  # still theirs to remove


def test_a_visitor_must_verify_first(work: str) -> None:
    assert error(rate(Client(), work, 5)) == "sign_in_needed"


def test_switched_off(work: str) -> None:
    anu = reader_client()
    data(rate(anu, work, 9))
    switch(ratings=False)
    assert error(rate(anu, work, 5)) == "feature_off"
    assert public(work) == {"shown": False, "average": None, "count": None, "out_of": 10}
    switch(ratings=True)
    assert public(work)["average"] == 9.0  # kept


def test_deleting_the_account_takes_the_score_out(work: str) -> None:
    anu, biju = reader_client(), reader_client("biju@example.com")
    data(rate(anu, work, 1))
    data(rate(biju, work, 9))
    data(call(anu, "DELETE", "me"))
    assert public(work) == {"shown": True, "average": 9.0, "count": 1, "out_of": 10}


def test_the_record_itself_never_changes(work: str) -> None:
    def claims() -> Any:
        with connection.cursor() as cur:
            cur.execute("SELECT count(*) FROM claim")
            return cur.fetchone()

    def record() -> Any:
        found = data(Client().get(f"/api/v1/works/{work}"))
        assert "rating" not in str(found)
        return found

    before = (claims(), record())
    data(rate(reader_client(), work, 1))
    assert (claims(), record()) == before
