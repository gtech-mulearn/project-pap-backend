"""What was collected, corrected and checked (issue #84)."""

from __future__ import annotations

from collections import Counter
from datetime import date
from typing import Any
from uuid import UUID

import pytest
from django.test import Client

from pap.api.tests.pages import get
from pap.api.works.tests.seed import Seed
from pap.db.models import ClaimEvent

pytestmark = [pytest.mark.db, pytest.mark.django_db]


def seeded() -> tuple[Seed, str]:
    seed = Seed()
    work = seed.work("w1")
    seed.claims(work, {"title.en": "Corrected title"}, valid_from=date(2021, 1, 1))
    seed.claims(work, {"secret_note": "x"}, seed.hidden_source)
    return seed, work.public_id


def test_each_fact_is_listed_once_without_a_name(client: Client) -> None:
    _, work = seeded()
    answer = get(client, "contributions", limit=100)
    mine = [c for c in answer["data"] if c["record"]["id"] == work]
    assert Counter(c["action"] for c in mine)["corrected"] >= 1
    assert "secret_note" not in {c["field"] for c in mine}  # its source is link only
    assert answer["meta"]["total"] == sum(answer["meta"]["counts"].values())
    for c in answer["data"]:
        assert set(c) == {"id", "action", "record", "field", "claim_id", "on"}
        assert len(c["on"]) == 10  # a day, never a time


def test_a_check_is_listed(client: Client) -> None:
    seed, _ = seeded()
    claim = get(client, "contributions", action="corrected")["data"][0]
    before = get(client, "contributions", action="checked")["meta"]["total"]
    seed.ledger.verify("kl", [UUID(claim["claim_id"])], {"en": "Test"})
    after = get(client, "contributions", action="checked")
    assert after["meta"]["total"] == before + 1
    assert after["data"][0]["claim_id"] == claim["claim_id"]
    assert ClaimEvent.objects.filter(claim_id=claim["claim_id"]).count() == 1


@pytest.mark.parametrize("order", ["newest", "oldest"])
def test_the_pages_hold_everything_once(client: Client, order: str) -> None:
    seeded()
    whole = [c["id"] for c in get(client, "contributions", order=order, limit=100)["data"]]
    seen: list[str] = []
    after: dict[str, Any] = {}
    while True:
        answer = get(client, "contributions", order=order, limit=2, **after)
        seen += [c["id"] for c in answer["data"]]
        if not answer["links"].get("next"):
            break
        after = {"after": seen[-1]}
    assert seen == whole and len(seen) == len(set(seen))


def test_wrong_filters_are_refused(client: Client) -> None:
    for name, value in (("action", "made"), ("order", "up"), ("after", "x"), ("since", "x")):
        get(client, "contributions", 400, **{name: value})
