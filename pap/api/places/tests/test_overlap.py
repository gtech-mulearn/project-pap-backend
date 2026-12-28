"""A ward with Assembly mappings of its own uses them, not its local body's."""

from __future__ import annotations

import pytest

from pap.api.places import helpers
from pap.api.works.tests.seed import STATE, Seed
from pap.db.models import PlaceCurrent

pytestmark = [pytest.mark.db, pytest.mark.django_db]


def place(item_public_id: str) -> PlaceCurrent:
    return helpers.get_place(item_public_id)


@pytest.fixture
def split_body() -> Seed:
    """The body lies in AC 77; its ward 2 is mapped to AC 78 on its own."""
    seed = Seed()
    ward2, other_ac = seed.places["ward2"], seed.places["other_ac"]
    overlap = seed.entity(f"pap-overlap:{ward2.public_id}@{other_ac.public_id}", "place_overlap")
    seed.ledger.identity(
        "place_overlap",
        overlap.id,
        {
            "state_code": STATE,
            "place_id": ward2.id,
            "assembly_seat_id": other_ac.id,
            "mapping_key": "ward-level",
        },
    )
    return seed


def numbers(seed: Seed, place_id: str) -> list[str]:
    return [s.public_id.rsplit(":", 1)[-1] for s in helpers.assembly_seats_of(place(place_id))]


def test_wards_follow_their_own_mapping_else_the_body(split_body: Seed) -> None:
    p = split_body.places
    assert numbers(split_body, p["ward1"].public_id) == ["77"]
    assert numbers(split_body, p["ward2"].public_id) == ["78"]
    assert numbers(split_body, p["body"].public_id) == ["77"]


def test_a_seat_holds_only_the_wards_mapped_to_it(split_body: Seed) -> None:
    p = split_body.places
    in_77 = helpers.descendant_ids(place(p["ac"].public_id))
    in_78 = helpers.descendant_ids(place(p["other_ac"].public_id))
    assert p["ward1"].id in in_77 and p["ward2"].id not in in_77
    assert p["ward2"].id in in_78 and p["ward1"].id not in in_78
    assert p["body"].id in in_77 and p["body"].id not in in_78


def test_ancestors_of_a_split_ward_name_its_own_seat(split_body: Seed) -> None:
    p = split_body.places
    ancestors = helpers.ancestor_ids(place(p["ward2"].public_id))
    assert p["other_ac"].id in ancestors and p["ac"].id not in ancestors


def test_list_cards_count_a_split_body_as_the_place_page_does(split_body: Seed) -> None:
    rows = list(PlaceCurrent.objects.all())
    together = helpers.card_counts(rows)
    for row in rows:
        alone = helpers.scope_counts(row)
        expected = (alone["local_body_count"], alone["ward_count"])
        assert together[row.entity_id] == expected, row.public_id
    p = split_body.places
    assert together[p["ac"].id] == (1, 1) and together[p["other_ac"].id] == (0, 1)
    assert together[p["pc"].id] == (1, 2)
