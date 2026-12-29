"""Each language of a text has its own claim, source and "?" (issue #103).

The ledger keeps `title.en` and `title.ml` as separate claims. The answer used to give both
languages the English claim's citation, so Malayalam nobody had checked showed as verified."""

from __future__ import annotations

from typing import Any

import pytest
from django.test import Client, override_settings

from pap.api.common.claims import text_fact
from pap.api.common.facts import Facts, published_facts
from pap.api.works.tests.seed import Item, Seed

pytestmark = [pytest.mark.db, pytest.mark.django_db]

NOTE = "research-team-offline-check"
EN, ML = "Test road", "ടെസ്റ്റ് റോഡ്"


@pytest.fixture
def seed() -> Seed:
    return Seed()


def two_language_work(seed: Seed) -> tuple[Item, dict[str, Any]]:
    """A work whose Malayalam title comes from another document than its English one."""
    work = seed.work("two-languages")
    other = seed._source("translation-order", "https://example.test/translation.pdf")
    refs = {
        "title_en": seed.claims(work, {"title.en": EN})["title.en"],
        "title_ml": seed.claims(work, {"title.ml": ML}, source=other)["title.ml"],
    }
    seed.current("work_current", work, {"title": {"en": EN, "ml": ML}}, refs)
    return work, refs


def verify(seed: Seed, ref: dict[str, Any]) -> None:
    assert seed.ledger.verify("kl", [ref["claim"]], {"en": "Test"}) == 1


def title(client: Client, work: Item) -> Any:
    response = client.get(f"/api/v1/works/{work.public_id}")
    assert response.status_code == 200
    return response.json()["data"]["title"]


def test_verified_english_does_not_verify_the_malayalam(client: Client, seed: Seed) -> None:
    work, refs = two_language_work(seed)
    verify(seed, refs["title_en"])
    fact = title(client, work)
    en, ml = fact["languages"]["en"], fact["languages"]["ml"]
    assert (en["verified"], en["verified_by"]) == (True, "platform")
    assert (ml["verified"], ml["verified_by"]) == (False, None)
    # A client that does not read `languages` must not show unchecked text as verified.
    assert (fact["verified"], fact["verified_by"]) == (False, None)


def test_verified_malayalam_does_not_verify_the_english(client: Client, seed: Seed) -> None:
    work, refs = two_language_work(seed)
    verify(seed, refs["title_ml"])
    fact = title(client, work)
    assert fact["languages"]["ml"]["verified"] is True
    assert fact["languages"]["en"]["verified"] is False
    assert fact["verified"] is False


def test_both_languages_verified(client: Client, seed: Seed) -> None:
    work, refs = two_language_work(seed)
    verify(seed, refs["title_en"])
    verify(seed, refs["title_ml"])
    fact = title(client, work)
    assert all(own["verified"] for own in fact["languages"].values())
    assert (fact["verified"], fact["verified_by"]) == (True, "platform")


def test_each_language_gives_its_own_claim_and_source(client: Client, seed: Seed) -> None:
    work, refs = two_language_work(seed)
    fact = title(client, work)
    assert fact["value"] == {"en": EN, "ml": ML}
    en, ml = fact["languages"]["en"], fact["languages"]["ml"]
    assert en["claim_id"] == refs["title_en"]["claim"]
    assert ml["claim_id"] == refs["title_ml"]["claim"]
    assert en["source"] != ml["source"]
    assert en["source_url"] == "https://example.test/order.pdf"
    assert ml["source_url"] == "https://example.test/translation.pdf"
    # The top level still cites the English claim.
    assert (fact["claim_id"], fact["source"]) == (en["claim_id"], en["source"])
    # The work lists both documents (rule 1).
    detail = client.get(f"/api/v1/works/{work.public_id}").json()["data"]
    assert {en["source"], ml["source"]} <= {card["id"] for card in detail["sources"]}


@pytest.mark.parametrize(("lang", "text"), [("en", EN), ("ml", ML)])
def test_text_in_one_language_has_one_status(seed: Seed, lang: str, text: str) -> None:
    work = seed.work("one-language")
    ref = seed.claims(work, {f"title.{lang}": text})[f"title.{lang}"]
    verify(seed, ref)
    facts = Facts()
    fact = facts.text({lang: text}, {f"title_{lang}": ref}, "title")
    facts.resolve()
    assert fact is not None and list(fact["languages"]) == [lang]
    assert fact["verified"] is True and fact["claim_id"] == ref["claim"]
    assert fact["languages"][lang]["claim_id"] == ref["claim"]


@override_settings(INTERIM_VERIFIED_NOTE=NOTE)
def test_a_language_with_no_citation_never_borrows_the_english_one(seed: Seed) -> None:
    _work, refs = two_language_work(seed)
    verify(seed, refs["title_en"])
    facts = Facts()
    # Rows keep the English citation under the plain key; it says nothing about Malayalam.
    fact = facts.text({"en": EN, "ml": ML}, {"title": refs["title_en"]}, "title")
    facts.resolve()
    assert fact is not None
    assert fact["languages"]["en"]["verified"] is True
    ml = fact["languages"]["ml"]
    assert ml["claim_id"] is None and ml["source"] is None and ml["verified"] is False
    assert fact["verified"] is False


def test_the_interim_note_marks_both_and_is_named_when_a_language_needs_it(
    client: Client, seed: Seed
) -> None:
    work, refs = two_language_work(seed)
    verify(seed, refs["title_en"])
    with override_settings(INTERIM_VERIFIED_NOTE=NOTE):
        fact = title(client, work)
    assert fact["languages"]["en"]["verified_by"] == "platform"
    assert fact["languages"]["ml"]["verified_by"] == NOTE
    # Not "platform": no checker looked at the Malayalam.
    assert (fact["verified"], fact["verified_by"]) == (True, NOTE)


def test_values_read_from_claims_follow_the_same_rule(seed: Seed) -> None:
    """text_fact(): records with no row of their own (affidavits, evidence links)."""
    work, refs = two_language_work(seed)
    verify(seed, refs["title_en"])
    facts = Facts()
    fact = text_fact(facts, published_facts([work.id])[work.id], "title")
    facts.resolve()
    assert fact is not None
    assert fact["languages"]["en"]["verified"] is True
    assert fact["languages"]["ml"]["verified"] is False
    assert fact["languages"]["ml"]["claim_id"] == refs["title_ml"]["claim"]
    assert fact["verified"] is False and fact["verified_by"] is None
