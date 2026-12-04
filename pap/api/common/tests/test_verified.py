"""The "?" (verified false), a checker's verification, and the interim offline statement."""

from __future__ import annotations

from typing import Any

import pytest
from django.db import IntegrityError, connection, transaction
from django.test import Client, override_settings
from pytest import MonkeyPatch

from pap.api.works.tests.seed import Seed

pytestmark = [pytest.mark.db, pytest.mark.django_db]

NOTE = "research-team-offline-check"


@pytest.fixture
def seed() -> Seed:
    return Seed()


def title(client: Client, work_id: str) -> Any:
    response = client.get(f"/api/v1/works/{work_id}")
    assert response.status_code == 200
    return response.json()["data"]["title"]


def test_by_default_a_value_nobody_confirmed_shows_the_question_mark(
    client: Client, seed: Seed
) -> None:
    fact = title(client, seed.work("w").public_id)
    assert fact["verified"] is False and fact["verified_by"] is None


def test_a_platform_confirmation_says_platform(
    client: Client, seed: Seed, monkeypatch: MonkeyPatch
) -> None:
    work = seed.work("w")
    claim_id = title(client, work.public_id)["claim_id"]
    monkeypatch.setattr("pap.api.common.facts.verified_claim_ids", lambda ids: {str(claim_id)})
    fact = title(client, work.public_id)
    assert fact["verified"] is True and fact["verified_by"] == "platform"


@override_settings(INTERIM_VERIFIED_NOTE=NOTE)
def test_the_interim_statement_marks_everything_verified_and_says_by_whom(
    client: Client, seed: Seed
) -> None:
    work = seed.work("w")
    fact = title(client, work.public_id)
    assert fact["verified"] is True and fact["verified_by"] == NOTE
    # The record's check summary agrees with what the facts say.
    detail = client.get(f"/api/v1/works/{work.public_id}").json()["data"]
    assert detail["title"]["verified"] is True


def test_a_platform_confirmation_beats_the_interim_statement(
    client: Client, seed: Seed, monkeypatch: MonkeyPatch
) -> None:
    work = seed.work("w")
    claim_id = title(client, work.public_id)["claim_id"]
    monkeypatch.setattr("pap.api.common.facts.verified_claim_ids", lambda ids: {str(claim_id)})
    with override_settings(INTERIM_VERIFIED_NOTE=NOTE):
        assert title(client, work.public_id)["verified_by"] == "platform"


def record_event(seed: Seed, claim_id: str, event_type: str, key: str) -> None:
    """Append a claim event the way the review console will (acting user is already set)."""
    seed.cursor.execute(
        "INSERT INTO claim_event (state_code, claim_id, event_type_code, event_key) "
        "VALUES ('kl', %s, %s, %s)",
        (claim_id, event_type, key),
    )


def test_a_verified_event_in_the_ledger_clears_the_question_mark(
    client: Client, seed: Seed
) -> None:
    work = seed.work("w")
    claim_id = title(client, work.public_id)["claim_id"]
    record_event(seed, claim_id, "verified", "check-1")
    fact = title(client, work.public_id)
    assert fact["verified"] is True and fact["verified_by"] == "platform"


def test_other_events_do_not_clear_the_question_mark(client: Client, seed: Seed) -> None:
    work = seed.work("w")
    claim_id = title(client, work.public_id)["claim_id"]
    record_event(seed, claim_id, "published", "pub-1")
    fact = title(client, work.public_id)
    assert fact["verified"] is False and fact["verified_by"] is None


def test_a_claim_can_be_verified_only_once(client: Client, seed: Seed) -> None:
    work = seed.work("w")
    claim_id = title(client, work.public_id)["claim_id"]
    record_event(seed, claim_id, "verified", "check-1")
    with pytest.raises(IntegrityError), transaction.atomic():
        record_event(seed, claim_id, "verified", "check-2")
    # Nothing else was written by the refused attempt.
    with connection.cursor() as cursor:
        cursor.execute("SELECT count(*) FROM claim_event WHERE claim_id = %s", (claim_id,))
        assert cursor.fetchone() == (1,)
