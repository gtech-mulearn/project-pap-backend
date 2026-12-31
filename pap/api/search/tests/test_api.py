"""Search over the names of published records."""

from __future__ import annotations

import re
from typing import Any

import pytest
from django.test import Client

from pap.api.search import words
from pap.api.search.helpers import _letters_of_another_script, _shares
from pap.api.works.tests.seed import Seed
from pap.db.models import PlaceCurrent, PromiseCurrent
from pap.util import names

pytestmark = [pytest.mark.db, pytest.mark.django_db]


@pytest.fixture
def seed() -> Seed:
    seed = Seed()
    seed.work("w1", title="Kalamassery road repair")
    seed.work("w2", title="Harbour lighting")
    return seed


def call(client: Client, **params: Any) -> Any:
    return client.get("/api/v1/search", params)


def found(client: Client, **params: Any) -> list[dict[str, Any]]:
    response = call(client, **params)
    assert response.status_code == 200, response.content
    data: list[dict[str, Any]] = response.json()["data"]
    return data


def test_substring_match_and_shape(client: Client, seed: Seed) -> None:
    body = call(client, q="road").json()
    assert body["meta"]["limit"] == 50 and body["meta"]["total"] == 1
    item = body["data"][0]
    assert item["id"] == "pap-work:test/w1"
    assert item["type"] == "work"
    assert item["subtype"] == "road"
    assert item["name"] == {"en": "Kalamassery road repair"}
    assert item["slug"] is None
    assert item["url"] is None  # only a source has a link of its own
    assert 0 <= item["score"] <= 1


def test_a_source_result_carries_its_real_link(client: Client, seed: Seed) -> None:
    items = call(client, q="link-only", type="source").json()["data"]
    # The seed's hidden source never appears; the public one is found by its title.
    found = call(client, q="official-order", type="source").json()["data"]
    assert items == []
    assert [i["url"] for i in found] == ["https://example.test/order.pdf"]


def test_match_ignores_case_and_surrounding_spaces(client: Client, seed: Seed) -> None:
    assert [r["id"] for r in found(client, q="  HARBOUR ")] == ["pap-work:test/w2"]


def test_similar_spelling_matches(client: Client, seed: Seed) -> None:
    assert [r["id"] for r in found(client, q="Kalamasery road repare")] == ["pap-work:test/w1"]


def test_results_come_by_kind_and_the_type_filter_works(client: Client, seed: Seed) -> None:
    kinds = [r["type"] for r in found(client, q="Test")]
    assert "place" in kinds
    assert kinds == sorted(
        kinds, key=["place", "person", "promise", "work", "party", "election", "source"].index
    )
    assert {r["type"] for r in found(client, q="Test", type="place")} == {"place"}
    place = found(client, q="Grama", type="place")[0]
    assert place["slug"] == "test" and place["subtype"] == "local_body"


def test_limit_and_empty_result(client: Client, seed: Seed) -> None:
    assert len(found(client, q="Seat", limit=1)) == 1
    assert found(client, q="zzzzzzzz") == []


def test_bad_parameters(client: Client, seed: Seed) -> None:
    assert call(client).status_code == 400
    assert call(client, q="a").status_code == 400
    assert call(client, q=" a ").status_code == 400
    assert call(client, q="road", type="nonsense").status_code == 400
    assert call(client, q="road", limit=0).status_code == 400
    assert call(client, q="road", limit=101).status_code == 400
    assert call(client, q="road", lang="fr").status_code == 400
    assert call(client, q="road").status_code == 200


ATOMIC = "\u0d28\u0d3f\u0d7c\u0d2e\u0d4d\u0d2e\u0d32"  # Nirmala, as a phone types it
JOINED = "\u0d28\u0d3f\u0d30\u0d4d\u200d\u0d2e\u0d4d\u0d2e\u0d32"  # the older spelling


def _person(seed: Seed, slug: str, name: dict[str, str]) -> str:
    person = seed.entity(f"pap-person:test-{slug}", "person")
    seed.current(
        "person_current",
        person,
        {"name": name, "slug": slug, "search_key": names.search_key(name["en"])},
    )
    return person.public_id


def test_both_chillu_spellings_find_the_same_people(client: Client, seed: Seed) -> None:
    old = _person(seed, "old", {"en": "P K Nirmala", "ml": f"\u0d2a\u0d3f {JOINED}"})
    new = _person(seed, "new", {"en": "Nirmala Teacher", "ml": f"{ATOMIC} \u0d1f\u0d40"})
    answers = [[r["id"] for r in found(client, q=q, type="person")] for q in (ATOMIC, JOINED)]
    assert answers[0] == answers[1] and set(answers[0]) == {old, new}


def test_promise_text_matches_from_the_start_of_a_word(client: Client, seed: Seed) -> None:
    promise = seed.promise(seed.manifesto(), 1)
    text = {"en": "We will prohibit discrimination in every workplace of the State"}
    PromiseCurrent.objects.filter(entity_id=promise.id).update(promise_text=text)
    assert found(client, q="hibi") == []
    assert [r["id"] for r in found(client, q="discrim")] == [promise.public_id]
    assert [r["id"] for r in found(client, q="We will")] == [promise.public_id]


def test_typed_symbols_are_plain_text(client: Client, seed: Seed) -> None:
    for q in ("((", ".*", "a|b", "[x", "50%", "\\\\"):
        assert call(client, q=q).status_code == 200, q


# ---------------------------------------------------------------- topic words and counts


def _promise(seed: Seed, number: int, text: dict[str, str]) -> str:
    item = seed.promise(seed.manifesto(), number)
    PromiseCurrent.objects.filter(entity_id=item.id).update(promise_text=text)
    return item.public_id


@pytest.mark.parametrize(
    ("spellings", "english", "malayalam"),
    [
        (
            ("water", "Drinking water", "കുടിവെള്ളം", "വെള്ളം", "kudivellam", "kudi vellam"),
            "A water connection for every home",
            "എല്ലാ വീട്ടിലും കുടിവെള്ളമെത്തിക്കും",
        ),
        (
            ("hospital", "ആശുപത്രി", "aashupathri", "ashupatri", "aasupathri"),
            "New beds in the taluk hospital",
            "താലൂക്ക് ആശുപത്രികളിൽ പുതിയ കിടക്കകൾ",
        ),
    ],
)
def test_a_topic_word_finds_the_same_in_every_spelling(
    client: Client, seed: Seed, spellings: tuple[str, ...], english: str, malayalam: str
) -> None:
    expected = [_promise(seed, 1, {"en": english}), _promise(seed, 2, {"ml": malayalam})]
    _promise(seed, 3, {"en": "Hospitality training", "ml": "ശാസ്ത്രീയ പഠനം"})
    expected.append(seed.work("topic", title=english).public_id)
    answers = [[r["id"] for r in found(client, q=q)] for q in spellings]
    assert set(answers[0]) == set(expected)
    assert all(answer == answers[0] for answer in answers)


def test_a_topic_word_is_not_found_inside_another_word(client: Client, seed: Seed) -> None:
    _promise(seed, 1, {"ml": "ശാസ്ത്രീയ പഠനം"})  # "scientific" holds the letters of "woman"
    _promise(seed, 2, {"ml": "കോർപ്പറേഷൻ രൂപീകരിക്കും"})  # "corporation", of "ration"
    assert found(client, q="സ്ത്രീ", type="promise") == []
    assert found(client, q="ration", type="promise") == []


def test_every_stem_finds_its_own_topic_words() -> None:
    for topic in words.TOPICS:
        for word in (topic.en, topic.ml):
            assert words.topic_of(word) is topic
            assert re.search(topic.pattern, names.fold_malayalam(word)), word
    assert words.topic_of("Harbour") is None and words.topic_of("((") is None


def test_the_total_does_not_change_with_the_limit(client: Client, seed: Seed) -> None:
    for number in range(5):
        seed.work(f"road-{number}", title=f"Temple road {number}")
    for limit in (1, 3, 100):
        body = call(client, q="road", type="work", limit=limit).json()
        assert body["meta"]["total"] == 6 and body["meta"]["counts"] == {"work": 6}
        assert len(body["data"]) == min(limit, 6)


def test_one_kind_does_not_hide_another(client: Client, seed: Seed) -> None:
    promise = _promise(seed, 1, {"en": "Repair every road"})
    for number in range(5):
        seed.work(f"road-{number}", title=f"Temple road {number}")
    body = call(client, q="road", limit=4).json()
    assert body["meta"]["counts"]["promise"] == 1 and body["meta"]["counts"]["work"] == 6
    assert body["meta"]["total"] == sum(body["meta"]["counts"].values())
    assert [r["type"] for r in body["data"]] == ["promise", "work", "work", "work"]
    assert body["data"][0]["id"] == promise


def test_the_page_is_shared_between_the_kinds() -> None:
    assert _shares({"place": 90, "work": 90}, 50) == {"place": 25, "work": 25}
    assert _shares({"place": 2, "person": 0, "work": 90}, 50) == {
        "place": 2,
        "person": 0,
        "work": 48,
    }
    assert _shares({"place": 9, "person": 9, "work": 9}, 2) == {"place": 1, "person": 1, "work": 0}
    assert _shares({"place": 0}, 50) == {"place": 0}


def place_names(client: Client, seed: Seed, names: dict[str, str], q: str) -> list[str]:
    """Name the seed's places, then the English names found, in order."""
    for key, name in names.items():
        PlaceCurrent.objects.filter(entity_id=seed.places[key].id).update(name={"en": name})
    return [row["name"]["en"] for row in found(client, q=q, type="place")]


def test_a_town_comes_before_its_wards(client: Client, seed: Seed) -> None:
    """Issue #133: a reader who types the name of their town wants the town."""
    eloor = {"body": "Eloor Municipality", "ward1": "Eloor Depo", "ward2": "Eloor"}
    assert place_names(client, seed, eloor, "eloor") == [
        "Eloor Municipality",
        "Eloor",
        "Eloor Depo",
    ]
    # Also while they are still typing, and with capitals.
    assert place_names(client, seed, eloor, "ELOO")[0] == "Eloor Municipality"

    kochi = {
        "ac": "Kochi",
        "body": "Kochi Municipal Corporation",
        "ward1": "Kochal",
        "ward2": "Kochupally",
    }
    names = place_names(client, seed, kochi, "kochi")
    assert names[:2] == ["Kochi", "Kochi Municipal Corporation"]


def test_a_ward_typed_in_full_is_not_hidden_by_a_longer_name(client: Client, seed: Seed) -> None:
    names = {"body": "Kaloorkad", "ward1": "Kaloor", "ward2": "Kaloor North"}
    assert place_names(client, seed, names, "kaloor") == ["Kaloor", "Kaloorkad", "Kaloor North"]
    assert place_names(client, seed, names, "kaloor north")[0] == "Kaloor North"


def test_only_text_in_another_script_is_skipped() -> None:
    """Issue #227: comparing every long Malayalam text with an English word was slow."""
    assert _letters_of_another_script("kochi 5", "ml") == "[5chiko]"
    assert _letters_of_another_script("kochi", "en") is None
    assert _letters_of_another_script("കൊച്ചി", "ml") is None
    assert _letters_of_another_script("കൊച്ചി", "en") is not None
    assert _letters_of_another_script("--", "ml") is None  # no letter to look for


def test_an_english_word_inside_a_malayalam_name_still_matches(client: Client, seed: Seed) -> None:
    PlaceCurrent.objects.filter(entity_id=seed.places["ward1"].id).update(
        name={"en": "Depo", "ml": "INFOPARK വാർഡ്"}
    )
    # "infoprk" is not in the name as typed, so only the similarity can find it.
    [row] = found(client, q="infoprk", type="place")
    assert row["name"]["en"] == "Depo"
    assert row["score"] > 0.3
